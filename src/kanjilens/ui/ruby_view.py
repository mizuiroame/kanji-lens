"""Custom-painted text view with furigana above kanji (Qt rich text has no <ruby>)."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QKeyEvent, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..annotate import AnnotatedWord
from . import theme

PADDING = 18
WORD_GAP = 3
LINE_GAP = 14
RUBY_SCALE = 0.48
MIN_RUBY_PT = 7.0
UNDERLINE_H = 3


@dataclass(frozen=True)
class _Cell:
    text: str
    ruby: str | None
    rect: QRectF  # base text box (ruby is drawn above it)


@dataclass(frozen=True)
class _Laid:
    index: int
    cells: tuple[_Cell, ...]
    bounds: QRectF  # whole word including ruby band


class RubyView(QWidget):
    wordActivated = Signal(int)  # left click / Enter
    wordContextRequested = Signal(int, QPoint)  # right click / menu key (global pos)
    toggleKnownRequested = Signal(int)  # K key
    studyRequested = Signal(int)  # S key

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._words: list[AnnotatedWord] = []
        self._layout: list[_Laid] = []
        self._selected: int | None = None
        self._hover: int | None = None
        self._show_jlpt = True
        self._show_ruby = True
        self._content_height = 0
        self._fit = False  # as tall as its text, as wide as it is given (a card of the game panel)
        self._placeholder = "Capture the screen or paste Japanese text to start"
        self.set_font_size(26)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    # --- public API ------------------------------------------------------
    def fit_to_content(self) -> None:
        """Take the width given and wrap to it; only as tall as the text."""
        self._fit = True
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._relayout()

    def set_font_size(self, points: int, ruby_scale: float = RUBY_SCALE, min_ruby_pt: float = MIN_RUBY_PT) -> None:
        self._base_font = theme.japanese_font(points)
        self._ruby_font = QFont(self._base_font)
        self._ruby_font.setPointSizeF(max(min_ruby_pt, points * ruby_scale))
        self._relayout()

    def set_placeholder(self, text: str) -> None:
        self._placeholder = text
        self.update()

    def set_show_jlpt(self, enabled: bool) -> None:
        self._show_jlpt = enabled
        self.update()

    def set_show_ruby(self, enabled: bool) -> None:
        self._show_ruby = enabled
        self._relayout()

    def set_words(self, words: list[AnnotatedWord]) -> None:
        self._words = list(words)
        self._selected = next((i for i, w in enumerate(self._words) if w.word.is_content), None)
        self._hover = None
        self._relayout()

    def words(self) -> list[AnnotatedWord]:
        return list(self._words)

    def selected_index(self) -> int | None:
        return self._selected

    def select(self, index: int | None) -> None:
        if index is not None and not 0 <= index < len(self._words):
            return
        self._selected = index
        self.update()

    def index_at(self, pos) -> int | None:
        point = QPoint(int(pos.x()), int(pos.y()))
        for laid in self._layout:
            if laid.bounds.contains(point):
                return laid.index
        return None

    def word_rect(self, index: int) -> QRectF | None:
        return next((l.bounds for l in self._layout if l.index == index), None)

    # --- layout ----------------------------------------------------------
    def _relayout(self) -> None:
        base = QFontMetricsF(self._base_font)
        ruby = QFontMetricsF(self._ruby_font)
        ruby_band = ruby.height() if self._show_ruby else 0.0
        line_h = ruby_band + base.height() + UNDERLINE_H + LINE_GAP
        max_x = max(self.width() - PADDING, PADDING + 200)
        x, y = float(PADDING), float(PADDING)
        laid: list[_Laid] = []
        for index, aw in enumerate(self._words):
            pieces = []
            width = 0.0
            for seg in aw.segments:
                text_w = base.horizontalAdvance(seg.text)
                ruby_text = seg.ruby if self._show_ruby else None
                ruby_w = ruby.horizontalAdvance(ruby_text) if ruby_text else 0.0
                cell_w = max(text_w, ruby_w)
                pieces.append((seg.text, ruby_text, cell_w))
                width += cell_w
            if x + width > max_x and x > PADDING:
                x, y = float(PADDING), y + line_h
            cells, cx = [], x
            for text, ruby_text, cell_w in pieces:
                cells.append(_Cell(text, ruby_text, QRectF(cx, y + ruby_band, cell_w, base.height())))
                cx += cell_w
            laid.append(_Laid(index, tuple(cells), QRectF(x - 2, y, width + 4, ruby_band + base.height() + UNDERLINE_H + 2)))
            x += width + WORD_GAP
        self._layout = laid
        self._content_height = int(y + line_h + PADDING) if self._words else 0
        if self._fit:
            self.setFixedHeight(self._content_height)
        else:
            self.setMinimumHeight(max(self._content_height, 80))
        self.updateGeometry()
        self.update()

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self._relayout()

    def sizeHint(self) -> QSize:  # noqa: N802
        if self._fit:
            return QSize(PADDING * 2 + 200, self._content_height)
        return QSize(640, max(self._content_height, 120))

    # --- painting --------------------------------------------------------
    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        if not self._words:
            painter.setPen(QColor(theme.PAPER_DIM))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._placeholder)
            return
        for laid in self._layout:
            self._paint_word(painter, laid)

    def _paint_word(self, painter: QPainter, laid: _Laid) -> None:
        aw = self._words[laid.index]
        if laid.index == self._selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.SEAL_SOFT))
            painter.drawRoundedRect(laid.bounds, 6, 6)
        elif laid.index == self._hover and aw.word.is_content:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.INK_RAISED))
            painter.drawRoundedRect(laid.bounds, 6, 6)

        # Known words keep full colour (they lose furigana, and their JLPT bar is dotted);
        # only particles and punctuation are dimmed.
        text_color = QColor(theme.PAPER if aw.word.is_content else theme.PAPER_DIM)
        for cell in laid.cells:
            painter.setFont(self._base_font)
            painter.setPen(text_color)
            painter.drawText(cell.rect, Qt.AlignmentFlag.AlignCenter, cell.text)
            if cell.ruby:
                ruby_h = QFontMetricsF(self._ruby_font).height()
                ruby_rect = QRectF(cell.rect.x(), cell.rect.y() - ruby_h, cell.rect.width(), ruby_h)
                painter.setFont(self._ruby_font)
                painter.setPen(QColor(theme.RUBY))
                painter.drawText(ruby_rect, Qt.AlignmentFlag.AlignCenter, cell.ruby)

        if self._show_jlpt and aw.word.is_content:
            first, last = laid.cells[0].rect, laid.cells[-1].rect
            bar = QRectF(first.left() + 1, first.bottom() + 1, last.right() - first.left() - 2, UNDERLINE_H)
            if aw.known:
                pen = QPen(theme.jlpt_color(aw.jlpt), UNDERLINE_H)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                pen.setDashPattern([1, 1.2])
                painter.setPen(pen)
                painter.drawLine(QPointF(bar.left(), bar.center().y()), QPointF(bar.right(), bar.center().y()))
                return
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.jlpt_color(aw.jlpt))
            painter.drawRoundedRect(bar, 1.5, 1.5)

    # --- interaction -----------------------------------------------------
    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        hover = self.index_at(event.position())
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.CursorShape.PointingHandCursor if hover is not None else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = None
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        index = self.index_at(event.position())
        if index is None:
            return
        self.select(index)
        if event.button() == Qt.MouseButton.RightButton:
            self.wordContextRequested.emit(index, event.globalPosition().toPoint())
        else:
            self.wordActivated.emit(index)

    def _step(self, delta: int) -> None:
        """Move selection to the next content word (skips particles/punctuation)."""
        if not self._words:
            return
        index = self._selected if self._selected is not None else (-1 if delta > 0 else len(self._words))
        while True:
            index += delta
            if not 0 <= index < len(self._words):
                return
            if self._words[index].word.is_content:
                self.select(index)
                self.wordActivated.emit(index)
                return

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_D):
            self._step(1)
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_A):
            self._step(-1)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self._selected is not None:
            self.wordActivated.emit(self._selected)
        elif key == Qt.Key.Key_K and self._selected is not None:
            self.toggleKnownRequested.emit(self._selected)
        elif key == Qt.Key.Key_S and self._selected is not None:
            self.studyRequested.emit(self._selected)
        elif key == Qt.Key.Key_Menu and self._selected is not None:
            rect = self.word_rect(self._selected)
            if rect is not None:
                self.wordContextRequested.emit(self._selected, self.mapToGlobal(rect.bottomLeft().toPoint()))
        else:
            super().keyPressEvent(event)
