"""What hover mode has read from the game, oldest first: go back to a line you missed."""

from __future__ import annotations

from difflib import SequenceMatcher

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QListWidget, QListWidgetItem

from . import theme

MIN_CHARS = 4  # shorter bits are buttons and labels
LOG_LIMIT = 300
RECENT = 8  # a text this close to the end is not added again
SAME_TEXT_RATIO = 0.9  # OCR reads the same line slightly differently from one scan to the next
JITTER_CHARS = 2
FUZZY_MIN_CHARS = 20  # in a short line one different character can be another line
EMPTY = "The text of the game appears here as it is read"


def replaces(old: str, new: str) -> bool:
    """``new`` took the place of ``old`` on screen: is it the same text, typed further or read again?"""
    if len(new) < len(old) - JITTER_CHARS:
        return False  # a shorter line is another line: keep both
    if new.startswith(old):
        return True
    return len(old) >= FUZZY_MIN_CHARS and SequenceMatcher(None, old, new[: len(old)], autojunk=False).ratio() >= SAME_TEXT_RATIO


class TextLog(QListWidget):
    chosen = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.itemClicked.connect(self._on_clicked)
        self._on_screen: tuple[str, ...] = ()
        self._following = True  # False while an earlier text is being read: new ones must not take it away

    def texts(self) -> list[str]:
        return [self.item(i).text() for i in range(self.count())]

    def new_session(self) -> None:
        self._on_screen = ()
        self._following = True

    def add_scene(self, texts: tuple[str, ...]) -> str | None:
        """Add what is new on screen. Returns the main new text, or None if nothing should be shown."""
        before, self._on_screen = self._on_screen, texts
        fresh = []
        for text in texts:
            if len(text) < MIN_CHARS or text in before:
                continue
            if self._find(text) is not None:
                continue
            # Only a text that just left the screen can be an earlier state of this one.
            row = next((r for t in before if t not in texts and replaces(t, text) and (r := self._find(t)) is not None), None)
            if row is None:
                self.addItem(QListWidgetItem(text))
            else:
                self.item(row).setText(text)
            fresh.append(text)
        while self.count() > LOG_LIMIT:
            self.takeItem(0)
        if not fresh or not self._following:
            return None
        main = max(fresh, key=len)  # the dialogue, not a logo or a button next to it
        self.show_current(main)
        return main

    def show_current(self, text: str) -> None:
        self._following = True
        row = self._find(text)
        if row is not None:
            self.setCurrentRow(row)
            self.scrollToItem(self.item(row))

    def _find(self, text: str) -> int | None:
        rows = range(self.count() - 1, max(-1, self.count() - 1 - RECENT), -1)
        return next((row for row in rows if self.item(row).text() == text), None)

    def _on_clicked(self, item: QListWidgetItem) -> None:
        self._following = item.text() in self._on_screen or self.row(item) == self.count() - 1
        self.chosen.emit(item.text())

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self.count():
            painter = QPainter(self.viewport())
            painter.setPen(QColor(theme.PAPER_DIM))
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, EMPTY)
