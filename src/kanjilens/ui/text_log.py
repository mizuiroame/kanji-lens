"""What hover mode has read from the game, oldest first: go back to a line you missed."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QListWidget, QListWidgetItem

from ..scene.feed import LOG_LIMIT, RECENT, TextFeed
from . import theme

EMPTY = "The text of the game appears here as it is read"
__all__ = ["LOG_LIMIT", "TextLog"]


class TextLog(QListWidget):
    chosen = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.itemClicked.connect(self._on_clicked)
        self._feed = TextFeed()
        self._following = True  # False while an earlier text is being read: new ones must not take it away

    def texts(self) -> list[str]:
        return [self.item(i).text() for i in range(self.count())]

    def new_session(self) -> None:
        self._feed.new_session()
        self._following = True

    def add_scene(self, texts: tuple[str, ...]) -> str | None:
        """Add what is new on screen. Returns the main new text, or None if nothing should be shown."""
        result = self._feed.add(texts)
        for change in result.changes:
            row = None if change.old is None else self._find(change.old)
            if row is None:
                self.addItem(QListWidgetItem(change.new))
            else:
                self.item(row).setText(change.new)
        while self.count() > LOG_LIMIT:
            self.takeItem(0)
        if result.main is None or not self._following:
            return None
        self.show_current(result.main)
        return result.main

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
        self._following = item.text() in self._feed.on_screen or self.row(item) == self.count() - 1
        self.chosen.emit(item.text())

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self.count():
            painter = QPainter(self.viewport())
            painter.setPen(QColor(theme.PAPER_DIM))
            painter.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, EMPTY)
