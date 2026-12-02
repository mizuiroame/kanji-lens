"""Words said aloud by Windows; without a Japanese voice, Windows' Speech settings open (once a session)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QDesktopServices

from .. import speech, voice

if TYPE_CHECKING:
    from .main_window import MainWindow

STATUS_MS = 10_000
NO_VOICE = ("Windows has no Japanese voice yet: in Speech settings, Add voices → 日本語 (free), "
            "then try again")


class Speaker(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        self.voices = speech.WindowsVoices()
        self.play = voice.play
        self.open_url = lambda url: QDesktopServices.openUrl(QUrl(url))
        self._sent_to_settings = False
        self._busy = False

    def say(self, text: str) -> None:
        if self._busy:  # a key held down: once is enough
            return
        self._busy = True
        self.window.background.run(lambda: self.voices.say(text), self._on_said, self._on_error)

    def _on_error(self, message: str) -> None:
        self._busy = False
        self.window.status(f"Could not say it: {message}", STATUS_MS)

    def _on_said(self, audio: bytes | None) -> None:
        self._busy = False
        if audio:
            self.play(audio)
            return
        self.window.status(NO_VOICE, STATUS_MS)
        if not self._sent_to_settings:
            self._sent_to_settings = True
            self.open_url(speech.SPEECH_SETTINGS)
