"""Poll a screen region on a timer and emit frames that are worth OCR'ing."""

from __future__ import annotations

import logging
from typing import Callable

from PIL import Image
from PySide6.QtCore import QObject, QTimer, Signal

from ..capture.live import ChangeDetector
from ..capture.screen import CaptureError

log = logging.getLogger(__name__)

Grabber = Callable[[], Image.Image]
MAX_CONSECUTIVE_ERRORS = 5


class LiveController(QObject):
    frameReady = Signal(object)  # PIL image of the settled region
    failed = Signal(str)
    runningChanged = Signal(bool)

    def __init__(self, interval_ms: int, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.tick)
        self._grabber: Grabber | None = None
        self._detector = ChangeDetector()
        self._errors = 0
        self._busy = False  # an OCR job is still running: don't queue more

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    def start(self, grabber: Grabber) -> None:
        self._grabber = grabber
        self._detector.reset()
        self._errors = 0
        self._busy = False
        self._timer.start()
        self.runningChanged.emit(True)

    def stop(self) -> None:
        was_running = self._timer.isActive()
        self._timer.stop()
        if was_running:
            self.runningChanged.emit(False)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy

    def tick(self) -> None:
        if self._grabber is None or self._busy:
            return
        try:
            frame = self._grabber()
        except CaptureError as exc:
            self._errors += 1
            if self._errors >= MAX_CONSECUTIVE_ERRORS:
                self.stop()
                self.failed.emit(str(exc))
            return
        self._errors = 0
        if self._detector.feed(frame):
            self.frameReady.emit(frame)
