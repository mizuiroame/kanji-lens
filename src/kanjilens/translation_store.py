"""Translations kept between sessions, in user.sqlite next to Study.

Filed under the translator that made them (e.g. ``cat:3.3b``, ``argos:2``) and the exact text it was given,
so a new translator, or a name read another way (which changes the text CAT-Translate gets), translates
again instead of showing an old answer. Nothing leaves this computer.

Only a cache: if the file can't be read or written (locked, full), it is as if nothing was kept.
Reading never writes (it runs on the UI thread, next to the other stores' writes): when a translation
was last used is noted with the next translation stored.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

KEEP = 20_000  # translations kept; the least recently used go first (a few MB at most)
PRUNE_SLACK = 0.05  # let it grow this share past KEEP before dropping, so not every put prunes

_SCHEMA = """
CREATE TABLE IF NOT EXISTS translations (
    engine TEXT NOT NULL,
    source TEXT NOT NULL,
    text TEXT NOT NULL,
    used REAL NOT NULL,
    PRIMARY KEY (engine, source)
);
CREATE INDEX IF NOT EXISTS translations_used ON translations(used);
"""


class TranslationStore:
    def __init__(self, path: Path | str, limit: int = KEEP, clock: Callable[[], float] = time.time) -> None:
        self._conn = sqlite3.connect(str(path))
        self._conn.execute("PRAGMA busy_timeout = 250")  # on the UI thread: never wait long for the others
        self._conn.execute("PRAGMA synchronous = NORMAL")
        self._conn.executescript(_SCHEMA)
        self._limit = limit
        self._clock = clock
        self._used: dict[tuple[str, str], float] = {}  # read since the last put: noted then
        self._count = self._conn.execute("SELECT COUNT(*) FROM translations").fetchone()[0]
        self._failed = False  # said once in the log

    def close(self) -> None:
        self._note_used()
        self._conn.close()

    def get(self, engine: str, source: str) -> str | None:
        try:
            row = self._conn.execute("SELECT text FROM translations WHERE engine = ? AND source = ?",
                                     (engine, source)).fetchone()
        except sqlite3.Error as exc:
            self._fail(exc)
            return None
        if row is None:
            return None
        self._used[engine, source] = self._clock()
        return row[0]

    def put(self, engine: str, source: str, text: str) -> None:
        if not engine or not text:
            return
        try:
            with self._conn:
                added = self._conn.execute("INSERT OR IGNORE INTO translations(engine, source, text, used) "
                                           "VALUES (?, ?, ?, ?)", (engine, source, text, self._clock())).rowcount
                if not added:
                    self._conn.execute("UPDATE translations SET text = ?, used = ? WHERE engine = ? AND source = ?",
                                       (text, self._clock(), engine, source))
                self._write_used()
                self._count += added
                if self._count > self._limit + int(self._limit * PRUNE_SLACK):
                    self._prune()
        except sqlite3.Error as exc:
            self._fail(exc)

    def _note_used(self) -> None:
        try:
            with self._conn:
                self._write_used()
        except sqlite3.Error as exc:
            self._fail(exc)

    def _write_used(self) -> None:
        if self._used:
            self._conn.executemany("UPDATE translations SET used = ? WHERE engine = ? AND source = ?",
                                   [(used, engine, source) for (engine, source), used in self._used.items()])
            self._used = {}

    def _prune(self) -> None:
        self._conn.execute("DELETE FROM translations WHERE rowid IN (SELECT rowid FROM translations "
                           "ORDER BY used DESC LIMIT -1 OFFSET ?)", (self._limit,))
        self._count = self._conn.execute("SELECT COUNT(*) FROM translations").fetchone()[0]

    def _fail(self, exc: sqlite3.Error) -> None:
        if not self._failed:
            log.warning("translations kept between sessions unavailable: %s", exc)
            self._failed = True
