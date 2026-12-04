"""One card of the game panel: a line of the game with furigana, its translation, grammar and words to study.

Only shows and tells: what a click does is decided by PanelSession."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from html import escape

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..annotate import AnnotatedWord
from ..text.align import highlighted_html
from ..text.grammar_notes import GrammarNote
from . import theme
from .ruby_view import RubyView

FLASH_MS = 900
MIN_RUBY_PT = 9


@dataclass(frozen=True)
class CardContent:
    text: str
    words: tuple[AnnotatedWord, ...]
    translation: str  # or what to show meanwhile
    translated: bool  # False while it is a note such as "translating…"
    notes: tuple[GrammarNote, ...]
    study: tuple[tuple[int, str], ...]  # (word index, lemma) for the "+ word" buttons
    studying: frozenset[str] = frozenset()  # lemmas added from this card
    focus: int | None = None  # the word under the mouse on the game
    highlight: tuple[int, int] | None = None  # what it became in the translation, [start, end)


class GameCardView(QFrame):
    wordClicked = Signal(int, int, QPoint)  # card id, word index, global position
    wordMenuRequested = Signal(int, int, QPoint)
    studyRequested = Signal(int, int)  # card id, word index
    editRequested = Signal(int)
    readerRequested = Signal(int)
    deleteRequested = Signal(int)
    translateRequested = Signal(int)
    reportRequested = Signal(int)

    def __init__(self, card_id: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.card_id = card_id
        self.setObjectName("gameCard")
        self.ruby = RubyView()
        self.ruby.fit_to_content()
        self.ruby.wordActivated.connect(self._on_word)
        self.ruby.wordContextRequested.connect(lambda index, pos: self.wordMenuRequested.emit(self.card_id, index, pos))
        self.ruby.studyRequested.connect(lambda index: self.studyRequested.emit(self.card_id, index))
        self.translation = QLabel(wordWrap=True, textFormat=Qt.TextFormat.RichText,
                                  textInteractionFlags=Qt.TextInteractionFlag.TextSelectableByMouse)
        self.translation.setObjectName("cardTranslation")
        self.translate_link = QPushButton("Translate", flat=True, clicked=lambda: self.translateRequested.emit(self.card_id))
        self.notes = QLabel(wordWrap=True, textFormat=Qt.TextFormat.RichText)
        self.notes.setObjectName("cardNotes")
        self.words_row = QHBoxLayout()
        self.words_row.setSpacing(6)
        self._word_buttons: list[QPushButton] = []
        self._shown_buttons: tuple = ((), frozenset())
        corner = QHBoxLayout()  # small, out of the way, like the icons of a chat message
        corner.setSpacing(0)
        corner.addStretch(1)
        for text, tip, signal in (("Edit", "Correct what was read", self.editRequested),
                                  ("Reader", "Open in the KanjiLens reader", self.readerRequested),
                                  ("Report", "Report a wrong reading or translation (opens a GitHub issue)",
                                   self.reportRequested),
                                  ("✕", "Remove this card", self.deleteRequested)):
            button = QToolButton(text=text, toolTip=tip, autoRaise=True)
            button.setObjectName("cardAction")
            button.clicked.connect(lambda _=False, s=signal: s.emit(self.card_id))
            corner.addWidget(button)
        self.words_row.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 4, 6, 10)
        layout.setSpacing(6)
        layout.addLayout(corner)
        layout.addWidget(self.ruby)
        layout.addWidget(self.translation)
        layout.addWidget(self.translate_link, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.notes)
        layout.addLayout(self.words_row)
        self._flash = QTimer(self, singleShot=True, interval=FLASH_MS, timeout=lambda: self._set_flash(False))
        self.content: CardContent | None = None

    def set_font_size(self, points: int) -> None:
        self.ruby.set_font_size(points, min_ruby_pt=MIN_RUBY_PT)

    def set_show_ruby(self, enabled: bool) -> None:
        self.ruby.set_show_ruby(enabled)

    def set_show_jlpt(self, enabled: bool) -> None:
        self.ruby.set_show_jlpt(enabled)

    def show_content(self, content: CardContent) -> None:
        before = self.content
        if before is None or content.words != before.words:
            self.ruby.set_words(list(content.words))
            self.ruby.select(content.focus)  # nothing is chosen until it is clicked or hovered on the game
        elif content.focus != before.focus:
            self.ruby.select(content.focus)
        self.content = content
        self.translation.setText(highlighted_html(content.translation, content.highlight, theme.SEAL))
        self.translation.setProperty("pending", not content.translated)
        self.translation.style().polish(self.translation)
        self.translate_link.setVisible(not content.translated and not content.translation)
        self.notes.setText(_notes_html(content.text, content.notes))
        self.notes.setVisible(bool(content.notes))
        self._show_word_buttons(content.study, content.studying)

    def _show_word_buttons(self, study: Sequence[tuple[int, str]], studying: frozenset[str]) -> None:
        if self._shown_buttons == (tuple(study), studying):
            return
        self._shown_buttons = (tuple(study), studying)
        for button in self._word_buttons:
            self.words_row.removeWidget(button)
            button.hide()
            button.deleteLater()
        self._word_buttons = []
        for index, lemma in study:
            done = lemma in studying
            button = QPushButton(f"✓ {lemma}" if done else f"+ {lemma}", enabled=not done)
            button.setObjectName("studyWord")
            button.setToolTip("Added to Study" if done else f"Study {lemma}")
            button.clicked.connect(lambda _=False, i=index: self.studyRequested.emit(self.card_id, i))
            self.words_row.insertWidget(len(self._word_buttons), button)
            self._word_buttons.append(button)

    def flash(self) -> None:
        """Translate found this line again: show which card it is."""
        self._set_flash(True)
        self._flash.start()

    def _set_flash(self, on: bool) -> None:
        self.setProperty("flash", on)
        self.style().polish(self)

    def _on_word(self, index: int) -> None:
        rect = self.ruby.word_rect(index)
        point = self.ruby.mapToGlobal(rect.bottomLeft().toPoint()) if rect is not None else self.mapToGlobal(QPoint(0, 0))
        self.wordClicked.emit(self.card_id, index, point)


def _notes_html(text: str, notes: Sequence[GrammarNote]) -> str:
    rows = []
    for n in notes:
        part = escape(text[n.start:n.end])
        rows.append(f'<span style="color:{theme.RUBY};">💡 {part}</span> — {escape(n.note)}')
    return "<br>".join(rows)
