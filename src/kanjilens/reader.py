"""High-level pipeline: text -> annotated words with dictionary and JLPT data."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from .annotate import AnnotatedWord, KnownLookup, annotate_word
from .dictionary.lookup import Entry
from .names import NameStore, candidates, mark
from .text.chars import has_kanji, to_romaji
from .text.grammar import conj_form_note
from .text.grammar_notes import GrammarNote, notes_for
from .text.tokenizer import MARKED_NAME, Token, Tokenizer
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
    name: str = ""  # in our alphabet, when the word is somebody's or some place's name
    name_kind: str = ""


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
    def __init__(self, tokenizer: Tokenizer, known: KnownLookup, dictionary: DictionaryLike | None,
                 names: NameStore | None = None) -> None:
        self._tokenizer = tokenizer
        self._known = known
        self._dictionary = dictionary
        self._levels: dict[str, int | None] = {}
        self._jlpt_lists: dict[int, set[str]] | None = None
        self.names = names or NameStore()

    def close(self) -> None:
        self.names.close()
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

    def jlpt_lists(self) -> dict[int, set[str]]:
        """Every word of each JLPT level; empty without a dictionary. Read once."""
        if self._jlpt_lists is None:
            lists = getattr(self._dictionary, "jlpt_lists", None)  # a stand-in dictionary may not have them
            self._jlpt_lists = lists() if lists is not None else {}
        return self._jlpt_lists

    def entries(self, lemma: str) -> tuple[Entry, ...]:
        """Dictionary entries of a word given on its own."""
        return tuple(self._dictionary.lookup(lemma)) if self._dictionary is not None else ()

    def _tokens(self, text: str) -> list[Token]:
        return mark(text, self._tokenizer.tokenize(text), self.names.all())

    def name_candidates(self, text: str, offset: int) -> list[tuple[str, str]]:
        """(name, reading) that the word at ``offset`` may be, or be a part of."""
        return candidates(text, self._tokens(text), offset)

    def annotate(self, text: str) -> list[AnnotatedWord]:
        words = group(self._tokens(text))
        return [annotate_word(w, self._known, self._jlpt(w)) for w in words]

    @staticmethod
    def grammar_notes(analysis: SentenceAnalysis, limit: int | None = None) -> tuple[GrammarNote, ...]:
        """From the words already read, so marked names stay names."""
        tokens = [token for aw in analysis.words for token in aw.word.tokens]
        return notes_for(tokens, analysis.text, limit=limit)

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
        kind = word.head.name_kind if self._is_name(word.head) else ""
        return WordDetail(word=word, entries=tuple(entries), jlpt=self._jlpt(word), grammar=tuple(grammar),
                          name=to_romaji(word.head.reading) if kind else "", name_kind=kind)

    def _is_name(self, token: Token) -> bool:
        """The tokenizer takes some everyday words for names (仲間, a surname too)."""
        if not token.name_kind:
            return False
        if token.name_kind == MARKED_NAME:
            return True
        entries = self._dictionary.lookup(token.surface) if self._dictionary is not None else []
        return not any(e.common and (token.surface in e.kanji or (e.usually_kana and token.surface in e.readings))
                       for e in entries)

    def names_spelled_out(self, text: str) -> str:
        """The text with people's names in our alphabet: a translator can't tell how their kanji are read."""
        parts, pos, after_name = [], 0, False
        for token in self._tokens(text):
            start = text.find(token.surface, pos)
            if start < 0:
                continue
            person = token.name_kind and token.name_kind != "place name"
            joined = after_name and start == pos
            unclear = has_kanji(token.surface) or joined or token.name_kind == MARKED_NAME
            after_name = bool(person) and unclear and self._is_name(token)
            if after_name:
                parts += [text[pos:start], " " if joined else "", to_romaji(token.reading)]
            else:
                parts.append(text[pos:start + len(token.surface)])
            pos = start + len(token.surface)
        return "".join([*parts, text[pos:]])
