"""What the computer plays (the game's voices), heard through WASAPI loopback into voice.Ring.

A thread of its own; nothing is written anywhere. When the output device changes, or isn't there, it
tries again a moment later.
"""

from __future__ import annotations

import logging
import threading
import time
import warnings

from ..voice import RATE, Ring, com_thread, to_ring_format

log = logging.getLogger(__name__)

DEVICE_RATE = 48_000
BLOCK_S = 0.1
RETRY_S = 5.0
DEVICE_CHECK_S = 5.0  # how often it looks whether the default output changed
STOP_WAIT_S = 1.0
MAX_DRIFT_S = 1.0


class LoopbackRecorder:
    def __init__(self, ring: Ring) -> None:
        self.ring = ring
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._warned = False

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            if not self._stop.is_set():
                return  # listening already
            self._thread.join(timeout=STOP_WAIT_S)
            if self._thread.is_alive():
                log.warning("the last listening has not ended yet: the game's sound is not heard this time")
                return
        self._stop = threading.Event()  # its own, so an old thread ending late never runs again
        stop = self._stop
        self._thread = threading.Thread(target=lambda: self._run(stop), name="kanjilens-loopback", daemon=True)
        self._thread.start()

    def stop(self, wait_s: float = STOP_WAIT_S) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=wait_s)

    def _run(self, stop: threading.Event) -> None:
        with com_thread():
            while not stop.is_set():
                try:
                    self._listen(stop)
                except Exception as error:  # noqa: BLE001 - no sound device, or it went away: try again later
                    if not self._warned:
                        log.warning("the game's sound can't be heard: %s", error)
                        self._warned = True
                    stop.wait(RETRY_S)

    def _listen(self, stop: threading.Event) -> None:
        import soundcard

        speaker = soundcard.default_speaker()
        microphone = soundcard.get_microphone(id=str(speaker.name), include_loopback=True)
        frames = int(DEVICE_RATE * BLOCK_S)
        checked = time.monotonic()
        clock = SampleClock()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # "data discontinuity": a gap while nothing plays
            with microphone.recorder(samplerate=DEVICE_RATE, blocksize=frames) as recorder:
                log.info("hearing the game's sound on %s", speaker.name)
                while not stop.is_set():
                    block = recorder.record(numframes=frames)
                    samples = to_ring_format(block, DEVICE_RATE)
                    self.ring.add(samples, ended_at=clock.after(len(samples), time.monotonic()))
                    if time.monotonic() - checked > DEVICE_CHECK_S:
                        checked = time.monotonic()
                        if soundcard.default_speaker().name != speaker.name:
                            return  # headphones plugged in: listen there


class SampleClock:
    """When each block ended, counted in samples from the first one: blocks handed over late, together,
    keep their own time. Set again from the clock when the count strays (a pause of the device)."""

    def __init__(self) -> None:
        self._anchor: float | None = None
        self._count = 0

    def after(self, samples: int, now: float) -> float:
        if self._anchor is None:
            self._anchor, self._count = now - samples / RATE, 0
        self._count += samples
        ended = self._anchor + self._count / RATE
        if abs(now - ended) > MAX_DRIFT_S:
            self._anchor, self._count = now - samples / RATE, samples
            ended = now
        return ended
