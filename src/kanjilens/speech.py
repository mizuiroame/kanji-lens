"""Windows saying Japanese words (WinRT SpeechSynthesis): only with a Japanese voice installed, which Windows
offers for free in Settings → Time & language → Speech."""

from __future__ import annotations

import asyncio
import logging

log = logging.getLogger(__name__)

SPEECH_SETTINGS = "ms-settings:speech"
JAPANESE = "ja"
MICROSOFT = "Microsoft "  # in front of each voice's name


def _all_voices():
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer

    return list(SpeechSynthesizer.all_voices)


class WindowsVoices:
    """The Japanese voices of Windows; nothing at all (never an error) where there is none or no WinRT.

    ``chosen``: the id of the one to speak with; empty, or a voice no longer installed, is the first one."""

    def __init__(self, chosen: str = "") -> None:
        self.chosen = chosen

    def choose(self, voice_id: str) -> None:
        self.chosen = voice_id

    def japanese_voices(self) -> list[tuple[str, str]]:
        """(id, name) of each Japanese voice installed, e.g. Ayumi, Haruka, Ichiro."""
        return [(v.id, v.display_name.removeprefix(MICROSOFT)) for v in self._japanese()]

    def _japanese(self) -> list:
        try:
            return [v for v in _all_voices() if v.language.lower().startswith(JAPANESE)]
        except Exception as error:  # noqa: BLE001 - no WinRT (not Windows 10+): no voice
            log.info("no Windows voices: %s", error)
            return []

    def _voice(self):
        voices = self._japanese()
        return next((v for v in voices if v.id == self.chosen), voices[0] if voices else None)

    def japanese(self) -> bool:
        return self._voice() is not None

    def say(self, text: str) -> bytes | None:
        """``text`` spoken, as WAV; None without a Japanese voice. Slow: not on the UI thread."""
        found = self._voice()
        if found is None or not text:
            return None
        return asyncio.run(_synthesize(found, text))


async def _synthesize(found, text: str) -> bytes:
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader

    synthesizer = SpeechSynthesizer()
    synthesizer.voice = found
    stream = await synthesizer.synthesize_text_to_stream_async(text)
    reader = DataReader(stream.get_input_stream_at(0))
    try:
        size = await reader.load_async(stream.size)
        data = bytearray(size)
        reader.read_bytes(data)
        return bytes(data)
    finally:
        reader.detach_stream()
        stream.close()
