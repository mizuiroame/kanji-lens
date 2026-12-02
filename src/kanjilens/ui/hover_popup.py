"""The hover card and the word underline drawn over the game.

Both are input-transparent (the game keeps every click and key), never take
focus, and on Windows are excluded from screen capture so KanjiLens never
reads its own popups.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QScreen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLayout, QVBoxLayout, QWidget

from ..annotate import AnnotatedWord
from ..capture import screen as screen_capture
from . import theme
from .ruby_view import RubyView
from .targets import screen_for
from .text_size import scaled_html

CARD_WIDTH = 940
WORD_COLUMN_PX = 290
CARD_ALPHA = 240
CURSOR_OFFSET = QPoint(18, 22)
SENTENCE_FONT_PT = 20
TRANSLATION_PT = 12
SCREEN_MARGIN_PX = 40
MAX_COLUMN_SHARE = 0.4  # on a narrow screen the sentence still needs room
SENTENCE_RUBY_SCALE = 0.65  # furigana big enough to read at a glance (13pt)
SENTENCE_MIN_RUBY_PT = 13.0
UNDERLINE_PX = 3
WORD_GAP_PX = 10  # between the word on the game and the card
CLEAR_GAP_PX = 8  # between the card and a window it keeps off (the game panel)
MIN_ROOM_PX = 600  # the card at 100 % text is comfortable from here; less, and it is narrowed to fit
HARD_FLOOR_PX = 360  # narrower than this beside that window, the card goes over it after all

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
        self.header.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        caption = QLabel("SENTENCE")
        caption.setObjectName("caption")
        self.sentence = RubyView()
        self.sentence.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.translation = QLabel(wordWrap=True, textFormat=Qt.TextFormat.RichText)  # the word's meaning marked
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
        self._keep_clear: Callable[[], QRect | None] = lambda: None
        self._room: int | None = None  # the width left beside the window it keeps off
        self._header_html = ""
        self.set_text_percent(100)

    def set_text_percent(self, percent: int) -> None:
        factor = percent / 100
        self._percent = percent
        self.header.setStyleSheet(f"font-size: {theme.BASE_PT * factor:.1f}pt;")
        self.header.setText(scaled_html(self._header_html, percent))
        self.sentence.set_font_size(round(SENTENCE_FONT_PT * factor), ruby_scale=SENTENCE_RUBY_SCALE,
                                    min_ruby_pt=SENTENCE_MIN_RUBY_PT * factor)
        self.translation.setStyleSheet(f"color: {theme.PAPER}; font-size: {TRANSLATION_PT * factor:.1f}pt;")
        self._fit()

    def show_word(self, header_html: str, sentence_words: list[AnnotatedWord], highlight: int | None,
                  translation: str, footer: str) -> None:
        self._header_html = header_html
        self.header.setText(scaled_html(header_html, self._percent))
        self.sentence.set_words(sentence_words)
        self.sentence.select(highlight)
        self.translation.setText(translation)
        self.footer.setText(footer)
        self._fit()

    def set_show_ruby(self, enabled: bool) -> None:
        self.sentence.set_show_ruby(enabled)
        self._fit()

    def set_show_jlpt(self, enabled: bool) -> None:
        self.sentence.set_show_jlpt(enabled)

    def set_translation(self, text: str) -> None:
        self.translation.setText(text)
        self._fit()

    def set_keep_clear(self, area: Callable[[], QRect | None]) -> None:
        """A window the card must not cover (global rect, None while there is none), such as the game panel."""
        self._keep_clear = area

    def _fit(self) -> None:
        widest = self.screen().availableGeometry().width() - SCREEN_MARGIN_PX
        if self._room is not None:
            widest = min(widest, self._room)
        width = min(round(CARD_WIDTH * self._percent / 100), widest)
        self.header.setFixedWidth(min(round(WORD_COLUMN_PX * self._percent / 100), round(width * MAX_COLUMN_SHARE)))
        for _ in range(2):  # the sentence only knows its height once it has the new width
            self.layout().activate()
            self.resize(width, self.layout().totalHeightForWidth(width))

    def show_near(self, cursor: QPoint) -> None:
        screen = self._screen_at(cursor)
        pos = cursor + CURSOR_OFFSET
        if pos.x() + self.width() > screen.right() + 1:
            pos.setX(cursor.x() - self.width() - CURSOR_OFFSET.x())
        if pos.y() + self.height() > screen.bottom() + 1:
            pos.setY(cursor.y() - self.height() - CURSOR_OFFSET.y())
        self._appear(screen, pos)

    def show_by(self, word: list[QRect]) -> None:
        """Under the word on the game (over it when there is no room), still while the mouse is on it."""
        bounds = word[0]
        for rect in word[1:]:
            bounds = bounds.united(rect)
        screen = self._screen_at(bounds.center())
        pos = QPoint(min(bounds.left(), screen.right() + 1 - self.width()), bounds.bottom() + WORD_GAP_PX)
        if pos.y() + self.height() > screen.bottom() + 1:
            pos.setY(bounds.top() - WORD_GAP_PX - self.height())
        self._appear(screen, pos)

    def _screen_at(self, point: QPoint) -> QRect:
        """Where the card may go: the screen of ``point``, without the window it keeps off."""
        target = go_to_screen(self, point)
        area = free_area(target.availableGeometry(), self._keep_clear(), point.x(),
                         min_room=round(MIN_ROOM_PX * self._percent / 100))
        room = area.width() if area != target.availableGeometry() else None
        if room != self._room:
            self._room = room
            self._fit()  # narrower beside the panel, or the full width again
        elif not self.isVisible():
            self._fit()  # the position depends on the size
        return area

    def _appear(self, area: QRect, pos: QPoint) -> None:
        x = max(area.left(), min(pos.x(), area.right() + 1 - self.width()))
        y = max(area.top(), min(pos.y(), area.bottom() + 1 - self.height()))  # a tall card stays on screen
        self.move(x, y)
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


def free_area(screen: QRect, clear: QRect | None, near_x: int, min_room: int = MIN_ROOM_PX) -> QRect:
    """The part of the screen beside ``clear`` on the side of ``near_x`` (or the wider one), or all of it
    when ``clear`` isn't on this screen or leaves no usable room. ``clear`` counts as full height: the game
    panel is as tall as the game.

    Covering the game is better than covering the panel: a side narrower than ``min_room`` is still taken
    (the card is narrowed to it) while it is at least HARD_FLOOR_PX."""
    if clear is None or not clear.intersects(screen):
        return screen
    left = QRect(screen.left(), screen.top(), clear.left() - CLEAR_GAP_PX - screen.left(), screen.height())
    right = QRect(clear.right() + 1 + CLEAR_GAP_PX, screen.top(), screen.right() - clear.right() - CLEAR_GAP_PX,
                  screen.height())
    sides = [side for side in (left, right) if side.width() >= min_room]
    if not sides:
        wider = max(left, right, key=QRect.width)
        return wider if wider.width() >= HARD_FLOOR_PX else screen
    on_side = [side for side in sides if side.left() <= near_x <= side.right()]
    return (on_side or sorted(sides, key=QRect.width, reverse=True))[0]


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
