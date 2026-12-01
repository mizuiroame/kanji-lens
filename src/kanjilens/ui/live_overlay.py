"""Floating, translucent furigana panel that sits over the game.

It never takes keyboard focus (the game keeps receiving input), can be dragged
by its header, and shows a compact dictionary popup when a word is clicked.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizeGrip,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..annotate import AnnotatedWord
from . import theme
from .ruby_view import RubyView

PANEL_ALPHA = 218
POPUP_SIZE = (380, 320)
MIN_WIDTH = 360
GAP_TO_REGION = 8

_STATUS_STYLE = {
    "live": (theme.JLPT_COLORS[5], "● live"),
    "reading": (theme.RUBY, "◌ reading…"),
    "paused": (theme.PAPER_DIM, "Ⅱ paused"),
    "error": (theme.SEAL, "● error"),
}


class WordPopup(QFrame):
    """Compact dictionary card; closes when clicking anywhere else."""

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.browser = QTextBrowser()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.browser)
        self.resize(*POPUP_SIZE)
        self.setStyleSheet(f"QFrame {{ border: 1px solid {theme.SEAL}; border-radius: 8px; }}")

    def show_html(self, html: str, anchor: QPoint) -> None:
        self.browser.setHtml(html)
        screen = self.screen().availableGeometry() if self.screen() else QRect(0, 0, 1920, 1080)
        x = min(anchor.x(), screen.right() - self.width())
        y = anchor.y() if anchor.y() + self.height() < screen.bottom() else anchor.y() - self.height() - 60
        self.move(max(screen.left(), x), max(screen.top(), y))
        self.show()


class LiveOverlay(QWidget):
    pauseToggled = Signal(bool)
    pickRegionRequested = Signal()
    openMainRequested = Signal()
    closed = Signal()
    sizeStepped = Signal(int)  # -1 smaller, +1 larger
    moved = Signal(QPoint)

    def __init__(self, font_size: int = 24) -> None:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("KanjiLens overlay")
        self.setStyleSheet("QWidget { background: transparent; }"
                           f"QToolButton {{ color: {theme.PAPER_DIM}; border: none; padding: 2px 6px; font-size: 11pt; }}"
                           f"QToolButton:hover {{ color: {theme.PAPER}; background: {theme.INK_LINE}; border-radius: 4px; }}"
                           f"QToolButton:checked {{ color: {theme.RUBY}; }}")
        self._drag_from: QPoint | None = None
        self.popup = WordPopup()

        self.status_label = QLabel()
        smaller_button = self._button("A−", "Smaller text")
        smaller_button.clicked.connect(lambda: self.sizeStepped.emit(-1))
        larger_button = self._button("A+", "Larger text")
        larger_button.clicked.connect(lambda: self.sizeStepped.emit(+1))
        self.pause_button = self._button("Ⅱ", "Pause / resume live reading", checkable=True)
        self.pause_button.toggled.connect(self.pauseToggled)
        region_button = self._button("⌖", "Pick the text area to watch")
        region_button.clicked.connect(self.pickRegionRequested)
        open_button = self._button("⧉", "Open the full reader window")
        open_button.clicked.connect(self.openMainRequested)
        close_button = self._button("✕", "Stop live mode")
        close_button.clicked.connect(self.close)

        header = QHBoxLayout()
        header.setContentsMargins(12, 6, 6, 0)
        header.addWidget(self.status_label)
        header.addStretch(1)
        for button in (smaller_button, larger_button, self.pause_button, region_button, open_button, close_button):
            header.addWidget(button)

        self.ruby = RubyView()
        self.ruby.set_font_size(font_size)
        self.ruby.set_placeholder("Waiting for text in the watched area…")
        self.ruby.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        grip_row = QHBoxLayout()
        grip_row.setContentsMargins(0, 0, 2, 2)
        grip_row.addStretch(1)
        grip_row.addWidget(QSizeGrip(self))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(header)
        layout.addWidget(self.ruby, 1)
        layout.addLayout(grip_row)
        self.setMinimumWidth(MIN_WIDTH)
        self.set_status("live")

    def _button(self, text: str, tip: str, checkable: bool = False) -> QToolButton:
        button = QToolButton(text=text, toolTip=tip, checkable=checkable)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    # --- content ---------------------------------------------------------
    def set_words(self, words: list[AnnotatedWord]) -> None:
        self.ruby.set_words(words)
        self.ruby.select(None)  # no selection highlight over the game
        self._fit_height()

    def set_status(self, state: str, detail: str = "") -> None:
        color, text = _STATUS_STYLE.get(state, _STATUS_STYLE["live"])
        self.status_label.setText(f'<span style="color:{color}; font-size:9pt;">{text}</span>'
                                  + (f'<span style="color:{theme.PAPER_DIM}; font-size:9pt;">  {detail}</span>' if detail else ""))

    def set_paused(self, paused: bool) -> None:
        self.pause_button.blockSignals(True)
        self.pause_button.setChecked(paused)
        self.pause_button.blockSignals(False)
        self.set_status("paused" if paused else "live")

    def _fit_height(self) -> None:
        """Grow/shrink vertically to the text; width is the user's choice."""
        self.layout().activate()
        height = self.layout().minimumSize().height()
        if height != self.height():
            self.resize(self.width(), height)

    def place_near(self, region_global: QRect) -> None:
        """Put the panel just above the watched area, or below it if there's no room."""
        available = self.screen().availableGeometry() if self.screen() else QRect(0, 0, 1920, 1080)
        width = max(region_global.width(), MIN_WIDTH)
        self.resize(width, self.sizeHint().height())
        y = region_global.top() - self.height() - GAP_TO_REGION
        if y < available.top():
            y = region_global.bottom() + GAP_TO_REGION
        x = min(max(region_global.left(), available.left()), available.right() - width)
        self.move(x, y)

    # --- painting & dragging ------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        panel = QColor(theme.INK)
        panel.setAlpha(PANEL_ALPHA)
        painter.setBrush(panel)
        painter.setPen(QPen(QColor(theme.INK_LINE), 1))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 10, 10)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_from is not None:
            self.move(event.globalPosition().toPoint() - self._drag_from)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_from is not None:
            self._drag_from = None
            self.moved.emit(self.pos())

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            QTimer.singleShot(0, self._fit_height)  # text re-wrapped; adjust height after layout

    def closeEvent(self, event) -> None:  # noqa: N802
        self.popup.hide()
        super().closeEvent(event)
        self.closed.emit()
