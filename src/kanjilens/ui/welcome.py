"""The first-start tour: what Hover and the game panel do, and the hotkeys, in a few pages."""

from __future__ import annotations

from typing import NamedTuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ..config import Settings
from .game_panel import hotkey_text

TITLE = "Welcome to KanjiLens"
MIN_WIDTH_PX = 520
MIN_HEIGHT_PX = 300


class Page(NamedTuple):
    title: str
    body: str  # plain text; blank lines separate paragraphs


def _key(combo: str) -> str:
    return hotkey_text(combo) if combo else "(no hotkey)"


def tour_pages(s: Settings) -> tuple[Page, ...]:
    return (
        Page("Read Japanese in your games",
             "KanjiLens reads the text on the screen and tells you what each word means, how it is read, "
             "and how the sentence is built. Everything runs on this computer: no account, no Internet once it "
             "is installed.\n\nThe next pages show the three things you will use most."),
        Page("Hover: point at a word",
             f"Press Hover ({_key(s.hover_hotkey)} from anywhere) and pick the game's window. Then point at any "
             "Japanese word: a card shows its reading, meaning and JLPT level.\n\n"
             f"While the card is up:\n  {_key(s.known_hotkey)}  you know the word (press again to undo)\n"
             f"  {_key(s.unknown_hotkey)}  you don't know it yet\n"
             f"  {_key(s.study_hotkey)}  add it to Study, with its sentence and a picture"),
        Page("The game panel: line by line",
             "Game panel opens a column beside the game. Each new line of the game becomes a card with furigana, "
             "a translation and short grammar notes.\n\n"
             f"{_key(s.translate_hotkey)} translates what is on the screen now. Turn off \"Follow the game\" "
             "to get cards only when you ask for them."),
        Page("Study what you met",
             "The words you add come back in the Study tab, on the day you are about to forget them, with the "
             "sentence where you found them.\n\n"
             "Settings changes the hotkeys, how many new words a day and how the panel sits beside the game. "
             "This tour is always under Help.\n\nOnce a day KanjiLens asks GitHub whether there is a new version; "
             "that can be turned off in Settings too."),
    )


class WelcomeDialog(QDialog):
    def __init__(self, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setMinimumSize(MIN_WIDTH_PX, MIN_HEIGHT_PX)
        self._pages = tour_pages(settings)
        self.page = 0
        self.heading = QLabel()
        self.heading.setObjectName("heading")
        self.body = QLabel(wordWrap=True, alignment=Qt.AlignmentFlag.AlignTop)
        self.body.setTextFormat(Qt.TextFormat.PlainText)
        self.counter = QLabel()
        self.counter.setObjectName("caption")
        self.back = QPushButton("Back", clicked=lambda: self._go(-1))
        self.next = QPushButton(clicked=lambda: self._go(+1))
        self.next.setDefault(True)
        skip = QPushButton("Close", clicked=self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(self.counter)
        buttons.addStretch(1)
        for button in (skip, self.back, self.next):
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.heading)
        layout.addWidget(self.body, 1)
        layout.addLayout(buttons)
        self._show()

    def _go(self, step: int) -> None:
        if step > 0 and self.page == len(self._pages) - 1:
            self.accept()
            return
        self.page = max(0, min(len(self._pages) - 1, self.page + step))
        self._show()

    def _show(self) -> None:
        page = self._pages[self.page]
        self.heading.setText(page.title)
        self.body.setText(page.body)
        self.counter.setText(f"{self.page + 1} of {len(self._pages)}")
        self.back.setEnabled(self.page > 0)
        self.next.setText("Start" if self.page == len(self._pages) - 1 else "Next")
