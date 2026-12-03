"""What was read and looked up, day by day, in user.sqlite next to Study: for the Progress tab.

A line of the game counts once (the first time it is read); a word looked up counts again only after
LOOKUP_GAP_S. Nothing leaves this computer.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from .study import MARKED, _utc_now, day_bounds, day_start

LOOKUP_GAP_S = 300  # the same word looked up again within this is the same look
OFTEN_DAYS = 30
OFTEN_TIMES = 3
SUGGESTIONS = 12
KEEP_DAYS = 400  # older history is dropped: a year of it, and a little more

_SCHEMA = """
CREATE TABLE IF NOT EXISTS progress_lines (
    text TEXT PRIMARY KEY,
    first_read REAL NOT NULL,
    words INTEGER NOT NULL,
    understood INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS progress_lines_read ON progress_lines(first_read);
CREATE TABLE IF NOT EXISTS progress_lookups (
    lemma TEXT NOT NULL,
    looked REAL NOT NULL,
    sentence TEXT NOT NULL DEFAULT '',
    start INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS progress_lookups_lemma ON progress_lookups(lemma, looked);
CREATE INDEX IF NOT EXISTS progress_lookups_looked ON progress_lookups(looked);
"""


@dataclass(frozen=True)
class Day:
    date: date
    lines: int
    words: int
    understood: float | None  # share of the words read that were known; None without reading
    lookups: int
    added: int  # words added to Study
    reviews: int


@dataclass(frozen=True)
class Often:
    lemma: str
    times: int
    sentence: str  # the last one it was looked up in
    start: int


class ProgressStore:
    def __init__(self, path: Path | str, clock: Callable[[], datetime] = _utc_now) -> None:
        self._conn = sqlite3.connect(str(path))
        self._conn.execute("PRAGMA busy_timeout = 250")  # on the UI thread: never wait long for the others
        self._conn.execute("PRAGMA synchronous = NORMAL")
        self._conn.executescript(_SCHEMA)
        self._clock = clock
        self._forget_old()

    def _forget_old(self) -> None:
        before = (self._clock() - timedelta(days=KEEP_DAYS)).timestamp()
        with self._conn:
            self._conn.execute("DELETE FROM progress_lines WHERE first_read < ?", (before,))
            self._conn.execute("DELETE FROM progress_lookups WHERE looked < ?", (before,))

    def close(self) -> None:
        self._conn.close()

    # --- recording ---------------------------------------------------------------------------------
    def read(self, text: str, words: int, understood: int) -> bool:
        """A line of the game was read; False if it had been before."""
        with self._conn:
            cursor = self._conn.execute(
                "INSERT OR IGNORE INTO progress_lines(text, first_read, words, understood) VALUES (?, ?, ?, ?)",
                (text, self._clock().timestamp(), words, understood))
        return cursor.rowcount == 1

    def looked_up(self, lemma: str, sentence: str = "", start: int = 0) -> bool:
        """A word was looked up; False if it just had been (the same look)."""
        now = self._clock().timestamp()
        recent = self._conn.execute("SELECT 1 FROM progress_lookups WHERE lemma = ? AND looked > ? LIMIT 1",
                                    (lemma, now - LOOKUP_GAP_S)).fetchone()
        if recent:
            return False
        with self._conn:
            self._conn.execute("INSERT INTO progress_lookups(lemma, looked, sentence, start) VALUES (?, ?, ?, ?)",
                               (lemma, now, sentence, start))
        return True

    # --- reading back --------------------------------------------------------------------------------
    def days(self, count: int) -> list[Day]:
        """The last ``count`` days, the oldest first; days start at the hour Study's do."""
        today = day_start(self._clock()).astimezone().date()
        return [self._day(today - timedelta(days=back)) for back in range(count - 1, -1, -1)]

    def _day(self, day: date) -> Day:
        start, end = day_bounds(day)
        span = (start.timestamp(), end.timestamp())
        lines, words, understood = self._conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(words), 0), COALESCE(SUM(understood), 0) FROM progress_lines "
            "WHERE first_read >= ? AND first_read < ?", span).fetchone()
        lookups = self._count("SELECT COUNT(*) FROM progress_lookups WHERE looked >= ? AND looked < ?", span)
        added = self._count("SELECT COUNT(*) FROM study_cards WHERE source = ? AND created >= ? AND created < ?",
                            (MARKED, *span))
        reviews = self._count("SELECT COUNT(*) FROM study_reviews WHERE reviewed >= ? AND reviewed < ?", span)
        share = understood / words if words else None
        return Day(day, lines, words, share, lookups, added, reviews)

    def _count(self, sql: str, args: tuple) -> int:
        try:
            return self._conn.execute(sql, args).fetchone()[0]
        except sqlite3.OperationalError as error:
            if "no such table" not in str(error):
                raise
            return 0  # Study's tables not made yet (a store on its own)

    def often_looked_up(self, min_times: int = OFTEN_TIMES, leave_out: Iterable[str] = (),
                        limit: int = SUGGESTIONS) -> list[Often]:
        """Words looked up again and again lately, the most looked up first."""
        since = (self._clock() - timedelta(days=OFTEN_DAYS)).timestamp()
        rows = self._conn.execute(
            "SELECT lemma, COUNT(*) AS times, MAX(looked) FROM progress_lookups WHERE looked >= ? "
            "GROUP BY lemma HAVING times >= ? ORDER BY times DESC, MAX(looked) DESC", (since, min_times))
        skip = set(leave_out)
        found = []
        for lemma, times, last in rows:
            if lemma in skip:
                continue
            sentence, start = self._conn.execute(
                "SELECT sentence, start FROM progress_lookups WHERE lemma = ? AND looked = ?", (lemma, last)).fetchone()
            found.append(Often(lemma, times, sentence, start))
            if len(found) == limit:
                break
        return found


def coverage(lists: Mapping[int, set[str]], have: set[str]) -> dict[int, tuple[int, int]]:
    """For each JLPT level: (words of it you have, words in it)."""
    return {level: (len(words & have), len(words)) for level, words in lists.items()}
