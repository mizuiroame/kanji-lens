"""The voice of the game with a word added to Study: what sounded since its line appeared on screen.

The sound the computer plays is kept in memory for the last RING_S seconds (never written anywhere);
LineClock remembers when each line of text came and went; a word added to Study takes the sound of
its line, without the silence around it, as a small Ogg Opus clip.
"""

from __future__ import annotations

import io
import logging
import sys
import threading
from collections import OrderedDict, deque
from collections.abc import Iterable
from contextlib import contextmanager

import numpy as np

from .scene.feed import replaces

log = logging.getLogger(__name__)

RATE = 24_000  # samples a second kept: plenty for a voice, and one of the rates Opus takes
RING_S = 40  # seconds of sound kept in memory
PRE_ROLL_S = 1.0  # a line is read a moment after it appears, and the voice starts with it
GRACE_S = 3.0  # a line missing from a reading or two is still the same time it is said
MAX_CLIP_S = 20.0
KEEP_AROUND_S = 0.25  # of silence before and after the voice
FRAME_S = 0.02
SILENCE_RMS = 0.01  # quieter than this is silence
OPUS_LEVEL = 0.93  # about 24 kbit/s: 3 KB a second of voice
LINES_KEPT = 200


def to_ring_format(block: np.ndarray, rate: int) -> np.ndarray:
    """Mono float32 at RATE."""
    mono = block.mean(axis=1) if block.ndim == 2 else block
    mono = np.asarray(mono, dtype="float32")
    if rate == RATE or len(mono) == 0:
        return mono
    if rate == 2 * RATE:  # the usual 48 kHz: pairs averaged, so tones above 12 kHz don't fold into the voice
        return mono[: len(mono) // 2 * 2].reshape(-1, 2).mean(axis=1)
    count = len(mono) * RATE // rate
    return np.interp(np.arange(count) * (rate / RATE), np.arange(len(mono)), mono).astype("float32")


class Ring:
    """The last seconds of sound, each block with the moment (time.monotonic) it ended. Thread-safe."""

    def __init__(self, seconds: float = RING_S) -> None:
        self._limit = int(seconds * RATE)
        self._blocks: deque[tuple[float, np.ndarray]] = deque()
        self._size = 0
        self._lock = threading.Lock()

    def add(self, samples: np.ndarray, ended_at: float) -> None:
        with self._lock:
            self._blocks.append((ended_at, samples))
            self._size += len(samples)
            while self._blocks and self._size - len(self._blocks[0][1]) >= self._limit:
                self._size -= len(self._blocks.popleft()[1])

    def clip(self, start: float, end: float) -> np.ndarray:
        """What sounded between ``start`` and ``end``, as far as it was heard."""
        with self._lock:
            blocks = list(self._blocks)
        parts = []
        for ended_at, samples in blocks:
            began = ended_at - len(samples) / RATE
            first = max(0, round((start - began) * RATE))
            last = min(len(samples), round((end - began) * RATE))
            if first < last:
                parts.append(samples[first:last])
        if not parts:
            return np.zeros(0, dtype="float32")
        whole = np.concatenate(parts)
        return whole[-self._limit:]


class LineClock:
    """When each line of the game came on screen, and when it went."""

    def __init__(self) -> None:
        self._came: OrderedDict[str, float] = OrderedDict()
        self._went: dict[str, float] = {}
        self._on_screen: tuple[str, ...] = ()

    def seen(self, texts: Iterable[str], now: float) -> None:
        texts = tuple(texts)
        for text in self._on_screen:
            if text not in texts:
                self._went[text] = now
        for text in texts:
            if text not in self._on_screen:
                self._came[text] = self._start(text, now)
                self._came.move_to_end(text)
                self._went.pop(text, None)
        self._on_screen = texts
        while len(self._came) > LINES_KEPT:
            old, _ = self._came.popitem(last=False)
            self._went.pop(old, None)

    def _start(self, text: str, now: float) -> float:
        """A line back after a moment, or typed further, keeps when it began; else it begins now."""
        recent = [old for old, went in self._went.items() if now - went <= GRACE_S]
        if text in recent:
            return self._came[text]
        earlier = next((old for old in recent if replaces(old, text)), None)
        if earlier is None:
            return now
        self._went.pop(earlier)
        return self._came.pop(earlier)

    def window(self, sentence: str, now: float) -> tuple[float, float] | None:
        """From a moment before its line appeared until the line went (or now), at most MAX_CLIP_S."""
        line = self._line_of(sentence)
        if line is None:
            log.debug("no line on screen had %r", sentence[:40])
            return None
        end = now if line in self._on_screen else self._went.get(line, now)
        start = max(self._came[line] - PRE_ROLL_S, end - MAX_CLIP_S)
        return start, end

    def _line_of(self, sentence: str) -> str | None:
        """On screen before gone; the whole line before one it is part of; the newest before older ones."""
        wanted = _plain(sentence)
        lines = [t for t in reversed(self._came) if wanted in _plain(t)]
        if not lines:
            return None
        return min(lines, key=lambda t: (t not in self._on_screen, _plain(t) != wanted))


def _plain(text: str) -> str:
    return "".join(text.split())


def _frame_levels(samples: np.ndarray) -> np.ndarray:
    size = max(1, int(FRAME_S * RATE))
    frames = len(samples) // size
    if frames == 0:
        return np.zeros(0)
    return np.sqrt((samples[: frames * size].reshape(frames, size) ** 2).mean(axis=1))


def trim_silence(samples: np.ndarray) -> np.ndarray:
    """Without the silence before and after (a little of it kept, so the voice doesn't start abruptly)."""
    levels = _frame_levels(samples)
    loud = np.flatnonzero(levels >= SILENCE_RMS)
    if len(loud) == 0:
        return samples[:0]
    size = int(FRAME_S * RATE)
    around = int(KEEP_AROUND_S * RATE)
    first = max(0, loud[0] * size - around)
    last = min(len(samples), (loud[-1] + 1) * size + around)
    return samples[first:last]


def encode(samples: np.ndarray) -> bytes | None:
    """The clip as Ogg Opus; None when there is nothing but silence."""
    import soundfile

    trimmed = trim_silence(np.asarray(samples, dtype="float32"))
    if len(trimmed) == 0:
        return None
    buffer = io.BytesIO()
    soundfile.write(buffer, np.clip(trimmed, -1.0, 1.0), RATE, format="OGG", subtype="OPUS",
                    compression_level=OPUS_LEVEL)
    return buffer.getvalue()


_playing = threading.Lock()


@contextmanager
def com_thread():
    """COM for this thread (WASAPI needs it in every thread that plays or listens)."""
    if sys.platform != "win32":
        yield
        return
    import ctypes

    import soundcard  # noqa: F401 - first: on import it sets COM up itself, and fails if it is already
    result = ctypes.windll.ole32.CoInitializeEx(None, 0)  # multithreaded
    try:
        yield
    finally:
        if result >= 0:
            ctypes.windll.ole32.CoUninitialize()


def _play_now(data: bytes) -> None:
    import soundcard
    import soundfile

    samples, rate = soundfile.read(io.BytesIO(data), dtype="float32")
    soundcard.default_speaker().play(samples, samplerate=rate)


def play(data: bytes) -> None:
    """Play a clip (Ogg Opus, WAV…) on the default output, without waiting for it; not over one playing."""
    if not _playing.acquire(blocking=False):
        return

    def run() -> None:
        try:
            with com_thread():
                _play_now(data)
        except Exception:
            log.exception("audio could not be played")
        finally:
            _playing.release()

    threading.Thread(target=run, name="kanjilens-play", daemon=True).start()
