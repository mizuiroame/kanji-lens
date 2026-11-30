"""The hover card and the word underline drawn over the game.

Both are input-transparent (the game keeps every click and key), never take
focus, and on Windows are excluded from screen capture so KanjiLens never
reads its own popups.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QScreen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QVBoxLayout, QWidget

from ..annotate import AnnotatedWord
from ..capture import screen as screen_capture
from . import theme
from .ruby_view import RubyView
from .targets import screen_for

CARD_WIDTH = 940
WORD_COLUMN_PX = 290
CARD_ALPHA = 240
CURSOR_OFFSET = QPoint(18, 22)
SENTENCE_FONT_PT = 20
SENTENCE_RUBY_SCALE = 0.65  # furigana big enough to read at a glance (13pt)
SENTENCE_MIN_RUBY_PT = 13.0
UNDERLINE_PX = 3

OVERLAY_FLAGS = (
    Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.Tool
    | Qt.WindowType.WindowDoesNotAcceptFocus
    | Qt.WindowType.WindowTransparentForInput
)


def make_passive(widget: QWidget) -> None:
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def go_to_screen(widget: QWidget, point: QPoint) -> QScreen:
    """Hand an overlay over to the screen ``point`` is on, before it is placed there."""
    target = screen_for(point)
    if isinstance(target, QScreen) and target is not widget.screen():
        # Changing scale (100% -> 150%) while visible leaves the wrong size behind.
        widget.hide()
        widget.setScreen(target)
    return target


class HoverCard(QWidget):
    """Two columns so the card grows sideways, not down over the game text:
    left = the word (reading, JLPT, meanings, grammar); right = the sentence
    with readable furigana and its translation."""

    def __init__(self) -> None:
        super().__init__(None, OVERLAY_FLAGS)
        make_passive(self)
        self.setWindowTitle("KanjiLens hover")
        self.setStyleSheet(f"QWidget {{ background: transparent; color: {theme.PAPER}; }}"
                           f"QLabel#caption {{ color: {theme.PAPER_DIM}; font-size: 8.5pt; letter-spacing: 1px; }}")
        self.header = QLabel(textFormat=Qt.TextFormat.RichText, wordWrap=True)
        self.header.setFixedWidth(WORD_COLUMN_PX)
        self.header.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        caption = QLabel("SENTENCE")
        caption.setObjectName("caption")
        self.sentence = RubyView()
        self.sentence.set_font_size(SENTENCE_FONT_PT, ruby_scale=SENTENCE_RUBY_SCALE, min_ruby_pt=SENTENCE_MIN_RUBY_PT)
        self.sentence.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.translation = QLabel(wordWrap=True)
        self.translation.setStyleSheet(f"color: {theme.PAPER}; font-size: 12pt;")
        translation_caption = QLabel("TRANSLATION · machine, approximate")
        translation_caption.setObjectName("caption")
        right = QVBoxLayout()
        right.setSpacing(4)
        right.addWidget(caption)
        right.addWidget(self.sentence)
        right.addSpacing(6)
        right.addWidget(translation_caption)
        right.addWidget(self.translation)
        right.addStretch(1)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.VLine)
        divider.setStyleSheet(f"color: {theme.INK_LINE};")
        columns = QHBoxLayout()
        columns.setSpacing(14)
        columns.addWidget(self.header, 0, Qt.AlignmentFlag.AlignTop)
        columns.addWidget(divider)
        columns.addLayout(right, 1)

        self.footer = QLabel(textFormat=Qt.TextFormat.RichText)
        self.footer.setObjectName("caption")
        layout = QVBoxLayout(self)
        # Windows refuses to shrink a window below its minimum size. If the layout sets one, it
        # lags behind the content: Qt and Windows end up with different sizes and everything
        # drawn from then on is lost (the card stayed frozen on an earlier word).
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        layout.setContentsMargins(16, 12, 16, 10)
        layout.setSpacing(6)
        layout.addLayout(columns)
        layout.addWidget(self.footer)
        self._excluded = False

    def show_word(self, header_html: str, sentence_words: list[AnnotatedWord], highlight: int | None,
                  translation: str, footer: str) -> None:
        self.header.setText(header_html)
        self.sentence.set_words(sentence_words)
        self.sentence.select(highlight)
        self.translation.setText(translation)
        self.footer.setText(footer)
        self._fit()

    def set_translation(self, text: str) -> None:
        self.translation.setText(text)
        self._fit()

    def _fit(self) -> None:
        self.layout().activate()
        self.resize(CARD_WIDTH, self.layout().totalHeightForWidth(CARD_WIDTH))

    def show_near(self, cursor: QPoint) -> None:
        target = go_to_screen(self, cursor)
        if not self.isVisible():
            self._fit()  # the position below depends on the size
        screen = target.availableGeometry()
        pos = cursor + CURSOR_OFFSET
        if pos.x() + self.width() > screen.right():
            pos.setX(cursor.x() - self.width() - CURSOR_OFFSET.x())
        if pos.y() + self.height() > screen.bottom():
            pos.setY(cursor.y() - self.height() - CURSOR_OFFSET.y())
        self.move(max(screen.left(), pos.x()), max(screen.top(), pos.y()))
        if not self.isVisible():
            self.show()
            self._fit()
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
        super().__init__(None, OVERLAY_FLAGS)
        make_passive(self)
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
