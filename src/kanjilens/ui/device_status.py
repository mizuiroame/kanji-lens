"""What reads and translates on the graphics card (and on which one) or on the CPU: told in the status bar.

The models load when they are first needed, so the label looks again every few seconds."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QWidget

NOT_LOADED = "not loaded yet"
CHECK_MS = 3000


def _short(device: str | None) -> str:
    """'NVIDIA … (DirectML)' -> 'NVIDIA …'; the way it runs goes in the tooltip."""
    if device is None:
        return NOT_LOADED
    return device.rsplit(" (", 1)[0] if device.endswith(")") and device != "CPU (Argos)" else device


def describe(reader: str | None, detector: str | None, translator: str | None) -> tuple[str, str]:
    """(label, tooltip). Each device as its part says it; None: not loaded yet."""
    reading = _short(reader if reader is not None else detector)
    if reader is not None and detector is not None and _short(detector) != reading:
        reading += f" (finding text: {_short(detector)})"
    text = f"Reading: {reading} · Translating: {_short(translator)}"
    tip = "\n".join((f"Finding text: {detector or NOT_LOADED}", f"Reading text: {reader or NOT_LOADED}",
                     f"Translating: {translator or NOT_LOADED}",
                     "The graphics card can be turned off in Settings → General."))
    return text, tip


class DeviceLabel(QLabel):
    def __init__(self, devices: Callable[[], tuple[str | None, str | None, str | None]],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._devices = devices
        self._timer = QTimer(self, interval=CHECK_MS, timeout=self.refresh)
        self._timer.start()
        QTimer.singleShot(0, self, self.refresh)  # once the window it is in is built

    def refresh(self) -> None:
        text, tip = describe(*self._devices())
        if text != self.text():
            self.setText(text)
        self.setToolTip(tip)
