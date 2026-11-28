"""Thin wrapper over fugashi/UniDic producing plain immutable tokens."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

from .chars import has_kanji, to_hiragana

_EMPTY = {"", "*"}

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
            lemma = _clean(getattr(feat, "orthBase", "")) or _clean(getattr(feat, "lemma", "")) or surface
            if has_kanji(lemma):
                lemma_reading = (
                    READING_OVERRIDES.get(lemma) or to_hiragana(_clean(getattr(feat, "kanaBase", ""))) or reading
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
                )
            )
        return tokens


@lru_cache(maxsize=1)
def default_tokenizer() -> FugashiTokenizer:
    return FugashiTokenizer()
