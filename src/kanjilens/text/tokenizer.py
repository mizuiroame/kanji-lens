"""Thin wrapper over fugashi/UniDic producing plain immutable tokens."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from .chars import has_kanji, is_katakana, to_hiragana

_EMPTY = {"", "*"}
_KATAKANA_WORD = re.compile(r"[ァ-ヺー]+")  # no ・, which keeps words apart

# UniDic picks formal/rare readings for a few very common words; learners
# expect the everyday one.
READING_OVERRIDES: dict[str, str] = {
    "日本": "にほん",
    "私": "わたし",
    "明日": "あした",
}


@dataclass(frozen=True)
class Token:
    surface: str
    reading: str  # hiragana reading of the surface form
    lemma: str  # dictionary form as written (e.g. 見る)
    lemma_reading: str  # hiragana reading of the dictionary form
    pos: str  # UniDic pos1 (名詞, 動詞, 助動詞, ...)
    pos2: str = ""
    conj_type: str = ""
    conj_form: str = ""
    name_kind: str = ""  # "given name", "surname"... for proper nouns
    from_game: bool = False  # its reading is the one the game wrote over it (text/game_readings.py)


MARKED_NAME = "name"  # the kind of those the user has marked
NAME_KINDS = {
    ("人名", "名"): "given name", ("人名", "姓"): "surname", ("人名", "一般"): "person's name",
    ("地名", "一般"): "place name", ("地名", "国"): "place name",
}


def _name_kind(feat) -> str:
    if _clean(getattr(feat, "pos2", "")) != "固有名詞":
        return ""
    return NAME_KINDS.get((_clean(getattr(feat, "pos3", "")), _clean(getattr(feat, "pos4", ""))), "")


def _name_reading(feat) -> str:
    """UniDic gives some surnames with the の they had of old (橘: タチバナノ); their lemma is the plain reading."""
    lemma = _clean(getattr(feat, "lemma", ""))
    return to_hiragana(lemma) if lemma and all(is_katakana(ch) for ch in lemma) else ""


def token_spans(text: str, tokens: Sequence[Token]) -> list[tuple[int, int]]:
    """Where each token is in the text (the tokenizer drops the spaces)."""
    spans, pos = [], 0
    for token in tokens:
        found = text.find(token.surface, pos)
        start = found if found >= 0 else pos
        pos = start + len(token.surface)
        spans.append((start, pos))
    return spans


def join_cut_katakana(text: str, tokens: Sequence[Token]) -> list[Token]:
    """The tokens, with each katakana name UniDic cut after its first letters made one again.

    A name it doesn't know can come out as a lone letter and the word hidden in the rest (セバス: セ + "bus").
    The letter takes that word only: what follows (サン, ハウス) stays apart, as does katakana cut into
    words (ゲームセンター).
    """
    spans = token_spans(text, tokens)

    def goes_on(i: int) -> bool:
        """Is token ``i`` katakana written right after the katakana before it?"""
        return (0 < i < len(tokens) and spans[i - 1][1] == spans[i][0]
                and all(_KATAKANA_WORD.fullmatch(t.surface) for t in tokens[i - 1:i + 1]))

    joined: list[Token] = []
    first = 0
    while first < len(tokens):
        last = first
        while tokens[last].pos == "記号" and goes_on(last + 1) and tokens[last + 1].pos != "接尾辞":
            last += 1
        surface = "".join(t.surface for t in tokens[first:last + 1])
        joined.append(tokens[first] if last == first else _unknown_word(surface))
        first = last + 1
    return joined


def _unknown_word(surface: str) -> Token:
    reading = to_hiragana(surface)
    return Token(surface=surface, reading=reading, lemma=surface, lemma_reading=surface, pos="名詞", pos2="普通名詞")


class Tokenizer(Protocol):
    def tokenize(self, text: str) -> list[Token]: ...


def _clean(value: object) -> str:
    text = "" if value is None else str(value)
    return "" if text in _EMPTY else text


class FugashiTokenizer:
    """UniDic-backed tokenizer. Construct once; MeCab startup is not free."""

    def __init__(self) -> None:
        import fugashi  # imported lazily so pure-logic tests don't need MeCab

        self._tagger = fugashi.Tagger()

    def tokenize(self, text: str) -> list[Token]:
        tokens: list[Token] = []
        for word in self._tagger(text):
            feat = word.feature
            surface = word.surface
            reading = READING_OVERRIDES.get(surface) or to_hiragana(_clean(getattr(feat, "kana", ""))) or surface
            name_kind = _name_kind(feat)
            name_reading = _name_reading(feat) if name_kind and has_kanji(surface) else ""
            reading = name_reading or reading
            lemma = _clean(getattr(feat, "orthBase", "")) or _clean(getattr(feat, "lemma", "")) or surface
            if has_kanji(lemma):
                lemma_reading = (
                    READING_OVERRIDES.get(lemma) or name_reading or to_hiragana(_clean(getattr(feat, "kanaBase", ""))) or reading
                )
            else:
                lemma_reading = lemma  # keep katakana words (チケット) as written
            tokens.append(
                Token(
                    surface=surface,
                    reading=reading,
                    lemma=lemma,
                    lemma_reading=lemma_reading,
                    pos=_clean(getattr(feat, "pos1", "")),
                    pos2=_clean(getattr(feat, "pos2", "")),
                    conj_type=_clean(getattr(feat, "cType", "")),
                    conj_form=_clean(getattr(feat, "cForm", "")),
                    name_kind=name_kind,
                )
            )
        return join_cut_katakana(text, tokens)


@lru_cache(maxsize=1)
def default_tokenizer() -> FugashiTokenizer:
    return FugashiTokenizer()
