"""Records for Progress what is read in the game and which words are looked up (hover, the panel, the Word tab).

A line counts once it has stayed as it is a moment (text typed letter by letter is one line, not one a
letter; labels and buttons are no lines). A word under the mouse counts only once the hover card has stayed
on it a moment: passing over words on the way to another is no look-up.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from typing import TYPE_CHECKING, TypeVar

from PySide6.QtCore import QObject, QTimer, Signal

from ..annotate import AnnotatedWord
from ..game_cards import word_context
from ..scene.feed import TextFeed
from ..text.chars import is_japanese

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)
T = TypeVar("T")

DWELL_MS = 700  # a hover card read for this long is a look-up
STABLE_MS = 1500  # a line that stays as it is this long has been typed out


def counts(aw: AnnotatedWord) -> bool:
    """A word that says something: not a particle, an ending, a name or punctuation."""
    word = aw.word
    return word.is_content and not word.head.name_kind and is_japanese(word.lemma)


class ProgressRecorder(QObject):
    changed = Signal()
    lineRead = Signal(str)  # a line of the game once typed out, each time it shows (for the websocket)

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        self._feed = TextFeed()
        self._lines: dict[str, None] = {}  # read, not counted yet (ordered)
        self._stable = QTimer(self, singleShot=True, interval=STABLE_MS, timeout=self.flush)
        self._pending: tuple[str, str, int] | None = None
        self._dwell = QTimer(self, singleShot=True, interval=DWELL_MS, timeout=self._dwelt)
        window.hover.textRead.connect(self.read)
        window.hover.stateChanged.connect(self._on_hover)
        window.hover.wordShown.connect(self._on_hovered)
        window.panel.wordLookedUp.connect(self.looked_up)

    # --- lines ---------------------------------------------------------------------------------------
    def read(self, texts: tuple[str, ...]) -> None:
        changes = self._feed.add(texts).changes
        for change in changes:
            if change.old is not None:
                self._lines.pop(change.old, None)  # typed further: the longer text is the line
            self._lines[change.new] = None
        if changes:
            self._stable.start()

    def flush(self) -> None:
        """Count the lines read since the last time."""
        self._stable.stop()
        lines, self._lines = list(self._lines), {}
        if not lines:
            return
        ctx = self.window.ctx
        learned = ctx.study.learned_lemmas()
        for text in lines:
            words = [aw for aw in ctx.reader.annotate(text) if counts(aw)]
            if words:
                self.lineRead.emit(text)
                understood = sum(aw.known or aw.word.lemma in learned for aw in words)
                self._keep(ctx.progress.read, text, len(words), understood)
        self.changed.emit()

    def _on_hover(self, active: bool) -> None:
        if not active:
            self.flush()
            self._dwell.stop()
            self._pending = None  # the card is gone with hover
            self._feed.new_session()

    # --- look-ups ------------------------------------------------------------------------------------
    def _on_hovered(self, text: str, index: int, _start: int) -> None:
        analysis = self.window.ctx.reader.analyze(text)
        if not 0 <= index < len(analysis.words) or not counts(analysis.words[index]):
            self._pending = None
            return
        sentence, start = word_context(analysis, index)
        self._pending = (analysis.words[index].word.lemma, sentence, start)
        self._dwell.start()

    def _dwelt(self) -> None:
        if self.window.hover.showing_word:
            self.commit()
        else:
            self._pending = None  # the mouse left before it was read

    def commit(self) -> None:
        """The word under the mouse has been looked at long enough."""
        self._dwell.stop()
        pending, self._pending = self._pending, None
        if pending is not None:
            self.looked_up(*pending)

    def looked_up(self, lemma: str, sentence: str = "", start: int = 0) -> None:
        if self._keep(self.window.ctx.progress.looked_up, lemma, sentence, start):
            self.changed.emit()

    def _keep(self, write: Callable[..., T], *args) -> T | None:
        try:
            return write(*args)
        except sqlite3.Error as error:  # Progress is a nicety: reading the game goes on without it
            log.warning("progress not kept: %s", error)
            return None
