"""The game's voice for the words added to Study: heard only while hover is on, kept only in memory."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject

from .. import voice
from ..capture.loopback import LoopbackRecorder

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)


class GameVoice(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        self.ring = voice.Ring()
        self.clock = voice.LineClock()
        self.recorder_class = LoopbackRecorder
        self._recorder: LoopbackRecorder | None = None
        window.hover.textRead.connect(lambda texts: self.clock.seen(texts, time.monotonic()))
        window.hover.stateChanged.connect(self._on_hover)

    def _on_hover(self, active: bool) -> None:
        if active and self.window.ctx.settings.game_voice:
            self.start()
        else:
            self.stop()

    def start(self) -> None:
        if self._recorder is None:
            self._recorder = self.recorder_class(self.ring)
        self._recorder.start()

    def stop(self) -> None:
        if self._recorder is not None:
            self._recorder.stop()

    def apply_setting(self, on: bool) -> None:
        """Turned on or off in Settings."""
        if on and self.window.hover.active:
            self.start()
        elif not on:
            self.stop()

    def clip(self, sentence: str) -> bytes | None:
        """What sounded while the line of ``sentence`` was on screen; None if nothing did, or it is off."""
        if not sentence or not self.window.ctx.settings.game_voice:
            return None
        window = self.clock.window(sentence, time.monotonic())
        if window is None:
            return None
        try:
            return voice.encode(self.ring.clip(*window))
        except Exception:
            log.exception("the voice of %r could not be kept", sentence[:40])
            return None
