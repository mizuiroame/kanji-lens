"""High-level pipeline: text -> annotated words with dictionary and JLPT data."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from .annotate import AnnotatedWord, KnownLookup, annotate_word
from .dictionary.lookup import Entry
from .text.grammar import conj_form_note
from .text.tokenizer import Tokenizer
from .text.words import Word, group


class DictionaryLike(Protocol):
    def lookup(self, text: str, reading: str | None = None, limit: int = 5) -> list[Entry]: ...
    def jlpt_level(self, lemma: str, reading: str | None = None) -> int | None: ...


@dataclass(frozen=True)
class WordDetail:
    """Everything the dictionary panel shows for one word."""

    word: Word
    entries: tuple[Entry, ...]
    jlpt: int | None
    grammar: tuple[str, ...]


@dataclass(frozen=True)
class SentenceAnalysis:
    text: str
    words: tuple[AnnotatedWord, ...]
    jlpt_counts: dict[str, int]  # {"N5": 3, ..., "?": 1}
    translation: str | None = None

    @property
    def content_words(self) -> tuple[AnnotatedWord, ...]:
        return tuple(w for w in self.words if w.word.is_content)


class Reader:
    def __init__(self, tokenizer: Tokenizer, known: KnownLookup, dictionary: DictionaryLike | None) -> None:
        self._tokenizer = tokenizer
        self._known = known
        self._dictionary = dictionary
        self._levels: dict[str, int | None] = {}

    def close(self) -> None:
        close = getattr(self._dictionary, "close", None)
        if close is not None:
            close()

    @property
    def has_dictionary(self) -> bool:
        return self._dictionary is not None

    def _jlpt(self, word: Word) -> int | None:
        if self._dictionary is None or not word.is_content:
            return None
        return self._dictionary.jlpt_level(word.lemma, word.lemma_reading)

    def level(self, lemma: str) -> int | None:
        """JLPT level of a word on its own (a known word has no reading stored)."""
        if self._dictionary is None:
            return None
        if lemma not in self._levels:
            self._levels[lemma] = self._dictionary.jlpt_level(lemma)
        return self._levels[lemma]

    def entries(self, lemma: str) -> tuple[Entry, ...]:
        """Dictionary entries of a word given on its own."""
        return tuple(self._dictionary.lookup(lemma)) if self._dictionary is not None else ()

    def annotate(self, text: str) -> list[AnnotatedWord]:
        words = group(self._tokenizer.tokenize(text))
        return [annotate_word(w, self._known, self._jlpt(w)) for w in words]

    def analyze(self, text: str, translation: str | None = None) -> SentenceAnalysis:
        words = self.annotate(text)
        counts: Counter[str] = Counter()
        for aw in words:
            if aw.word.is_content:
                counts[f"N{aw.jlpt}" if aw.jlpt else "?"] += 1
        return SentenceAnalysis(text=text, words=tuple(words), jlpt_counts=dict(counts), translation=translation)

    def detail(self, word: Word) -> WordDetail:
        entries: list[Entry] = []
        if self._dictionary is not None:
            for candidate in dict.fromkeys((word.lemma, word.surface, word.head.surface)):
                entries = self._dictionary.lookup(candidate, word.lemma_reading)
                if entries:
                    break
        grammar = list(word.grammar)
        if len(word.tokens) == 1 and word.head.conj_type:
            form = conj_form_note(word.head.conj_form)
            if form and form != "plain form":
                grammar.append(form)
        return WordDetail(word=word, entries=tuple(entries), jlpt=self._jlpt(word), grammar=tuple(grammar))
