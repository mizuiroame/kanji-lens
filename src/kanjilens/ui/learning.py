"""The one place where known words, Study and names change, whatever view asks: the views follow the signals."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from typing import Protocol

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QWidget

from ..known import KnownStore
from ..names import NameStore
from ..study import Context, StudyStore
from .name_dialog import NameDialog

log = logging.getLogger(__name__)

STATUS_MS = 3000
NAME_STATUS_MS = 4000


class Translations(Protocol):
    def request(self, sentence: str) -> None: ...
    def forget(self) -> None: ...


class LearningActions(QObject):
    knownChanged = Signal()  # known words or kanji (Study may have changed too)
    studyChanged = Signal()  # only Study
    namesChanged = Signal()  # the texts must be read again, and translated again
    wordAdded = Signal(str)  # a word new to Study (for Anki)

    def __init__(self, known: KnownStore, study: StudyStore, names: NameStore, translations: Translations,
                 status: Callable[..., None], parent: QObject | None = None) -> None:
        """``status(message, timeout_ms)`` tells the user what happened."""
        super().__init__(parent)
        self.known, self.study, self.names = known, study, names
        self.translations = translations
        self._status = status
        self.voice_for: Callable[[str], bytes | None] = lambda sentence: None  # the game's voice saying it

    # --- study -----------------------------------------------------------------
    def start_studying(self, lemma: str, context: Context) -> bool:
        """Add a word to Study (False if it already was). A word to learn is not a known word."""
        was_known = self.known.is_word_known(lemma)
        if context.audio is None and context.sentence and not self.study.is_marked(lemma):
            context = replace(context, audio=self.voice_for(context.sentence))
        added = self.study.add(lemma, context, was_known=was_known)
        if context.translation:
            self.study.fill_translation(context.sentence, context.translation)
        elif context.sentence:
            self.translations.request(context.sentence)  # it is added when it comes, see on_translated
        self._status(f"{lemma}: {'added to Study' if added else 'already in Study'}", STATUS_MS)
        if was_known:
            self.known.remove_word(lemma)
            self.knownChanged.emit()
        else:
            self.studyChanged.emit()
        if added:
            self.wordAdded.emit(lemma)
        return added

    def stop_studying(self, lemma: str) -> None:
        if self.study.remove(lemma):
            self.know_word(lemma)  # as it was before it was marked
        else:
            self.studyChanged.emit()

    def on_translated(self, sentence: str, translation: str) -> None:
        if self.study.fill_translation(sentence, translation):
            self.studyChanged.emit()

    # --- known words -------------------------------------------------------------
    def know_word(self, lemma: str) -> None:
        self.known.add_word(lemma)
        self.knownChanged.emit()

    def toggle_word(self, lemma: str) -> bool:
        """Known <-> not known; True if it is known now."""
        now_known = not self.known.is_word_known(lemma)
        if now_known:
            self.known.add_word(lemma)
        else:
            self.known.remove_word(lemma)
        self._status(f"{lemma}: {'marked known' if now_known else 'furigana on'}", STATUS_MS)
        self.knownChanged.emit()
        return now_known

    def toggle_kanji(self, kanji: str) -> None:
        if self.known.is_kanji_known(kanji):
            self.known.remove_kanji(kanji)
        else:
            self.known.add_kanji(kanji)
        self.knownChanged.emit()

    # --- names -------------------------------------------------------------------
    def ask_name(self, text: str, candidates, parent: QWidget | None) -> None:
        """The user says that a word of ``text`` is a name, and how it is read."""
        dialog = NameDialog(text, candidates, parent)
        if dialog.exec() == NameDialog.DialogCode.Accepted:
            self.mark_name(dialog.name, dialog.reading)

    def mark_name(self, name: str, reading: str) -> None:
        self._change_names(lambda: self.names.add(name, reading), f"{name}: a name, read {reading}")

    def forget_name(self, name: str) -> None:
        self._change_names(lambda: self.names.remove(name), f"{name}: not marked as a name")

    def _change_names(self, change: Callable[[], None], message: str) -> None:
        try:
            change()
        except (sqlite3.Error, ValueError) as exc:
            log.warning("names not changed: %s", exc)
            self._status(f"Could not save the name: {exc}")
            return
        self.translations.forget()  # they were made with the names as they were
        self.namesChanged.emit()
        self._status(message, NAME_STATUS_MS)
