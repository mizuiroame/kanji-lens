"""Text size of each block of the window, set on its own: A− / A+ buttons and Ctrl + mouse wheel."""

from __future__ import annotations

import re
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from . import theme

DEFAULT_PERCENT = 100
MIN_PERCENT, MAX_PERCENT, STEP_PERCENT = 50, 300, 10
WHEEL_NOTCH = 120
_FONT_SIZE = re.compile(r"font-size:\s*([\d.]+)pt")
Step = Callable[[int], None]  # -1 smaller, +1 larger


def bounded(percent: int) -> int:
    return min(MAX_PERCENT, max(MIN_PERCENT, percent))


def next_percent(percent: int, direction: int) -> int:
    return bounded(percent + direction * STEP_PERCENT)


def scaled_html(html: str, percent: int) -> str:
    """Explicit sizes in HTML ignore the widget's font, so they are rewritten."""
    return _FONT_SIZE.sub(lambda m: f"font-size:{float(m.group(1)) * percent / 100:.1f}pt", html)


class SizeButtons(QWidget):
    def __init__(self, what: str, step: Step, title: str = "") -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        if title:
            caption = QLabel(title)
            caption.setObjectName("caption")
            layout.addWidget(caption)
        self.smaller = self._button("A−", f"Smaller text: {what}", lambda: step(-1))
        self.larger = self._button("A+", f"Larger text: {what}", lambda: step(+1))
        layout.addWidget(self.smaller)
        layout.addWidget(self.larger)

    @staticmethod
    def _button(text: str, tip: str, slot: Callable[[], None]) -> QToolButton:
        button = QToolButton(text=text, toolTip=f"{tip}  (Ctrl + mouse wheel)")
        button.setStyleSheet(f"QToolButton {{ padding: 2px 7px; color: {theme.PAPER_DIM}; }} QToolButton:hover {{ color: {theme.PAPER}; }}")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(slot)
        return button


class TitledBlock(QWidget):
    """A block of the window under its name and its size buttons."""

    def __init__(self, title: str, content: QWidget, step: Step) -> None:
        super().__init__()
        self.title = QLabel(title)
        self.title.setObjectName("caption")
        self.buttons = SizeButtons(title, step)
        header = QHBoxLayout()
        header.setContentsMargins(10, 2, 6, 0)
        header.addWidget(self.title)
        header.addStretch(1)
        header.addWidget(self.buttons)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addLayout(header)
        layout.addWidget(content, 1)


class WheelZoom(QObject):
    """Ctrl + wheel over any of the watched widgets changes their block's size."""

    def __init__(self, step: Step, *widgets: QWidget) -> None:
        super().__init__(widgets[0])
        self._step = step
        self._turned = 0  # touchpads send a notch in many small pieces
        for widget in widgets:
            widget.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() != QEvent.Type.Wheel or not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return False
        self._turned += event.angleDelta().y()
        if abs(self._turned) >= WHEEL_NOTCH:
            self._step(1 if self._turned > 0 else -1)
            self._turned = 0
        return True
