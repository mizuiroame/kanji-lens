"""What is new on the game's screen, scan after scan: new texts, texts still being typed, texts seen a moment ago."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

MIN_CHARS = 4  # shorter bits are buttons and labels
LOG_LIMIT = 300
RECENT = 8  # a text this close to the end is not added again
SAME_TEXT_RATIO = 0.9  # OCR reads the same line slightly differently from one scan to the next
JITTER_CHARS = 2
FUZZY_MIN_CHARS = 20  # in a short line one different character can be another line


def replaces(old: str, new: str) -> bool:
    """``new`` took the place of ``old`` on screen: is it the same text, typed further or read again?"""
    if len(new) < len(old) - JITTER_CHARS:
        return False  # a shorter line is another line: keep both
    if new.startswith(old):
        return True
    return len(old) >= FUZZY_MIN_CHARS and SequenceMatcher(None, old, new[: len(old)], autojunk=False).ratio() >= SAME_TEXT_RATIO


@dataclass(frozen=True)
class Change:
    old: str | None  # the entry it takes the place of; None = a new entry
    new: str


@dataclass(frozen=True)
class FeedResult:
    changes: tuple[Change, ...] = ()

    @property
    def main(self) -> str | None:
        """The dialogue, not a logo or a button next to it."""
        return max((c.new for c in self.changes), key=len, default=None)


class TextFeed:
    def __init__(self) -> None:
        self._entries: tuple[str, ...] = ()
        self._on_screen: tuple[str, ...] = ()

    @property
    def entries(self) -> tuple[str, ...]:
        """Every text read, oldest first."""
        return self._entries

    @property
    def on_screen(self) -> tuple[str, ...]:
        return self._on_screen

    def new_session(self) -> None:
        """Another game, or hover started again: what was on screen says nothing about what comes."""
        self._on_screen = ()

    def add(self, texts: tuple[str, ...]) -> FeedResult:
        before, self._on_screen = self._on_screen, texts
        changes = []
        for text in texts:
            if len(text) < MIN_CHARS or text in before or self._recent(text) is not None:
                continue
            # Only a text that just left the screen can be an earlier state of this one.
            old = next((t for t in before if t not in texts and replaces(t, text) and self._recent(t) is not None), None)
            changes.append(Change(old, text))
            self._entries = self._with(old, text)
        return FeedResult(tuple(changes))

    def _recent(self, text: str) -> int | None:
        """Where it is among the last entries."""
        rows = range(len(self._entries) - 1, max(-1, len(self._entries) - 1 - RECENT), -1)
        return next((row for row in rows if self._entries[row] == text), None)

    def _with(self, old: str | None, new: str) -> tuple[str, ...]:
        if old is None:
            return (self._entries + (new,))[-LOG_LIMIT:]
        row = self._recent(old)
        return self._entries[:row] + (new,) + self._entries[row + 1:]
