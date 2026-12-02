"""The words of Study to Anki: all of them on request (AnkiConnect or a deck file), and each new one as it is
added while Anki is open. The notes are made here, on the UI thread; Anki is spoken to in the background."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog

from .. import anki
from ..annotate import word_at, word_spans
from ..study import StudyCard
from ..text.chars import to_hiragana

if TYPE_CHECKING:
    from ..reader import Word
    from .main_window import MainWindow

log = logging.getLogger(__name__)

WAIT_FOR_TRANSLATION_S = 20  # a new word waits this long for its sentence's translation, then goes without
CHECK_MS = 1000
STATUS_MS = 8000
GLOSSES_PER_SENSE = 2
NOTES_PER_TICK = 8  # notes made between two paints of the window: hundreds of words never freeze it
NOT_OPEN = "Anki isn't open with AnkiConnect — open Anki, or use Anki → Save as Anki deck (.apkg)"
DECK_FILE = "KanjiLens.apkg"


class AnkiExport(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        self.connect = anki.AnkiConnect()
        self._waiting: dict[str, float] = {}  # new words, and when they were added
        self._bare: set[str] = set()  # sent without the translation of their sentence: sent again with it
        self._busy = False
        self._said_closed = False  # once a session is enough, for the words sent on their own
        self._timer = QTimer(self, interval=CHECK_MS, timeout=self.send_waiting)
        window.learning.wordAdded.connect(self._on_added)
        window.learning.studyChanged.connect(self._on_study_changed)

    def attach(self, study_panel) -> None:
        study_panel.ankiSendRequested.connect(self.send_all)
        study_panel.ankiSaveRequested.connect(self.save_deck)
        study_panel.ankiHelpRequested.connect(lambda: QDesktopServices.openUrl(QUrl(anki.ANKICONNECT_ADDON)))

    # --- notes -------------------------------------------------------------------------------------
    def note(self, lemma: str) -> anki.AnkiNote | None:
        store = self.window.ctx.study
        card = store.card(lemma)
        if card is None:
            return None
        word, span = self._word(card)
        reading, meanings = self._meaning(word)
        return anki.make_note(lemma, reading, meanings, card.sentence, span, card.translation, store.image(lemma),
                              store.audio(lemma))

    def _word(self, card: StudyCard) -> tuple[Word | None, tuple[int, int]]:
        """The word as it is in its sentence, or (without a sentence) as it is looked up."""
        reader = self.window.ctx.reader
        if card.sentence:
            analysis = reader.analyze(card.sentence)
            words = list(analysis.words)
            spans = word_spans(analysis.text, words)
            index = word_at(spans, card.start)
            if index is not None and words[index].word.lemma == card.lemma:
                return words[index].word, spans[index]
        words = [aw.word for aw in reader.analyze(card.lemma).words]
        return next((w for w in words if w.lemma == card.lemma), words[0] if words else None), (0, 0)

    def _meaning(self, word: Word | None) -> tuple[str, list[str]]:
        if word is None:
            return "", []
        detail = self.window.ctx.reader.detail(word)
        if not detail.entries:
            return to_hiragana(word.lemma_reading or ""), []
        entry = detail.entries[0]
        reading = entry.readings[0] if entry.readings else to_hiragana(word.lemma_reading or "")
        return reading, [", ".join(sense.glosses[:GLOSSES_PER_SENSE]) for sense in entry.senses[:anki.MEANINGS]]

    def _notes(self, lemmas: list[str], then) -> None:
        """Make the notes a few at a time, the window painted in between; then ``then(notes)``."""
        todo, notes = list(lemmas), []

        def some() -> None:
            for lemma in todo[:NOTES_PER_TICK]:
                note = self.note(lemma)
                if note is not None:
                    notes.append(note)
            del todo[:NOTES_PER_TICK]
            if todo:
                QTimer.singleShot(0, self, some)
            else:
                then(notes)

        some()

    # --- all the words -------------------------------------------------------------------------------
    def send_all(self) -> None:
        if self._busy:
            self.window.status("Anki: still sending the last words…", STATUS_MS)
            return
        lemmas = self.window.ctx.study.lemmas()
        if not lemmas:
            self.window.status("Study has no words yet", STATUS_MS)
            return
        self._busy = True
        self.window.status(f"Preparing {len(lemmas)} words for Anki…")
        self._notes(lemmas, lambda notes: self._run(notes, self._on_sent))

    def _run(self, notes: list[anki.AnkiNote], done) -> None:
        self._busy = True
        self.window.status(f"Sending {len(notes)} words to Anki…")
        self.window.background.run(lambda: self._send(notes), done, self._on_error)

    def _send(self, notes: list[anki.AnkiNote]) -> tuple[int, int] | None:
        """(added, already there); None when Anki isn't open."""
        if not self.connect.available():
            return None
        added = sum(self.connect.add(note) for note in notes)
        return added, len(notes) - added

    def _on_sent(self, result: tuple[int, int] | None) -> None:
        self._busy = False
        if result is None:
            self.window.status(NOT_OPEN, STATUS_MS)
            return
        added, there = result
        self.window.status(f"Anki: {added} added, {there} already there (deck {anki.DECK_NAME})", STATUS_MS)

    def _on_error(self, message: str) -> None:
        self._busy = False
        log.warning("Anki: %s", message)
        self.window.status(f"Anki: {message}", STATUS_MS)

    def save_deck(self) -> None:
        lemmas = self.window.ctx.study.lemmas()
        if not lemmas:
            self.window.status("Study has no words yet", STATUS_MS)
            return
        desktop = Path.home() / "Desktop"
        start = str((desktop if desktop.is_dir() else Path.home()) / DECK_FILE)
        path, _ = QFileDialog.getSaveFileName(self.window, "Save an Anki deck", start, "Anki deck (*.apkg)")
        if path:
            self.window.status(f"Preparing {len(lemmas)} words for Anki…")
            self._notes(lemmas, lambda notes: self._write(notes, path))

    def _write(self, notes: list[anki.AnkiNote], path: str) -> None:
        name = Path(path).name
        self.window.background.run(
            lambda: anki.write_apkg(notes, path),
            lambda count: self.window.status(f"{count} words saved in {name} — open it with Anki (File → Import)",
                                             STATUS_MS),
            lambda message: self.window.status(f"Could not save {name}: {message}", STATUS_MS),
        )

    # --- each new word ---------------------------------------------------------------------------------
    def _on_added(self, lemma: str) -> None:
        if not self.window.ctx.settings.anki_auto_send:
            return
        self._waiting[lemma] = time.monotonic()
        if not self._timer.isActive():
            self._timer.start()

    def _on_study_changed(self) -> None:
        """A translation came: the words sent without it go again, to be brought up to date."""
        store = self.window.ctx.study
        for lemma in [lemma for lemma in self._bare if (card := store.card(lemma)) is None or card.translation]:
            self._bare.discard(lemma)
            if store.card(lemma) is not None and self.window.ctx.settings.anki_auto_send:
                self._waiting[lemma] = 0.0
        if self._waiting and not self._timer.isActive():
            self._timer.start()

    def send_waiting(self) -> None:
        """The new words whose translation came, or that waited long enough."""
        if not self.window.ctx.settings.anki_auto_send:  # turned off meanwhile
            self._waiting.clear()
            self._bare.clear()
            self._timer.stop()
            return
        if self._busy or not self._waiting:
            return
        store, now = self.window.ctx.study, time.monotonic()
        ready = []
        for lemma, since in list(self._waiting.items()):
            card = store.card(lemma)
            if card is None or card.translation or not card.sentence or now - since >= WAIT_FOR_TRANSLATION_S:
                del self._waiting[lemma]
                if card is not None:
                    ready.append(lemma)
        if not self._waiting:
            self._timer.stop()
        if not ready:
            return
        self._busy = True
        self._notes(ready, self._send_alone)

    def _send_alone(self, notes: list[anki.AnkiNote]) -> None:
        if not notes:
            self._busy = False
            return
        bare = {note.lemma for note in notes if not dict(zip(anki.FIELDS, note.fields))["Translation"]}
        self._run(notes, lambda result: self._on_sent_alone(result, bare))

    def _on_sent_alone(self, result: tuple[int, int] | None, bare: set[str] = frozenset()) -> None:
        self._busy = False
        if result is not None and bare:
            self._bare |= bare
            self._on_study_changed()  # the translation may have come while they were being sent
        if result is None:
            if not self._said_closed:
                self._said_closed = True
                self.window.status("Anki isn't open: new words stay in Study (Anki → Send all words later)",
                                   STATUS_MS)
            return
        if result[0]:
            self.window.status(f"Sent to Anki ({anki.DECK_NAME})", STATUS_MS)
