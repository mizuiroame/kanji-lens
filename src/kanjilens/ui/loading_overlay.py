"""Small "working on it" pill over the game between choosing a window and the first text."""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

from ..capture import screen as screen_capture
from . import theme
from .hover_popup import CARD_ALPHA, OVERLAY_FLAGS, go_to_screen, make_passive

HEIGHT = 52
PADDING = 18
SPINNER_PX = 20
SPINNER_STEP_DEG = 12
SPINNER_ARC_DEG = 100
FRAME_MS = 33
TOP_OFFSET = 24


class LoadingOverlay(QWidget):
    """Passive like the hover card: no focus, no clicks, not in screen captures."""

    def __init__(self) -> None:
        super().__init__(None, OVERLAY_FLAGS)
        make_passive(self)
        self.setWindowTitle("KanjiLens loading")
        self._text = ""
        self._busy = True
        self._angle = 0
        self._excluded = False
        self._font = QFont(theme.ui_font_family())
        self._font.setPointSize(11)
        self._spin = QTimer(self, interval=FRAME_MS, timeout=self._advance)

    @property
    def text(self) -> str:
        return self._text

    def show_message(self, text: str, over: QRect, busy: bool = True) -> None:
        """``over``: the game's global logical rectangle; the pill goes top centre."""
        self._text, self._busy = text, busy
        go_to_screen(self, over.center())
        width = QFontMetrics(self._font).horizontalAdvance(text) + PADDING * 2
        if busy:
            width += SPINNER_PX + PADDING // 2
        place = QRect(over.center().x() - width // 2, over.top() + TOP_OFFSET, width, HEIGHT)
        if place != self.geometry():
            self.setGeometry(place)
        if not self.isVisible():
            self.show()
            if not self._excluded:
                self._excluded = screen_capture.exclude_from_capture(int(self.winId()))
        if busy and not self._spin.isActive():
            self._spin.start()
        elif not busy:
            self._spin.stop()
        self.update()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._spin.stop()
        super().hideEvent(event)

    def _advance(self) -> None:
        self._angle = (self._angle + SPINNER_STEP_DEG) % 360
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(theme.INK)
        fill.setAlpha(CARD_ALPHA)
        painter.setBrush(fill)
        painter.setPen(QPen(QColor(theme.SEAL), 1.2))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), HEIGHT / 2 - 1, HEIGHT / 2 - 1)
        left = PADDING
        if self._busy:
            ring = QRectF(left, (HEIGHT - SPINNER_PX) / 2, SPINNER_PX, SPINNER_PX)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(theme.INK_LINE), 3))
            painter.drawEllipse(ring)
            painter.setPen(QPen(QColor(theme.SEAL), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(ring, -self._angle * 16, SPINNER_ARC_DEG * 16)
            left += SPINNER_PX + PADDING // 2
        painter.setFont(self._font)
        painter.setPen(QColor(theme.PAPER))
        painter.drawText(QRect(left, 0, self.width() - left, HEIGHT), Qt.AlignmentFlag.AlignVCenter, self._text)
