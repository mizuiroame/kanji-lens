"""The cards of the game panel on disk, so the lines of the last session are still there (user.sqlite).

Each change is written as it happens; the deck in memory (game_cards.CardDeck) stays the one that is shown."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from .game_cards import IMAGES_KEPT, MAX_CARDS, CardDeck, LineCard

RESTORED = 40  # the newest cards shown again when the panel opens: enough to go on, quick to draw

_SCHEMA = """
CREATE TABLE IF NOT EXISTS panel_cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    picture BLOB,
    manual INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL
);
"""


class CardStore:
    def __init__(self, path: Path | str) -> None:
        self._conn = sqlite3.connect(str(path))
        self._conn.execute("PRAGMA journal_mode=WAL")  # a card a line: quick writes, the UI doesn't wait
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        self._conn.close()

    def deck(self) -> CardDeck:
        """The newest cards, the oldest first; only the newest keep their picture, as in a session."""
        rows = self._conn.execute(
            "SELECT id, text, picture, manual FROM panel_cards ORDER BY id DESC LIMIT ?", (RESTORED,)).fetchall()
        rows.reverse()
        old = len(rows) - IMAGES_KEPT
        cards = tuple(LineCard(card_id, text, picture if i >= old else None, bool(manual))
                      for i, (card_id, text, picture, manual) in enumerate(rows))
        return CardDeck(cards, self._last_id() + 1)

    def _last_id(self) -> int:
        """Also of cards removed since: an id is never given twice."""
        row = self._conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'panel_cards'").fetchone()
        return row[0] if row else 0

    def add(self, card: LineCard) -> None:
        with self._conn:
            self._conn.execute("INSERT OR REPLACE INTO panel_cards (id, text, picture, manual, created) VALUES (?, ?, ?, ?, ?)",
                               (card.id, card.text, card.picture, int(card.manual), time.time()))
            self._conn.execute("DELETE FROM panel_cards WHERE id NOT IN "
                               "(SELECT id FROM panel_cards ORDER BY id DESC LIMIT ?)", (MAX_CARDS,))
            self._conn.execute("UPDATE panel_cards SET picture = NULL WHERE picture IS NOT NULL AND id NOT IN "
                               "(SELECT id FROM panel_cards ORDER BY id DESC LIMIT ?)", (IMAGES_KEPT,))

    def replace_text(self, card_id: int, text: str) -> None:
        with self._conn:
            self._conn.execute("UPDATE panel_cards SET text = ? WHERE id = ?", (text, card_id))

    def remove(self, card_id: int) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM panel_cards WHERE id = ?", (card_id,))

    def clear(self) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM panel_cards")

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM panel_cards").fetchone()[0]

    def pictures(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM panel_cards WHERE picture IS NOT NULL").fetchone()[0]
