"""The hover card and the word underline drawn over the game.

Both are input-transparent (the game keeps every click and key), never take
focus, and on Windows are excluded from screen capture so KanjiLens never
reads its own popups.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..annotate import AnnotatedWord
from ..capture import screen as screen_capture
from . import theme
from .ruby_view import RubyView

CARD_WIDTH = 440
CARD_ALPHA = 240
CURSOR_OFFSET = QPoint(18, 22)
SENTENCE_FONT_PT = 15
UNDERLINE_PX = 3

_OVERLAY_FLAGS = (
    Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.Tool
    | Qt.WindowType.WindowDoesNotAcceptFocus
    | Qt.WindowType.WindowTransparentForInput
)


def _make_passive(widget: QWidget) -> None:
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


class HoverCard(QWidget):
    def __init__(self) -> None:
        super().__init__(None, _OVERLAY_FLAGS)
        _make_passive(self)
        self.setWindowTitle("KanjiLens hover")
        self.setStyleSheet(f"QWidget {{ background: transparent; color: {theme.PAPER}; }}"
                           f"QLabel#caption {{ color: {theme.PAPER_DIM}; font-size: 8.5pt; letter-spacing: 1px; }}")
        self.header = QLabel(textFormat=Qt.TextFormat.RichText, wordWrap=True)
        caption = QLabel("SENTENCE")
        caption.setObjectName("caption")
        self.sentence = RubyView()
        self.sentence.set_font_size(SENTENCE_FONT_PT)
        self.sentence.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.translation = QLabel(wordWrap=True)
        self.translation.setStyleSheet(f"color: {theme.PAPER}; font-style: italic;")
        self.footer = QLabel()
        self.footer.setObjectName("caption")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 10)
        layout.setSpacing(6)
        layout.addWidget(self.header)
        layout.addWidget(caption)
        layout.addWidget(self.sentence)
        layout.addWidget(self.translation)
        layout.addWidget(self.footer)
        self.setFixedWidth(CARD_WIDTH)
        self._excluded = False

    def show_word(self, header_html: str, sentence_words: list[AnnotatedWord], highlight: int | None,
                  translation: str, footer: str) -> None:
        self.header.setText(header_html)
        self.sentence.set_words(sentence_words)
        self.sentence.select(highlight)
        self.set_translation(translation)
        self.footer.setText(footer)
        self.adjustSize()

    def set_translation(self, text: str) -> None:
        self.translation.setText(text)
        self.translation.setVisible(bool(text))
        self.adjustSize()

    def show_near(self, cursor: QPoint) -> None:
        screen = self.screen().availableGeometry() if self.screen() else QRect(0, 0, 1920, 1080)
        pos = cursor + CURSOR_OFFSET
        if pos.x() + self.width() > screen.right():
            pos.setX(cursor.x() - self.width() - CURSOR_OFFSET.x())
        if pos.y() + self.height() > screen.bottom():
            pos.setY(cursor.y() - self.height() - CURSOR_OFFSET.y())
        self.move(max(screen.left(), pos.x()), max(screen.top(), pos.y()))
        if not self.isVisible():
            self.show()
            if not self._excluded:
                self._excluded = screen_capture.exclude_from_capture(int(self.winId()))

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(theme.INK)
        fill.setAlpha(CARD_ALPHA)
        painter.setBrush(fill)
        painter.setPen(QPen(QColor(theme.SEAL), 1.2))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 10, 10)


class WordHighlight(QWidget):
    """Underlines the hovered word directly on the game, across line breaks."""

    def __init__(self) -> None:
        super().__init__(None, _OVERLAY_FLAGS)
        _make_passive(self)
        self.setWindowTitle("KanjiLens highlight")
        self._rects: list[QRect] = []
        self._excluded = False

    def show_rects(self, rects: list[QRect]) -> None:
        """``rects``: global logical coordinates of the word's character boxes."""
        if not rects:
            self.hide()
            return
        bounds = rects[0]
        for rect in rects[1:]:
            bounds = bounds.united(rect)
        bounds = bounds.adjusted(-2, -2, 2, UNDERLINE_PX + 4)
        self.setGeometry(bounds)
        self._rects = [r.translated(-bounds.topLeft()) for r in rects]
        if not self.isVisible():
            self.show()
            if not self._excluded:
                self._excluded = screen_capture.exclude_from_capture(int(self.winId()))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tint = QColor(theme.SEAL)
        tint.setAlpha(40)
        for rect in self._rects:
            painter.fillRect(rect, tint)
            painter.fillRect(QRect(rect.left(), rect.bottom() + 1, rect.width(), UNDERLINE_PX), QColor(theme.SEAL))
