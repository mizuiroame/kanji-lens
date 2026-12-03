"""Translations of sentences, computed in the background and kept: shared by the hover card, the reader and Study.

With a TranslationStore they are also kept between sessions: a sentence translated yesterday by the same
translator, from the same text, is shown at once."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Protocol

from PySide6.QtCore import QObject, QTimer, Signal

from .. import translate
from ..scene.layout import sentences
from ..translation_store import TranslationStore

log = logging.getLogger(__name__)

TRANSLATION_CACHE = 2000  # more than the sentences of any text pasted in the reader
NO_TRANSLATION = "(no translation)"
TRANSLATING = "translating…"
TRANSLATION_NOT_INSTALLED = "Offline translation not installed — run: kanjilens setup --translation"
TRANSLATION_FAILED = "(translation failed — hover again to retry)"
MISSING_HINTS = ("not installed", "model missing")


class Runner(Protocol):
    def run(self, fn: Callable[[], Any], on_done: Callable[[Any], None], on_error: Callable[[str], None]) -> None: ...


class TranslationService(QObject):
    translated = Signal(str, str)  # sentence, translation ("" when there is none)
    failed = Signal(str, str)  # sentence, what to show instead

    def __init__(self, background: Callable[[], Runner], spell_out: Callable[[str], str],
                 parent: QObject | None = None, store: TranslationStore | None = None) -> None:
        """``background()`` gives where to run the work; ``spell_out`` the sentence with the names as they are
        read (for CAT-Translate); ``store`` keeps them between sessions."""
        super().__init__(parent)
        self._background = background
        self._spell_out = spell_out
        self._store = store
        self._done: dict[str, str] = {}
        self._not_kept: set[str] = set()  # looked for on disk already, not there
        self._spelled: tuple[str, str] | None = None  # (sentence, its names spelled out): made once for both uses
        self._pending: set[str] = set()
        self._missing = False  # no translator installed: stop asking
        self._generation = 0  # changes when another translator is installed or a name is marked
        self.current = ""  # the sentence being looked at: asked again if its answer comes from an old translator

    def _from_disk(self, sentence: str) -> bool:
        """Brings a translation kept from an earlier session into memory; True if there was one."""
        if self._store is None or sentence in self._done or sentence in self._not_kept:
            return sentence in self._done
        key = translate.engine_for(sentence, lambda: self._spelled_out(sentence))
        kept = self._store.get(*key) if key is not None else None
        if kept is None:
            if len(self._not_kept) >= TRANSLATION_CACHE:
                self._not_kept.clear()
            self._not_kept.add(sentence)
            return False
        self._keep_in_memory(sentence, kept)
        return True

    def _spelled_out(self, sentence: str) -> str:
        if self._spelled is None or self._spelled[0] != sentence:
            self._spelled = sentence, self._spell_out(sentence)
        return self._spelled[1]

    def _keep_in_memory(self, sentence: str, text: str) -> None:
        self._done[sentence] = text
        if len(self._done) > TRANSLATION_CACHE:
            self._done.pop(next(iter(self._done)))

    def text(self, sentence: str) -> str:
        """The translation, or what to show while it is computed (which is asked for)."""
        if self._from_disk(sentence):
            return self._done[sentence]
        if self._missing:
            return TRANSLATION_NOT_INSTALLED
        self.request(sentence)
        return TRANSLATING

    def translation(self, sentence: str) -> str:
        """What is already known of it; empty if nothing."""
        self._from_disk(sentence)
        text = self._done.get(sentence, "")
        return "" if text == NO_TRANSLATION else text

    def state(self, sentence: str) -> tuple[str | None, str]:
        """(translation, or None if there is none yet; what to say meanwhile)."""
        if self._from_disk(sentence):
            return self._done[sentence], ""
        if sentence in self._pending:
            return None, TRANSLATING
        return None, TRANSLATION_NOT_INSTALLED if self._missing else ""

    def forget(self) -> None:
        """There is a new translator, or names changed: what was translated is outdated."""
        self._generation += 1
        self._done.clear()
        self._not_kept.clear()  # another translator, or other names: other keys
        self._spelled = None
        self._pending.clear()
        self._missing = False

    def request(self, sentence: str) -> None:
        """Compute it in the background, unless that is done, under way or impossible."""
        if self._missing or sentence in self._done or sentence in self._pending:
            return
        if self._from_disk(sentence):  # those waiting for it hear it as from a translation, a moment later
            QTimer.singleShot(0, self, lambda: self._announce_kept(sentence))
            return
        self._pending.add(sentence)
        generation = self._generation
        spelled_out = self._spelled_out(sentence)
        self._background().run(
            lambda: translate.translate_with_engine(sentence, spelled_out),
            lambda text: self._on_done(sentence, text, generation),
            lambda message: self._on_error(sentence, message, generation),
        )

    def _is_outdated(self, sentence: str, generation: int) -> bool:
        if generation == self._generation:
            return False
        if self.current == sentence:
            self.request(sentence)
        return True

    def _announce_kept(self, sentence: str) -> None:
        if sentence in self._done:  # not forgotten meanwhile
            self.translated.emit(sentence, self.translation(sentence))

    def _on_done(self, sentence: str, made: translate.Translated, generation: int) -> None:
        if self._is_outdated(sentence, generation):
            return
        self._pending.discard(sentence)
        self._keep_in_memory(sentence, made.text or NO_TRANSLATION)
        self._not_kept.discard(sentence)  # on disk now: found there once it leaves memory
        if self._store is not None:
            self._store.put(made.engine, made.source, made.text)
        self.translated.emit(sentence, made.text)

    def _on_error(self, sentence: str, message: str, generation: int) -> None:
        if self._is_outdated(sentence, generation):
            return
        self._pending.discard(sentence)
        log.info("translation failed: %s", message)
        if any(hint in message for hint in MISSING_HINTS):
            self._missing = True  # permanent
            text = TRANSLATION_NOT_INSTALLED
        else:
            text = TRANSLATION_FAILED  # transient: not kept
        self.failed.emit(sentence, text)


def text_translation(service: TranslationService, text: str) -> tuple[str | None, str]:
    """A text of several sentences: (its translation once every sentence has one; what to say meanwhile)."""
    states = [service.state(s) for s in sentences(text)]
    parts = [translation for translation, _ in states]
    if parts and all(part is not None for part in parts):
        return " ".join(parts), ""
    notes = [note for _, note in states]
    return None, TRANSLATING if TRANSLATING in notes else next((n for n in notes if n), "")
