"""Read-side access to the dictionary database: word lookup and JLPT levels."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from ..text.chars import has_kanji, to_hiragana


USUALLY_KANA = "word usually written using kana alone"
CANDIDATE_FACTOR = 4  # fetch extra rows so kana re-ranking has something to choose from


@dataclass(frozen=True)
class Sense:
    pos: tuple[str, ...]
    glosses: tuple[str, ...]
    misc: tuple[str, ...] = ()
    info: tuple[str, ...] = ()


@dataclass(frozen=True)
class Entry:
    id: int
    kanji: tuple[str, ...]
    readings: tuple[str, ...]
    senses: tuple[Sense, ...]
    common: bool

    @property
    def headword(self) -> str:
        return self.kanji[0] if self.kanji else self.readings[0]

    @property
    def usually_kana(self) -> bool:
        return not self.kanji or any(USUALLY_KANA in s.misc for s in self.senses)


class DictionaryUnavailable(RuntimeError):
    pass


class Dictionary:
    def __init__(self, path: Path | str) -> None:
        path = Path(path)
        if not path.exists():
            raise DictionaryUnavailable(f"dictionary not found at {path}; run `kanjilens setup`")
        self._conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)

    def close(self) -> None:
        self._conn.close()

    def _entry(self, entry_id: int) -> Entry:
        senses_json, = self._conn.execute("SELECT senses FROM entries WHERE id = ?", (entry_id,)).fetchone()
        rows = self._conn.execute(
            "SELECT text, is_kanji, common FROM forms WHERE entry_id = ? ORDER BY rowid", (entry_id,)
        ).fetchall()
        senses = tuple(
            Sense(tuple(s["pos"]), tuple(s["glosses"]), tuple(s.get("misc", ())), tuple(s.get("info", ())))
            for s in json.loads(senses_json)
        )
        return Entry(
            id=entry_id,
            kanji=tuple(t for t, k, _ in rows if k),
            readings=tuple(t for t, k, _ in rows if not k),
            senses=senses,
            common=any(c for _, _, c in rows),
        )

    def lookup(self, text: str, reading: str | None = None, limit: int = 5) -> list[Entry]:
        """Entries whose kanji or kana form equals ``text``.

        When ``reading`` is given, entries with that reading rank first, which
        disambiguates homographs such as 生 (なま / せい / いきる...).
        """
        text = text.strip()
        if not text:
            return []
        hira = to_hiragana(reading) if reading else None
        rows = self._conn.execute(
            """
            SELECT e.id,
                   MAX(CASE WHEN r.text = ? THEN 1 ELSE 0 END) AS reading_match,
                   e.priority
            FROM forms f
            JOIN entries e ON e.id = f.entry_id
            LEFT JOIN forms r ON r.entry_id = e.id AND r.is_kanji = 0
            WHERE f.text = ?
            GROUP BY e.id
            ORDER BY reading_match DESC, e.priority ASC, e.id ASC
            LIMIT ?
            """,
            (hira or "", text, limit * CANDIDATE_FACTOR),
        ).fetchall()
        entries = [(row[1], self._entry(row[0])) for row in rows]
        if not has_kanji(text):
            # A word written in kana is most likely one usually written in kana
            # (この -> 此の), not a rare kana reading of a kanji word (九 read この).
            entries.sort(key=lambda pair: (-pair[0], not pair[1].usually_kana))
        return [entry for _, entry in entries[:limit]]

    def jlpt_lists(self) -> dict[int, set[str]]:
        """Every word of each JLPT level (5..1)."""
        lists: dict[int, set[str]] = {}
        for expression, level in self._conn.execute("SELECT expression, level FROM jlpt"):
            lists.setdefault(level, set()).add(expression)
        return lists

    def jlpt_level(self, lemma: str, reading: str | None = None) -> int | None:
        """JLPT level 5..1, or None. Kana-only lemmas match on reading too."""
        hira = to_hiragana(reading) if reading else None
        if hira:
            row = self._conn.execute(
                "SELECT level FROM jlpt WHERE expression = ? AND reading = ?", (lemma, hira)
            ).fetchone()
            if row:
                return row[0]
        row = self._conn.execute("SELECT MAX(level) FROM jlpt WHERE expression = ?", (lemma,)).fetchone()
        if row and row[0] is not None:
            return row[0]
        if not has_kanji(lemma):
            row = self._conn.execute(
                "SELECT MAX(level) FROM jlpt WHERE reading = ?", (to_hiragana(lemma),)
            ).fetchone()
            if row and row[0] is not None:
                return row[0]
        return None
