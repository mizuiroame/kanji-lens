"""Translations of sentences, computed in the background and kept: shared by the hover card, the reader and Study."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Protocol

from PySide6.QtCore import QObject, Signal

from .. import translate
from ..scene.layout import sentences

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
                 parent: QObject | None = None) -> None:
        """``background()`` gives where to run the work; ``spell_out`` the sentence with the names as they are
        read (for CAT-Translate)."""
        super().__init__(parent)
        self._background = background
        self._spell_out = spell_out
        self._done: dict[str, str] = {}
        self._pending: set[str] = set()
        self._missing = False  # no translator installed: stop asking
        self._generation = 0  # changes when another translator is installed or a name is marked
        self.current = ""  # the sentence being looked at: asked again if its answer comes from an old translator

    def text(self, sentence: str) -> str:
        """The translation, or what to show while it is computed (which is asked for)."""
        if sentence in self._done:
            return self._done[sentence]
        if self._missing:
            return TRANSLATION_NOT_INSTALLED
        self.request(sentence)
        return TRANSLATING

    def translation(self, sentence: str) -> str:
        """What is already known of it; empty if nothing."""
        text = self._done.get(sentence, "")
        return "" if text == NO_TRANSLATION else text

    def state(self, sentence: str) -> tuple[str | None, str]:
        """(translation, or None if there is none yet; what to say meanwhile)."""
        if sentence in self._done:
            return self._done[sentence], ""
        if sentence in self._pending:
            return None, TRANSLATING
        return None, TRANSLATION_NOT_INSTALLED if self._missing else ""

    def forget(self) -> None:
        """There is a new translator, or names changed: what was translated is outdated."""
        self._generation += 1
        self._done.clear()
        self._pending.clear()
        self._missing = False

    def request(self, sentence: str) -> None:
        """Compute it in the background, unless that is done, under way or impossible."""
        if self._missing or sentence in self._done or sentence in self._pending:
            return
        self._pending.add(sentence)
        generation = self._generation
        spelled_out = self._spell_out(sentence)
        self._background().run(
            lambda: translate.translate(sentence, spelled_out),
            lambda text: self._on_done(sentence, text, generation),
            lambda message: self._on_error(sentence, message, generation),
        )

    def _is_outdated(self, sentence: str, generation: int) -> bool:
        if generation == self._generation:
            return False
        if self.current == sentence:
            self.request(sentence)
        return True

    def _on_done(self, sentence: str, text: str, generation: int) -> None:
        if self._is_outdated(sentence, generation):
            return
        self._pending.discard(sentence)
        self._done[sentence] = text or NO_TRANSLATION
        if len(self._done) > TRANSLATION_CACHE:
            self._done.pop(next(iter(self._done)))
        self.translated.emit(sentence, text)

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
