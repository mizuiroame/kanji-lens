"""Spaced repetition of the words the user wants to learn, scheduled with FSRS-6.

FSRS models when each word is about to be forgotten and asks for it just before
(``retention`` is the wanted probability of remembering it). Cards and reviews
live in the user database next to the known words.
"""

from __future__ import annotations

import json
import random
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum
from functools import cached_property
from pathlib import Path

from fsrs import Card, Rating, Scheduler, State

__all__ = ["Context", "Counts", "Practice", "Rating", "StudyCard", "StudyStore", "day_start", "short_interval"]

DEFAULT_RETENTION = 0.9
NEW_PER_DAY = 10
LEARNED_DAYS = 21  # stability from which a word counts as learned (Anki's "mature")
LEARN_AHEAD = timedelta(minutes=20)  # with nothing else left, don't make the user wait for a learning step
DAY_STARTS_HOUR = 4  # local time: a session past midnight still belongs to the evening
MAX_DAYS = 3650
FORGOTTEN_DAYS = 7  # "forgotten lately": answered Again within this many days
AHEAD_DAYS = 7  # reviews that far ahead can be practised now


class Practice(Enum):
    """Words to go through again beyond the day's reviews (Anki's Custom Study). Never changes when they come back."""

    FORGOTTEN = "forgotten"
    AHEAD = "ahead"
    ALL = "all"


MARKED, FROM_KNOWN = "marked", "known"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS study_cards (
    lemma TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    sentence TEXT NOT NULL DEFAULT '',
    start INTEGER NOT NULL DEFAULT 0,
    translation TEXT NOT NULL DEFAULT '',
    image BLOB,
    audio BLOB,
    was_known INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL,
    due REAL NOT NULL,
    state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS study_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lemma TEXT NOT NULL,
    rating INTEGER NOT NULL,
    reviewed REAL NOT NULL,
    duration_ms INTEGER,
    state_before TEXT
);
CREATE INDEX IF NOT EXISTS study_reviews_lemma ON study_reviews(lemma, reviewed);
-- Practice beyond the day's reviews: kept apart, it never moves a word's next review.
CREATE TABLE IF NOT EXISTS study_practice (lemma TEXT NOT NULL, rating INTEGER NOT NULL, practiced REAL NOT NULL);
CREATE INDEX IF NOT EXISTS study_practice_lemma ON study_practice(lemma, practiced);
-- Words removed on the day they were started: they still count for that day's new words.
CREATE TABLE IF NOT EXISTS study_gone (first_reviewed REAL NOT NULL);
"""
_COLUMNS = "lemma, source, sentence, start, translation, state"


@dataclass(frozen=True)
class Context:
    """Where the word was found."""

    sentence: str = ""
    start: int = 0  # of the word within the sentence
    translation: str = ""
    image: bytes | None = None  # JPEG of the game
    audio: bytes | None = None  # Ogg Opus: the game's voice saying the line


@dataclass(frozen=True)
class StudyCard:
    lemma: str
    source: str
    sentence: str
    start: int
    translation: str
    state: str  # the FSRS card, as JSON

    @cached_property
    def fsrs(self) -> Card:
        return Card.from_json(self.state)

    @property
    def due(self) -> datetime:
        return self.fsrs.due

    @property
    def reviewed(self) -> bool:
        return self.fsrs.last_review is not None

    @property
    def in_review(self) -> bool:
        return self.fsrs.state == State.Review

    @property
    def stability(self) -> float:
        return self.fsrs.stability or 0.0

    @property
    def learned(self) -> bool:
        return self.in_review and self.stability >= LEARNED_DAYS


@dataclass(frozen=True)
class Counts:
    learning: int
    review: int
    new: int

    @property
    def total(self) -> int:
        return self.learning + self.review + self.new


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def day_start(now: datetime) -> datetime:
    """When the current study day began."""
    today = now.astimezone().date()
    start = _starts(today)
    return start if start <= now else _starts(today - timedelta(days=1))


def day_end(now: datetime) -> datetime:
    today = now.astimezone().date()
    start = _starts(today)
    return start if now < start else _starts(today + timedelta(days=1))


def _starts(day: date) -> datetime:
    # From the calendar, not 24 hours later: clocks may change in between.
    return datetime.combine(day, time(DAY_STARTS_HOUR)).astimezone(timezone.utc)


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """When a (local) day of study begins and ends, in UTC; right across clock changes too."""
    return _starts(day), _starts(day + timedelta(days=1))


def short_interval(delta: timedelta) -> str:
    minutes = max(1, round(delta.total_seconds() / 60))
    if minutes < 60:
        return f"{minutes} min"
    if minutes < 24 * 60:
        return f"{round(minutes / 60)} h"
    days = round(minutes / (24 * 60))
    if days < 31:
        return f"{days} d"
    return f"{days / 30:.1f} mo" if days < 365 else f"{days / 365:.1f} y"


class StudyStore:
    """Cards are keyed by dictionary form, like the known words."""

    def __init__(self, path: Path | str, clock: Callable[[], datetime] = _utc_now,
                 retention: float = DEFAULT_RETENTION, fuzz: bool = True) -> None:
        self._conn = sqlite3.connect(str(path))
        self._conn.executescript(_SCHEMA)
        if "audio" not in self._columns():  # from before 0.7
            try:
                with self._conn:
                    self._conn.execute("ALTER TABLE study_cards ADD COLUMN audio BLOB")
            except sqlite3.OperationalError as error:
                if "duplicate column" not in str(error):
                    raise  # else another KanjiLens started at the same moment added it
        self._clock = clock
        self._fuzz = fuzz
        self._learned: frozenset[str] | None = None
        self.set_retention(retention)

    @property
    def retention(self) -> float:
        return self._scheduler.desired_retention

    def set_retention(self, retention: float) -> None:
        """For the next answers; the cards keep the dates they already have."""
        self._scheduler = Scheduler(desired_retention=retention, maximum_interval=MAX_DAYS, enable_fuzzing=self._fuzz)
        # Intervals shown on the buttons: without the random spread.
        self._plain = Scheduler(desired_retention=retention, maximum_interval=MAX_DAYS, enable_fuzzing=False)

    def close(self) -> None:
        self._conn.close()

    def _columns(self) -> set[str]:
        return {row[1] for row in self._conn.execute("PRAGMA table_info(study_cards)")}

    # --- cards -------------------------------------------------------------
    def add(self, lemma: str, context: Context = Context(), was_known: bool = False) -> bool:
        """Start studying a word; False if it already was. Progress is never lost."""
        self._learned = None
        lemma = lemma.strip()
        if not lemma:
            raise ValueError("lemma must not be empty")
        existing = self.card(lemma)
        if existing is not None:
            if existing.source == FROM_KNOWN:
                with self._conn:
                    self._conn.execute("UPDATE study_cards SET source = ?, was_known = ? WHERE lemma = ?",
                                       (MARKED, was_known, lemma))
                    self._set_context(lemma, context)
                return True
            return False
        with self._conn:
            self._insert(lemma, MARKED, was_known)
            self._set_context(lemma, context)
        return True

    def _insert(self, lemma: str, source: str, was_known: bool = False) -> None:
        now = self._clock()
        self._conn.execute(
            "INSERT INTO study_cards(lemma, source, was_known, created, due, state) VALUES (?, ?, ?, ?, ?, ?)",
            (lemma, source, was_known, now.timestamp(), now.timestamp(), Card(due=now).to_json()),
        )

    def _set_context(self, lemma: str, context: Context) -> None:
        self._conn.execute(
            "UPDATE study_cards SET sentence = ?, start = ?, translation = ?, image = ?, audio = ? WHERE lemma = ?",
            (context.sentence, context.start, context.translation, context.image, context.audio, lemma),
        )

    def fill_translation(self, sentence: str, translation: str) -> bool:
        """Give the translation of a sentence to its cards still without one; True if there were any."""
        if not sentence or not translation:
            return False
        with self._conn:
            cursor = self._conn.execute("UPDATE study_cards SET translation = ? WHERE sentence = ? AND translation = ''",
                                        (translation, sentence))
        return cursor.rowcount > 0

    def remove(self, lemma: str) -> bool:
        """Forget the card; True if the word was a known one before it was marked to learn."""
        self._learned = None
        row = self._conn.execute("SELECT was_known FROM study_cards WHERE lemma = ?", (lemma,)).fetchone()
        first = self._conn.execute("SELECT MIN(reviewed) FROM study_reviews WHERE lemma = ?", (lemma,)).fetchone()[0]
        today = day_start(self._clock()).timestamp()
        with self._conn:
            self._conn.execute("DELETE FROM study_gone WHERE first_reviewed < ?", (today,))
            if first is not None and first >= today:
                self._conn.execute("INSERT INTO study_gone(first_reviewed) VALUES (?)", (first,))
            self._conn.execute("DELETE FROM study_cards WHERE lemma = ?", (lemma,))
            self._conn.execute("DELETE FROM study_reviews WHERE lemma = ?", (lemma,))
            self._conn.execute("DELETE FROM study_practice WHERE lemma = ?", (lemma,))
        return bool(row and row[0])

    def card(self, lemma: str) -> StudyCard | None:
        row = self._conn.execute(f"SELECT {_COLUMNS} FROM study_cards WHERE lemma = ?", (lemma,)).fetchone()
        return StudyCard(*row) if row else None

    def lemmas(self) -> list[str]:
        """The words marked to learn (not the known ones that come along), the oldest first."""
        rows = self._conn.execute("SELECT lemma FROM study_cards WHERE source = ? ORDER BY created", (MARKED,))
        return [row[0] for row in rows]

    def learned_lemmas(self) -> set[str]:
        """The words remembered well by now (stable for LEARNED_DAYS), as Anki's "mature". Kept until an answer
        or a change of the cards, so asking often costs nothing."""
        if self._learned is None:
            rows = self._conn.execute(f"SELECT {_COLUMNS} FROM study_cards")
            self._learned = frozenset(card.lemma for card in (StudyCard(*row) for row in rows) if card.learned)
        return set(self._learned)

    def is_marked(self, lemma: str) -> bool:
        card = self.card(lemma)
        return card is not None and card.source == MARKED

    def image(self, lemma: str) -> bytes | None:
        row = self._conn.execute("SELECT image FROM study_cards WHERE lemma = ?", (lemma,)).fetchone()
        return row[0] if row else None

    def audio(self, lemma: str) -> bytes | None:
        row = self._conn.execute("SELECT audio FROM study_cards WHERE lemma = ?", (lemma,)).fetchone()
        return row[0] if row else None

    def is_empty(self) -> bool:
        return self._conn.execute("SELECT 1 FROM study_cards LIMIT 1").fetchone() is None

    # --- queue ---------------------------------------------------------------
    def _active(self, known: frozenset[str], include_known: bool) -> list[StudyCard]:
        """Cards to study, the most overdue first. A word marked as known rests unless known words are included."""
        rows = self._conn.execute(f"SELECT {_COLUMNS} FROM study_cards ORDER BY due, created")
        cards = (StudyCard(*row) for row in rows)
        return [c for c in cards if (include_known if c.lemma in known else c.source == MARKED)]

    def _introduced_today(self) -> int:
        since = day_start(self._clock()).timestamp()
        sql = "SELECT COUNT(*) FROM (SELECT MIN(reviewed) AS first FROM study_reviews GROUP BY lemma) WHERE first >= ?"
        gone = "SELECT COUNT(*) FROM study_gone WHERE first_reviewed >= ?"
        return self._conn.execute(sql, (since,)).fetchone()[0] + self._conn.execute(gone, (since,)).fetchone()[0]

    def _new(self, active: list[StudyCard], known: frozenset[str], include_known: bool, new_per_day: int) -> list[StudyCard]:
        room = max(0, new_per_day - self._introduced_today())
        waiting = sorted((c for c in active if not c.reviewed), key=lambda c: c.lemma in known)  # known ones last
        if include_known:
            stored = {c.lemma for c in active}
            waiting += [self.unseen(w) for w in sorted(known - stored)[:room]]
        return waiting[:room]

    def unseen(self, lemma: str) -> StudyCard:
        """Card of a known word before its first answer; it isn't stored."""
        return StudyCard(lemma, FROM_KNOWN, "", 0, "", Card(card_id=0, due=self._clock()).to_json())

    def _queues(self, known: frozenset[str], include_known: bool,
                new_per_day: int) -> tuple[list[StudyCard], list[StudyCard], list[StudyCard]]:
        active = self._active(known, include_known)
        started = [c for c in active if c.reviewed]
        learning = [c for c in started if not c.in_review]
        # A review is for a day, not for an exact minute.
        end_of_day = day_end(self._clock())
        review = [c for c in started if c.in_review and c.due < end_of_day]
        return learning, review, self._new(active, known, include_known, new_per_day)

    def next_card(self, known: frozenset[str] = frozenset(), include_known: bool = False,
                  new_per_day: int = NEW_PER_DAY) -> StudyCard | None:
        learning, review, new = self._queues(known, include_known, new_per_day)
        now = self._clock()
        ready = [c for c in learning if c.due <= now]
        for queue in (ready, review, new):
            if queue:
                return queue[0]
        return next((c for c in learning if c.due <= now + LEARN_AHEAD), None)

    def counts(self, known: frozenset[str] = frozenset(), include_known: bool = False,
               new_per_day: int = NEW_PER_DAY) -> Counts:
        learning, review, new = self._queues(known, include_known, new_per_day)
        soon = day_end(self._clock())
        return Counts(sum(c.due < soon for c in learning), len(review), len(new))

    # --- answering -------------------------------------------------------------
    def preview(self, lemma: str) -> dict[Rating, timedelta]:
        """How long until the word is asked again, for each answer."""
        now = self._clock()
        stored = self.card(lemma)
        card = stored.fsrs if stored else Card(due=now)
        return {r: self._plain.review_card(card, r, now)[0].due - now for r in Rating}

    def review(self, lemma: str, rating: Rating, duration_ms: int | None = None) -> StudyCard:
        self._learned = None
        now = self._clock()
        before = self.card(lemma)
        with self._conn:
            if before is None:  # a known word asked for the first time
                self._insert(lemma, FROM_KNOWN)
            card, _ = self._scheduler.review_card(before.fsrs if before else Card(due=now), rating, now)
            self._conn.execute("UPDATE study_cards SET due = ?, state = ? WHERE lemma = ?",
                               (card.due.timestamp(), card.to_json(), lemma))
            self._conn.execute(
                "INSERT INTO study_reviews(lemma, rating, reviewed, duration_ms, state_before) VALUES (?, ?, ?, ?, ?)",
                (lemma, int(rating), now.timestamp(), duration_ms, before.state if before else None),
            )
        return self.card(lemma)

    # --- practice ----------------------------------------------------------
    def practice(self, kind: Practice) -> list[str]:
        """The words to practise, in the order to ask them."""
        now = self._clock()
        started = [c for c in self._active(frozenset(), include_known=False) if c.reviewed]
        if kind is Practice.FORGOTTEN:
            since = (now - timedelta(days=FORGOTTEN_DAYS)).timestamp()
            rows = self._conn.execute(
                "SELECT lemma FROM study_reviews WHERE rating = ? AND reviewed >= ? "
                "GROUP BY lemma ORDER BY MAX(reviewed) DESC", (int(Rating.Again), since))
            wanted = {c.lemma for c in started}
            return [row[0] for row in rows if row[0] in wanted]
        if kind is Practice.AHEAD:
            today_ends, until = day_end(now), now + timedelta(days=AHEAD_DAYS)
            return [c.lemma for c in started if c.in_review and today_ends <= c.due < until]  # already by due
        words = [c.lemma for c in started]
        random.shuffle(words)
        return words

    def practiced(self, lemma: str, rating: Rating) -> None:
        """A practice answer, only logged (for statistics later): the word's schedule stays as it is."""
        with self._conn:
            self._conn.execute("INSERT INTO study_practice(lemma, rating, practiced) VALUES (?, ?, ?)",
                               (lemma, int(rating), self._clock().timestamp()))

    def last_review(self) -> int | None:
        return self._conn.execute("SELECT MAX(id) FROM study_reviews").fetchone()[0]

    def undo(self, review_id: int) -> str | None:
        """Take back an answer (the last one of its word); returns the word, or None if it is gone."""
        self._learned = None
        row = self._conn.execute("SELECT lemma, state_before FROM study_reviews WHERE id = ?", (review_id,)).fetchone()
        if row is None:
            return None
        lemma, before = row
        with self._conn:
            self._conn.execute("DELETE FROM study_reviews WHERE id = ?", (review_id,))
            if before is None:
                self._conn.execute("DELETE FROM study_cards WHERE lemma = ? AND source = ?", (lemma, FROM_KNOWN))
                # Marked since: keep the card, as new.
                fresh = Card(due=self._clock())
                before = fresh.to_json()
            due = json.loads(before)["due"]
            self._conn.execute("UPDATE study_cards SET due = ?, state = ? WHERE lemma = ?",
                               (datetime.fromisoformat(due).timestamp(), before, lemma))
        return lemma
