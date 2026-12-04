"""Readings the game gives in its own furigana (海上 = うなかみ in one story, かいじょう in the dictionary).

A game usually writes the furigana once, the first time; KanjiLens remembers it and uses it every time the
word comes back. Only whole words take it, as marked names do (海 is not 海上's first half), or the kanji of
the same verb or adjective before its kana ending: ゆ over 行 in 行く is for 行く, 行きます..., not for 行う."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import replace

from .chars import is_kana, is_kanji, to_hiragana
from .tokenizer import MARKED_NAME, Token, token_spans

MAX_SURFACE = 8  # furigana sits over a word, not a sentence
MAX_READING = 16


def clean(surface: str, reading: str) -> tuple[str, str] | None:
    """(kanji, hiragana) if it can be a game's furigana; None otherwise."""
    surface, kana = surface.strip(), to_hiragana(reading.strip())
    if not surface or len(surface) > MAX_SURFACE or not any(map(is_kanji, surface)):
        return None
    if not kana or len(kana) > MAX_READING or not all(map(is_kana, kana)):
        return None
    return surface, kana


Stems = Mapping[str, tuple[str, str]]  # dictionary form -> (its kanji, their reading): 行く -> (行, ゆ)


def apply(text: str, tokens: Sequence[Token], readings: Mapping[str, str], stems: Stems | None = None) -> list[Token]:
    """The tokens, with the game's readings where they fit."""
    stems = stems or {}
    present = sorted((s for s in readings if s in text), key=len, reverse=True)
    if not present and not stems:
        return list(tokens)
    spans = token_spans(text, tokens)
    ends = {end: i for i, (_, end) in enumerate(spans)}
    out: list[Token] = []
    i = 0
    while i < len(tokens):
        token, start = tokens[i], spans[i][0]
        whole = next((s for s in present if text.startswith(s, start) and ends.get(start + len(s), -1) >= i), None)
        if whole is not None:
            run = tokens[i:ends[start + len(whole)] + 1]
            own = to_hiragana("".join(t.reading for t in run))
            if _misread(own, readings[whole]) or (len(run) > 1 and not _joinable(run)):
                whole = None
        if token.name_kind == MARKED_NAME:
            out.append(token)
        elif whole is not None:
            last = ends[start + len(whole)]
            out.append(_whole(tokens[i:last + 1], whole, readings[whole]))
            i = last
        else:
            out.append(_stem(token, stems))
        i += 1
    return out


def _unvoiced(kana: str) -> str:
    """か for が, は for ぱ: what small kana that lost its dakuten looks like."""
    return "".join(unicodedata.normalize("NFD", ch)[0] for ch in kana)


def _misread(own: str, game: str) -> bool:
    """Furigana that differs from the dictionary's reading only in its dakuten: the dakuten was lost."""
    return own != game and _unvoiced(own) == _unvoiced(game)


def _joinable(run: Sequence[Token]) -> bool:
    """Several words under one furigana are one noun (明神 + 村): never a verb, a particle or a marked name."""
    return all(t.pos == "名詞" and t.name_kind != MARKED_NAME for t in run)


def _whole(run: Sequence[Token], surface: str, reading: str) -> Token:
    head = run[0]
    if len(run) == 1 and head.lemma != head.surface:  # inflected: its dictionary form keeps its own reading
        return replace(head, reading=reading, from_game=True)
    if len(run) == 1:
        return replace(head, reading=reading, lemma_reading=reading, from_game=True)
    return replace(head, surface=surface, reading=reading, lemma=surface, lemma_reading=reading, pos="名詞",
                   pos2="", conj_type="", conj_form="", from_game=True)


def _stem(token: Token, stems: Stems) -> Token:
    """行き with 行く's 行 = ゆ: ゆき. Only for the very word the furigana was seen on, and before kana."""
    if token.lemma not in stems:
        return token
    stem, kana = stems[token.lemma]
    tail, lemma_tail = token.surface[len(stem):], token.lemma[len(stem):]
    if not token.surface.startswith(stem) or not tail or not all(map(is_kana, tail + lemma_tail)):
        return token
    own = to_hiragana(token.reading)
    if own.endswith(to_hiragana(tail)) and _misread(own[:len(own) - len(tail)], kana):
        return token
    return replace(token, reading=kana + to_hiragana(tail), lemma_reading=kana + to_hiragana(lemma_tail),
                   from_game=True)
