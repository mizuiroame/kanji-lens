"""Names the user has marked, with the reading they have in the story (空木 = うつぎ)."""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping, Sequence
from pathlib import Path

import jaconv

from .text.chars import is_japanese, to_hiragana
from .text.tokenizer import MARKED_NAME, Token

MAX_NAME_CHARS = 20
MAX_READING_CHARS = 40
MAX_PIECES = 3  # words the tokenizer may have cut one name into
_LONG_VOWELS = str.maketrans({"ā": "aa", "ī": "ii", "ū": "uu", "ē": "ee", "ō": "ou"})
_KANA = re.compile(r"[ぁ-ゖー]+")
_NEVER_FIRST = tuple("ぁぃぅぇぉゃゅょっーん")
_NOT_IN_NAMES = {"接尾辞", "助詞", "助動詞", "補助記号", "空白", "記号"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS names (
    surface TEXT PRIMARY KEY,
    reading TEXT NOT NULL,
    added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def to_reading(text: str) -> str:
    """Hiragana of a reading typed in kana or in our alphabet; empty if it isn't one."""
    text = text.strip()
    if len(text) > MAX_READING_CHARS:
        return ""
    if not is_japanese(text):
        latin = text.lower().translate(_LONG_VOWELS)
        text = jaconv.alphabet2kana(re.sub(r"nn(?=[aiueoy])", "n'n", latin))  # Anna, not Kon'ichi
    kana = to_hiragana(text)
    valid = _KANA.fullmatch(kana) and not kana.startswith(_NEVER_FIRST) and not kana.endswith("っ") and "っっ" not in kana
    return kana if valid else ""


def is_name(text: str) -> bool:
    return is_japanese(text) and len(text) <= MAX_NAME_CHARS and not any(ch.isspace() for ch in text)


class NameStore:
    """Used from the GUI thread only, like the other stores."""

    def __init__(self, path: Path | str = ":memory:") -> None:
        self._conn = sqlite3.connect(str(path))
        self._conn.executescript(_SCHEMA)
        self._names = dict(self._conn.execute("SELECT surface, reading FROM names"))

    def close(self) -> None:
        self._conn.close()

    def all(self) -> Mapping[str, str]:
        return self._names

    def reading(self, surface: str) -> str | None:
        return self._names.get(surface)

    def add(self, surface: str, reading: str) -> None:
        surface, kana = surface.strip(), to_reading(reading)
        if not is_name(surface):
            raise ValueError(f"not a name: {surface!r}")
        if not kana:
            raise ValueError(f"not a reading: {reading!r}")
        with self._conn:
            self._conn.execute("INSERT OR REPLACE INTO names(surface, reading) VALUES (?, ?)", (surface, kana))
        self._names = {**self._names, surface: kana}

    def remove(self, surface: str) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM names WHERE surface = ?", (surface,))
        self._names = {s: r for s, r in self._names.items() if s != surface}


def _token(surface: str, reading: str) -> Token:
    return Token(surface=surface, reading=reading, lemma=surface, lemma_reading=reading,
                 pos="名詞", pos2="固有名詞", name_kind=MARKED_NAME)


def _spans(text: str, tokens: Sequence[Token]) -> list[tuple[int, int]]:
    """Where each token is in the text (the tokenizer drops the spaces)."""
    spans, pos = [], 0
    for token in tokens:
        found = text.find(token.surface, pos)
        start = found if found >= 0 else pos
        pos = start + len(token.surface)
        spans.append((start, pos))
    return spans


def mark(text: str, tokens: Sequence[Token], names: Mapping[str, str]) -> list[Token]:
    """The tokens, with each marked name as a single one.

    Only whole words: 光 is not a name in 光って, nor 海上 in 東海上空.
    """
    present = sorted((name for name in names if name in text), key=len, reverse=True)
    if not present:
        return list(tokens)
    spans = _spans(text, tokens)
    ends = {end: i for i, (_, end) in enumerate(spans)}
    marked: list[Token] = []
    i = 0
    while i < len(tokens):
        start = spans[i][0]
        name = next((n for n in present if text.startswith(n, start) and ends.get(start + len(n), -1) >= i), None)
        marked.append(tokens[i] if name is None else _token(name, names[name]))
        i = (i if name is None else ends[start + len(name)]) + 1
    return marked


def candidates(text: str, tokens: Sequence[Token], offset: int) -> list[tuple[str, str]]:
    """(name, reading) the word at ``offset`` may be, or be a part of; the word alone comes first."""
    spans = _spans(text, tokens)
    here = next((i for i, (a, b) in enumerate(spans) if a <= offset < b), None)
    if here is None:
        return []
    found = []
    for size in range(1, MAX_PIECES + 1):
        for first in range(max(0, here - size + 1), min(here, len(tokens) - size) + 1):
            run = range(first, first + size)
            in_one_piece = all(spans[i][1] == spans[i + 1][0] for i in run[:-1])
            if size > 1 and (not in_one_piece or any(tokens[i].pos in _NOT_IN_NAMES for i in run)):
                continue
            surface = text[spans[first][0]:spans[run[-1]][1]]
            if len(surface) <= MAX_NAME_CHARS:
                found.append((surface, to_reading("".join(tokens[i].reading for i in run))))
    return found
