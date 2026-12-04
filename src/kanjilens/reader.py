"""High-level pipeline: text -> annotated words with dictionary and JLPT data."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Protocol

from .annotate import AnnotatedWord, KnownLookup, annotate_word
from .dictionary.lookup import Entry
from .names import NameStore, candidates, mark
from .text import game_readings
from .text.chars import has_kanji, is_kana, to_hiragana, to_romaji
from .text.grammar import conj_form_note, particle_note
from .text.grammar_notes import GrammarNote, notes_for
from .text.tokenizer import MARKED_NAME, Token, Tokenizer
from .text.words import Word, group


class DictionaryLike(Protocol):
    def lookup(self, text: str, reading: str | None = None, limit: int = 5) -> list[Entry]: ...
    def jlpt_level(self, lemma: str, reading: str | None = None) -> int | None: ...


HONORIFIC_PREFIXES = {"お", "ご"}
PARTICLE = "particle"  # in a dictionary sense's part of speech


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
        self.game_readings: dict[str, str] = {}  # this session's, from the game's furigana: 海上 -> うなかみ
        self.game_stems: dict[str, tuple[str, str]] = {}  # and over a verb's kanji: 失う -> (失, うしな)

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
        tokens = mark(text, self._tokenizer.tokenize(text), self.names.all())
        return self._join_prefixes(game_readings.apply(text, tokens, self.game_readings, self.game_stems))

    def learn_readings(self, seen: Iterable[tuple[str, ...]]) -> bool:
        """Furigana the game wrote over words, as (kanji, reading[, the characters after them]): they are read
        so from now on. Over a verb's kanji (失 in 失った) it is kept for that verb (失う) only. True if new."""
        whole, stems = dict(self.game_readings), dict(self.game_stems)
        for surface, reading, *after in seen:
            found = game_readings.clean(surface, reading)
            if found is None:
                continue
            surface, kana = found
            word = self._tokenizer.tokenize(surface + (after[0] if after else ""))[:1]
            tail = word[0].surface[len(surface):] if word and word[0].surface.startswith(surface) else ""
            if tail and all(map(is_kana, tail)):
                stems[word[0].lemma] = (surface, kana)
            else:
                whole[surface] = kana
        if whole == self.game_readings and stems == self.game_stems:
            return False
        self.game_readings, self.game_stems = whole, stems  # new dicts: a reader on another thread sees one or the other
        return True

    def _join_prefixes(self, tokens: list[Token]) -> list[Token]:
        """お + やおや is おやおや ('oh my'), not a polite 八百屋: a prefix and the kana word after it go together
        when the dictionary has them so (おかし, おなか)."""
        if self._dictionary is None:
            return tokens
        out: list[Token] = []
        i = 0
        while i < len(tokens):
            tok, after = tokens[i], tokens[i + 1] if i + 1 < len(tokens) else None
            if after is not None and self._one_word(tok, after):
                joined, reading = tok.surface + after.surface, tok.reading + after.reading
                out.append(replace(after, surface=joined, reading=reading, lemma=joined, lemma_reading=reading))
                i += 2
                continue
            out.append(tok)
            i += 1
        return out

    def _one_word(self, prefix: Token, word: Token) -> bool:
        if prefix.pos != "接頭辞" or prefix.surface not in HONORIFIC_PREFIXES:
            return False
        if word.pos != "名詞" or word.name_kind or word.surface != word.lemma or not all(map(is_kana, word.surface)):
            return False
        reading = to_hiragana(prefix.reading + word.reading)
        entries = self._dictionary.lookup(prefix.surface + word.surface, reading) if self._dictionary else []
        return any(reading in map(to_hiragana, e.readings) for e in entries)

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

    @staticmethod
    def _lookups(word: Word) -> list[tuple[str, str, bool]]:
        """(text, reading, only that reading). A noun with a suffix (おじさま, 王様) is looked up whole first:
        its own entry says more than おじ's."""
        tries = [(word.lemma, word.lemma_reading, False), (word.surface, word.lemma_reading, False),
                 (word.head.surface, word.lemma_reading, False)]
        if len(word.tokens) > 1 and all(t.pos == "接尾辞" for t in word.tokens[1:]):
            tries.insert(0, (word.surface, to_hiragana(word.reading), True))
        return list(dict.fromkeys(tries))

    def _particle(self, word: Word) -> WordDetail:
        """What a particle does; dictionary senses only where they are a particle's."""
        entries = list(self._dictionary.lookup(word.surface)) if self._dictionary is not None else []
        entries = [e for e in entries if any(PARTICLE in pos for sense in e.senses for pos in sense.pos)]
        note = particle_note(word.surface, word.head.pos2 if len(word.tokens) == 1 else "")
        return WordDetail(word=word, entries=tuple(entries[:1]), jlpt=None, grammar=(note,) if note else ())

    def detail(self, word: Word) -> WordDetail:
        if word.is_particle:
            return self._particle(word)
        entries: list[Entry] = []
        if self._dictionary is not None:
            for candidate, reading, exact in self._lookups(word):
                entries = self._dictionary.lookup(candidate, reading)
                if exact:  # the whole word only when read as it is here: lookup only ranks by reading
                    entries = [e for e in entries if reading in map(to_hiragana, e.readings)]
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
