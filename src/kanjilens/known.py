"""Persistent store of words and kanji the user already knows (SQLite)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterable

from .text.chars import is_kanji

_SCHEMA = """
CREATE TABLE IF NOT EXISTS known_words (
    lemma TEXT PRIMARY KEY,
    added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS known_kanji (
    kanji TEXT PRIMARY KEY,
    added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class KnownStore:
    """Words are keyed by dictionary form (lemma) so every conjugation counts."""

    def __init__(self, path: Path | str) -> None:
        self._conn = sqlite3.connect(str(path))
        self._conn.executescript(_SCHEMA)
        self._words = {row[0] for row in self._conn.execute("SELECT lemma FROM known_words")}
        self._kanji = {row[0] for row in self._conn.execute("SELECT kanji FROM known_kanji")}

    def close(self) -> None:
        self._conn.close()

    # --- words -----------------------------------------------------------
    def is_word_known(self, lemma: str) -> bool:
        return lemma in self._words

    def add_word(self, lemma: str) -> None:
        lemma = lemma.strip()
        if not lemma:
            raise ValueError("lemma must not be empty")
        with self._conn:
            self._conn.execute("INSERT OR IGNORE INTO known_words(lemma) VALUES (?)", (lemma,))
        self._words = self._words | {lemma}

    def remove_word(self, lemma: str) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM known_words WHERE lemma = ?", (lemma,))
        self._words = self._words - {lemma}

    def words(self) -> frozenset[str]:
        return frozenset(self._words)

    # --- kanji -----------------------------------------------------------
    def is_kanji_known(self, kanji: str) -> bool:
        return kanji in self._kanji

    def add_kanji(self, kanji: str) -> None:
        if len(kanji) != 1 or not is_kanji(kanji):
            raise ValueError(f"not a single kanji: {kanji!r}")
        with self._conn:
            self._conn.execute("INSERT OR IGNORE INTO known_kanji(kanji) VALUES (?)", (kanji,))
        self._kanji = self._kanji | {kanji}

    def remove_kanji(self, kanji: str) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM known_kanji WHERE kanji = ?", (kanji,))
        self._kanji = self._kanji - {kanji}

    def kanji(self) -> frozenset[str]:
        return frozenset(self._kanji)

    # --- bulk import -----------------------------------------------------
    def import_lines(self, lines: Iterable[str]) -> tuple[int, int]:
        """Import a word list: one entry per line; single kanji go to the kanji list.

        Lines may be tab/comma separated (e.g. an Anki export); the first column
        is used. Returns (words_added, kanji_added).
        """
        words: set[str] = set()
        kanji: set[str] = set()
        for raw in lines:
            first = raw.replace(",", "\t").split("\t", 1)[0].strip()
            if not first or first.startswith("#"):
                continue
            if len(first) == 1 and is_kanji(first):
                kanji.add(first)
            else:
                words.add(first)
        new_words = words - self._words
        new_kanji = kanji - self._kanji
        with self._conn:
            self._conn.executemany("INSERT OR IGNORE INTO known_words(lemma) VALUES (?)", [(w,) for w in new_words])
            self._conn.executemany("INSERT OR IGNORE INTO known_kanji(kanji) VALUES (?)", [(k,) for k in new_kanji])
        self._words = self._words | new_words
        self._kanji = self._kanji | new_kanji
        return len(new_words), len(new_kanji)
