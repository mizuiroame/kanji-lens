"""Study tab: one card at a time, Japanese first; the answer only after trying to remember it."""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from html import escape

from PySide6.QtCore import QSizeF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPixmap,
    QResizeEvent,
    QShortcut,
    QTextDocument,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTextBrowser,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import voice
from ..annotate import AnnotatedWord, without_ruby, word_at, word_spans
from ..config import MAX_NEW_PER_DAY
from ..dictionary.lookup import Entry
from ..known import KnownStore
from ..reader import Reader, WordDetail
from ..study import (
    AHEAD_DAYS,
    FORGOTTEN_DAYS,
    Practice,
    Rating,
    StudyCard,
    StudyStore,
    short_interval,
)
from . import detail_html, theme
from .ruby_view import RubyView
from .text_size import scaled_html

IMAGE_URL = QUrl("study:image")
IMAGE_MARGIN = 48  # frames, margins and the scroll bar beside the picture
MIN_IMAGE_WIDTH = 120
ZOOM_SHARE = 0.85  # of the screen
SENTENCE_PT = 22
MIN_SENTENCE_PT = 8
REFRESH_MS = 30_000  # cards become due while the window is open
MAX_ANSWER_MS = 60_000  # the user left; that isn't thinking time
RATING_NAMES = {Rating.Again: "Again", Rating.Hard: "Hard", Rating.Good: "Good", Rating.Easy: "Easy"}
EMPTY = ("Nothing to study yet. Point at a word in the game and press Ctrl+Alt+S, "
         "or right-click a word in the reader.")
DONE = ("Done for now. New cards and reviews will appear here when it's time. "
        "To go through words again now, use Practice.")
PRACTICE_NAMES = {
    Practice.FORGOTTEN: f"Words I forgot lately (last {FORGOTTEN_DAYS} days)",
    Practice.AHEAD: f"Review ahead (the next {AHEAD_DAYS} days)",
    Practice.ALL: "All my words, mixed",
}
NOTHING_TO_PRACTICE = "No words to practise that way yet."
PRACTICE_DONE = "Practice done. Your reviews come back as before."


def front_html(card: StudyCard) -> str:
    """The bare word; a sentence is drawn apart, with furigana."""
    if card.sentence:
        return ""
    return f'<div align="center" style="font-size:34pt; color:{theme.PAPER};">{escape(card.lemma)}</div>'


def back_html(card: StudyCard, front: str, detail: WordDetail | None, entries: Sequence[Entry],
              known: bool, image_width: int) -> str:
    """``image_width`` is 0 without a picture."""
    parts = [front, f'<hr style="border:0; background:{theme.INK_LINE};">'] if front else []
    if detail is None:
        parts.append(detail_html.entry_html(card.lemma, entries))
    else:
        parts.append(detail_html.hover_html(detail, known))
    if card.translation:
        parts.append(f'<p style="color:{theme.PAPER_DIM}; margin-bottom:0;">Translation (machine, approximate)</p>'
                     f'<p style="font-size:12pt; margin-top:2px;">{escape(card.translation)}</p>')
    if image_width:
        parts.append(f'<p><a href="{IMAGE_URL.toString()}"><img src="{IMAGE_URL.toString()}" width="{image_width}"></a></p>')
    return "".join(parts)


class _Unscrolled(QTextBrowser):
    """As tall as its text: what contains it scrolls."""

    def __init__(self) -> None:
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    def _fit(self, size: QSizeF) -> None:
        frame = self.height() - self.viewport().height()
        self.setFixedHeight(math.ceil(size.height()) + max(0, frame))

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()


class PictureDialog(QDialog):
    """The picture as big as the screen allows; a click or any key puts it away."""

    def __init__(self, picture: QImage, title: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        ratio = parent.devicePixelRatioF()
        room = parent.screen().availableGeometry().size() * (ZOOM_SHARE * ratio)
        pixels = QPixmap.fromImage(picture.scaled(room, Qt.AspectRatioMode.KeepAspectRatio,
                                                  Qt.TransformationMode.SmoothTransformation))
        pixels.setDevicePixelRatio(ratio)
        label = QLabel()
        label.setPixmap(pixels)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        layout.addWidget(label)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.close()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        self.close()


class StudyPanel(QWidget):
    changed = Signal()  # an answer, an undo or a removal
    optionsChanged = Signal(bool, int)  # include known words, new per day
    knowRequested = Signal(str)  # mark this word as known
    removeRequested = Signal(str)  # stop studying it
    ankiSendRequested = Signal()
    ankiSaveRequested = Signal()
    ankiHelpRequested = Signal()
    sayRequested = Signal(str)  # the reading of the word, for Windows to say

    def __init__(self, store: StudyStore, known: KnownStore, reader: Reader, include_known: bool, new_per_day: int) -> None:
        super().__init__()
        self._store, self._known, self._reader = store, known, reader
        self._card: StudyCard | None = None
        self._front = ""
        self._html = ""
        self._picture = QImage()  # of the answer on screen
        self._percent = 100
        self._revealed = False
        self._follow = False  # keep the answer in sight, until the user scrolls
        self._shown_at = 0.0
        self._answers: list[int] = []  # reviews of this session: what can be undone
        self._learned: str | None = None
        self._build(include_known, new_per_day)
        self._timer = QTimer(self, interval=REFRESH_MS, timeout=self._tick)
        self._timer.start()
        self.refresh()

    def set_options(self, include_known: bool, new_per_day: int) -> None:
        """Changed in the settings window: shown here without being saved again."""
        for widget in (self.include_known, self.new_per_day):
            widget.blockSignals(True)
        self.include_known.setChecked(include_known)
        self.new_per_day.setValue(new_per_day)
        for widget in (self.include_known, self.new_per_day):
            widget.blockSignals(False)
        self._requeue()

    # --- construction ------------------------------------------------------
    def _practice_menu(self) -> QToolButton:
        button = QToolButton(text="Practice", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup,
                             toolTip="Go through words again now; it doesn't change when they come back")
        menu = QMenu(button)
        for kind, name in PRACTICE_NAMES.items():
            menu.addAction(name, lambda k=kind: self.start_practice(k))
        button.setMenu(menu)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        return button

    def _anki_menu(self) -> QToolButton:
        button = QToolButton(text="Anki", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup,
                             toolTip="Your Study words in Anki, with their sentence and picture")
        menu = QMenu(button)
        menu.addAction("Send all words to Anki", self.ankiSendRequested.emit)
        menu.addAction("Save as Anki deck (.apkg)…", self.ankiSaveRequested.emit)
        menu.addSeparator()
        menu.addAction("Connect Anki (AnkiConnect add-on)…", self.ankiHelpRequested.emit)
        button.setMenu(menu)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        return button

    def _build(self, include_known: bool, new_per_day: int) -> None:
        self.include_known = QCheckBox("Include known words", checked=include_known)
        self.include_known.setToolTip("Also review the words you marked as known. They come in a few a day, after the ones you marked to learn.")
        self.new_per_day = QSpinBox(minimum=0, maximum=MAX_NEW_PER_DAY, value=new_per_day)
        self.new_per_day.setToolTip("New words a day. Each one adds reviews to the following days.")
        self.include_known.toggled.connect(self._options_changed)
        self.new_per_day.valueChanged.connect(self._options_changed)
        self.new_per_day.editingFinished.connect(self.setFocus)  # back to the answer keys
        self.include_known.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.counts = QLabel(wordWrap=True)  # its length must not set the width of the window
        self.counts.setObjectName("caption")
        options = QHBoxLayout()
        options.addWidget(self.counts, 1)
        options.addWidget(QLabel("New a day"))
        options.addWidget(self.new_per_day)

        self._build_card()
        self.notice = QLabel(wordWrap=True)
        self.know_button = QPushButton("Mark as known")
        self.know_button.clicked.connect(self._know)
        self.end_practice_button = QPushButton("End practice")
        self.end_practice_button.clicked.connect(lambda: self.end_practice())
        self.end_practice_button.hide()
        self._practice: list[str] | None = None  # the words still to practise, while practising
        self._message = ""
        notice = QHBoxLayout()
        notice.addWidget(self.notice, 1)
        notice.addWidget(self.know_button)
        notice.addWidget(self.end_practice_button)

        self.show_button = QPushButton("Show answer  (Space)")
        self.show_button.clicked.connect(self.reveal)
        self.rating_buttons: dict[Rating, QPushButton] = {}
        answers = QHBoxLayout()
        answers.addWidget(self.show_button)
        for rating in Rating:
            button = QPushButton()
            button.clicked.connect(lambda _=False, r=rating: self.answer(r))
            self.rating_buttons[rating] = button
            answers.addWidget(button)
        self.undo_button = QPushButton("Undo")
        self.undo_button.setToolTip("Take back the last answer  (Ctrl+Z)")
        self.undo_button.clicked.connect(self.undo)
        self.voice_button = QPushButton("▶ Voice")
        self.voice_button.setToolTip("The game saying its line  (V)")
        self.voice_button.clicked.connect(self.play_voice)
        self.voice_button.hide()
        self.say_button = QPushButton("Say")
        self.say_button.setToolTip("Windows says the word  (S)")
        self.say_button.clicked.connect(self.say)
        self.say_button.hide()
        self.play_audio = voice.play
        self.remove_button = QPushButton("Stop studying this word")
        self.remove_button.clicked.connect(self.remove)
        self.anki_button = self._anki_menu()
        self.practice_button = self._practice_menu()
        more = QHBoxLayout()
        more.addWidget(self.undo_button)
        more.addWidget(self.voice_button)
        more.addWidget(self.say_button)
        more.addStretch(1)
        more.addWidget(self.practice_button)
        more.addWidget(self.anki_button)
        more.addWidget(self.remove_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.addWidget(self.include_known)
        layout.addLayout(options)
        layout.addWidget(self.scroll, 1)
        layout.addLayout(notice)
        layout.addLayout(answers)
        layout.addLayout(more)
        for button in (self.show_button, self.undo_button, self.remove_button, self.voice_button, self.say_button, self.end_practice_button, self.know_button, *self.rating_buttons.values()):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space must not press the last button again
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._shortcut("Ctrl+Z", self.undo)
        self._shortcut("V", self.play_voice)
        self._shortcut("S", self.say)
        for key in ("Space", "Return", "Enter"):
            self._shortcut(key, self._space)
        for rating in Rating:
            self._shortcut(str(int(rating)), lambda r=rating: self.answer(r))

    def _build_card(self) -> None:
        """The sentence (rich text has no furigana) and the rest below it; they scroll as one."""
        self.sentence = RubyView()
        self.sentence.set_show_jlpt(False)
        self.sentence.set_font_size(SENTENCE_PT)
        self.sentence.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)  # its words aren't buttons here
        self.view = _Unscrolled()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self.zoom)
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.sentence)
        column.addWidget(self.view)
        column.addStretch(1)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setWidget(body)
        bar = self.scroll.verticalScrollBar()
        bar.rangeChanged.connect(self._follow_answer)  # the layout may settle after the answer is asked for
        bar.actionTriggered.connect(self._stop_following)
        for widget in (self.sentence, self.view, self.scroll):
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # so that the answer keys always reach the panel

    def _shortcut(self, keys: str, slot) -> None:
        QShortcut(QKeySequence(keys), self, activated=slot, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)

    # --- queue ---------------------------------------------------------------
    def _queue(self) -> dict:
        return {"known": self._known.words(), "include_known": self.include_known.isChecked(),
                "new_per_day": self.new_per_day.value()}

    def total(self) -> int:
        return self._store.counts(**self._queue()).total

    def refresh(self) -> None:
        """The queue may have changed, but the card on screen stays until it is answered or no longer studied."""
        self._update_counts()
        if self._practice is not None:
            self._refresh_practice()
            return
        if self._card is None or not self._still_there(self._card.lemma):
            self._show(self._store.next_card(**self._queue()))
        else:
            self._show_sentence()  # what is known may have changed
            if self._revealed:  # or a translation came
                self._card = self._store.card(self._card.lemma) or self._card
                self._show_answer()
            self._update_buttons()

    def start(self) -> None:
        """Cards become due while it is shown."""
        self._timer.start()

    def stop(self) -> None:
        """Before the databases are closed, or while it isn't shown."""
        self._timer.stop()

    def _still_there(self, lemma: str) -> bool:
        known = lemma in self._known.words()
        return self.include_known.isChecked() if known else self._store.is_marked(lemma)

    def _tick(self) -> None:
        if self._card is None:
            self.refresh()
        else:
            self._update_counts()
        self.changed.emit()

    def _update_counts(self) -> None:
        c = self._store.counts(**self._queue())
        self.counts.setText(f"Learning {c.learning} · Review {c.review} · New {c.new}")

    def _show(self, card: StudyCard | None) -> None:
        self._card, self._revealed = card, False
        self._shown_at = time.monotonic()
        if card is None:
            self._front = ""
            self._set_html(f'<p style="color:{theme.PAPER_DIM};">{EMPTY if self._store.is_empty() else DONE}</p>')
        else:
            self._front = front_html(card)
            self._set_html(self._front)
        self._show_sentence()
        self.scroll.verticalScrollBar().setValue(0)
        self._update_buttons()

    def _show_sentence(self) -> None:
        """Furigana as in the reader; the word asked for gets its own only with the answer."""
        card = self._card
        self.sentence.setVisible(card is not None and bool(card.sentence))
        if card is None or not card.sentence:
            return
        words, asked = self._located(card)
        if not self._revealed:
            words = [without_ruby(aw) if i == asked or aw.word.lemma == card.lemma else aw for i, aw in enumerate(words)]
        self.sentence.set_words(words)
        self.sentence.select(asked)

    def _update_buttons(self) -> None:
        self.show_button.setVisible(self._card is not None and not self._revealed)
        answering = self._card is not None and self._revealed
        previews = self._store.preview(self._card.lemma) if answering and self._practice is None else {}
        for rating, button in self.rating_buttons.items():
            button.setVisible(answering)
            if answering:
                interval = f"\n{short_interval(previews[rating])}" if previews else ""
                button.setText(f"{RATING_NAMES[rating]}{interval}")
                button.setToolTip(f"Key {int(rating)}")
        self.undo_button.setEnabled(bool(self._answers) and self._practice is None)
        self.voice_button.setVisible(self._voice() is not None)
        self.say_button.setVisible(self._card is not None and self._revealed)
        self.remove_button.setVisible(self._card is not None and self._store.is_marked(self._card.lemma))
        practising = self._practice is not None
        if practising:
            text = (f"Practice: {len(self._practice)} to go. These answers don't change when words come back.")
        elif self._learned:
            text = f"You remember {self._learned} well by now."
        else:
            text = self._message
        self.notice.setText(text)
        self.notice.setVisible(bool(text))
        self.know_button.setVisible(self._learned is not None and not practising)
        self.end_practice_button.setVisible(practising)

    def _detail(self, card: StudyCard) -> WordDetail | None:
        """Dictionary data of the word as it is in its sentence (or on its own)."""
        words, index = self._located(card)
        if index is None or words[index].word.lemma != card.lemma:
            return None  # on its own the word may be split differently: never explain another one
        return self._reader.detail(words[index].word)

    def _located(self, card: StudyCard) -> tuple[list[AnnotatedWord], int | None]:
        """The words of the sentence and which of them is asked for."""
        text = card.sentence or card.lemma
        words = self._reader.annotate(text)
        return words, word_at(word_spans(text, words), card.start if card.sentence else 0)

    def _voice(self) -> bytes | None:
        """The game's voice with the word: only with the answer, as it says the word."""
        if self._card is None or not self._revealed:
            return None
        return self._store.audio(self._card.lemma)

    def say(self) -> None:
        """The word's reading (the kanji alone could be read another way)."""
        if self._card is None or not self._revealed:
            return
        detail = self._detail(self._card)
        entries = detail.entries if detail is not None else self._reader.entries(self._card.lemma)
        readings = entries[0].readings if entries else ()
        self.sayRequested.emit(readings[0] if readings else self._card.lemma)

    def play_voice(self) -> None:
        audio = self._voice()
        if audio:
            self.play_audio(audio)

    # --- answering -------------------------------------------------------------
    def _space(self) -> None:
        if self.new_per_day.hasFocus():  # Enter there confirms the number
            self.new_per_day.interpretText()
            self.setFocus()
        elif self.include_known.hasFocus():
            self.include_known.toggle()
        elif self._revealed:
            self.answer(Rating.Good)
        else:
            self.reveal()

    def reveal(self) -> None:
        if self._card is None or self._revealed:
            return
        self._message = ""
        self._revealed = True
        self._learned = None
        self._card = self._store.card(self._card.lemma) or self._card  # its translation may have come
        self._picture = QImage.fromData(self._store.image(self._card.lemma) or b"")
        self._show_answer()
        self._show_sentence()
        self._update_buttons()
        self._follow = True
        self._follow_answer()

    def _show_answer(self) -> None:
        card = self._card
        if not self._picture.isNull():
            self.view.document().addResource(QTextDocument.ResourceType.ImageResource, IMAGE_URL, self._picture)
        detail = self._detail(card)
        entries = () if detail is not None else self._reader.entries(card.lemma)
        known = self._known.is_word_known(card.lemma)
        self._set_html(back_html(card, self._front, detail, entries, known, self._image_width()))

    def _image_width(self) -> int:
        """All the tab has; 0 without a picture. From the tab: the scroll bar comes and goes with the height."""
        return 0 if self._picture.isNull() else max(MIN_IMAGE_WIDTH, self.width() - IMAGE_MARGIN)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self._revealed and not self._picture.isNull() and event.size().width() != event.oldSize().width():
            self._show_answer()

    def zoom(self) -> None:
        if self._revealed and self._card is not None and not self._picture.isNull():
            PictureDialog(self._picture, self._card.lemma, self).open()

    def _follow_answer(self) -> None:
        if self._follow:
            QTimer.singleShot(0, self, self._scroll_to_answer)  # once it is laid out

    def _stop_following(self) -> None:
        self._follow = False

    def _scroll_to_answer(self) -> None:
        """A long sentence must not leave the answer out of sight; it keeps the room that is left over."""
        if self._revealed and self._follow:
            top, bottom = self.view.y(), self.view.y() + self.view.height()
            self.scroll.verticalScrollBar().setValue(min(top, max(0, bottom - self.scroll.viewport().height())))

    def answer(self, rating: Rating) -> None:
        if self._card is None or not self._revealed:
            return
        if self._practice is not None:
            self._answer_practice(rating)
            return
        self._message = ""
        lemma, was_learned = self._card.lemma, self._card.learned
        elapsed = min(MAX_ANSWER_MS, round((time.monotonic() - self._shown_at) * 1000))
        card = self._store.review(lemma, rating, elapsed)
        self._answers = [*self._answers, self._store.last_review()]
        self._learned = lemma if card.learned and not was_learned and not self._known.is_word_known(lemma) else None
        self._next()

    def undo(self) -> None:
        if self._practice is not None:  # practice answers have nothing to take back; never a real one meanwhile
            return
        lemma = None
        while self._answers and lemma is None:  # skip answers of words removed since
            *rest, review_id = self._answers
            self._answers = rest
            lemma = self._store.undo(review_id)
        if lemma is not None:
            self._learned = None
            self._next(lemma)
        self._update_buttons()

    def remove(self) -> None:
        if self._card is None:
            return
        self.removeRequested.emit(self._card.lemma)

    def _next(self, lemma: str | None = None) -> None:
        self._revealed = False
        self._message = ""
        card = (self._store.card(lemma) or self._store.unseen(lemma)) if lemma and self._still_there(lemma) else None
        self._show(card or self._store.next_card(**self._queue()))
        self._update_counts()
        self.changed.emit()

    # --- practice ------------------------------------------------------------------
    @property
    def practicing(self) -> bool:
        """Each Study tab practises on its own (the game panel's too); nothing is shared but the store."""
        return self._practice is not None

    def start_practice(self, kind: Practice) -> None:
        words = self._store.practice(kind)
        self._learned = None
        if not words:
            self._message = NOTHING_TO_PRACTICE
            self._update_buttons()
            return
        self._practice, self._message = words, ""
        self._show_practice()

    def end_practice(self, done: bool = False) -> None:
        self._practice = None
        self._message = PRACTICE_DONE if done else ""
        self._show(self._store.next_card(**self._queue()))
        self._update_counts()

    def _show_practice(self) -> None:
        while self._practice and self._store.card(self._practice[0]) is None:  # removed meanwhile
            self._practice = self._practice[1:]
        if not self._practice:
            self.end_practice(done=True)
            return
        self._show(self._store.card(self._practice[0]))

    def _answer_practice(self, rating: Rating) -> None:
        """Again: once more at the end; the rest are done. Nothing moves in the schedule."""
        lemma = self._card.lemma
        self._store.practiced(lemma, rating)
        rest = self._practice[1:]
        self._practice = [*rest, lemma] if rating == Rating.Again else rest
        self._show_practice()

    def _refresh_practice(self) -> None:
        if self._card is None or self._store.card(self._card.lemma) is None:  # known meanwhile: practised all the same
            self._show_practice()
        else:
            self._update_buttons()

    def _know(self) -> None:
        lemma, self._learned = self._learned, None
        if lemma:
            self.knowRequested.emit(lemma)
        self._update_buttons()

    # --- options and looks -------------------------------------------------------
    def _options_changed(self) -> None:
        self.optionsChanged.emit(self.include_known.isChecked(), self.new_per_day.value())
        self._requeue()

    def _requeue(self) -> None:
        if self._practice is not None:
            self._update_counts()
            self.changed.emit()
            return
        if self._revealed and self._card is not None and self._still_there(self._card.lemma):
            self._update_counts()  # being answered
        else:
            self._update_counts()
            self._show(self._store.next_card(**self._queue()))
        self.changed.emit()

    def set_text_percent(self, percent: int) -> None:
        self._percent = percent
        self.sentence.set_font_size(max(MIN_SENTENCE_PT, round(SENTENCE_PT * percent / 100)))
        self._set_html(self._html)

    def set_show_ruby(self, enabled: bool) -> None:
        self.sentence.set_show_ruby(enabled)

    def _set_html(self, html: str) -> None:
        self._html = html
        self.view.setVisible(bool(html))
        self.view.setHtml(scaled_html(html, self._percent))
