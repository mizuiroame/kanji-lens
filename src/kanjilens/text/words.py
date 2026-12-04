"""Group raw tokens into learner-friendly words (食べ+られ+なかっ+た -> 食べられなかった)."""

from __future__ import annotations

from dataclasses import dataclass, field

from .chars import has_kanji, to_hiragana
from .grammar import TE_DEPENDENT, note_for, suffix_note
from .tokenizer import Token

_INFLECTING = {"動詞", "形容詞", "形状詞", "助動詞"}
_TE_PARTICLES = {"て", "で", "ちゃ", "じゃ"}
_CONJUNCTIVE_ATTACH = {"て", "で", "ば", "たら", "ながら", "つつ", "ても", "でも"}
_PUNCT_POS = {"補助記号", "空白", "記号"}
_FINAL_RUN = {"準体助詞", "終助詞"}


@dataclass(frozen=True)
class Word:
    tokens: tuple[Token, ...]
    grammar: tuple[str, ...] = field(default=())

    @property
    def head(self) -> Token:
        return self.tokens[0]

    @property
    def surface(self) -> str:
        return "".join(t.surface for t in self.tokens)

    @property
    def reading(self) -> str:
        return "".join(t.reading for t in self.tokens)

    @property
    def lemma(self) -> str:
        return self.head.lemma

    @property
    def from_game(self) -> bool:
        """Read as the game's furigana says, not as the dictionary guesses."""
        return any(t.from_game for t in self.tokens)

    @property
    def lemma_reading(self) -> str:
        return self.head.lemma_reading

    @property
    def pos(self) -> str:
        return self.head.pos

    @property
    def is_punctuation(self) -> bool:
        return self.head.pos in _PUNCT_POS

    @property
    def is_content(self) -> bool:
        """Words worth looking up / levelling (not particles or punctuation)."""
        return self.head.pos not in _PUNCT_POS | {"助詞"}

    @property
    def is_particle(self) -> bool:
        return self.head.pos == "助詞"

    @property
    def explained(self) -> bool:
        """Has a card: a word, or a particle (told what it does, never studied or counted)."""
        return self.is_content or self.is_particle


def _attaches(prev: Token, tok: Token) -> bool:
    """Should ``tok`` be glued onto a word that currently ends with ``prev``?"""
    if tok.pos == "助詞" and tok.pos2 == "終助詞" and prev.pos == "助詞" and prev.pos2 in _FINAL_RUN:
        return True  # の+か, よ+ね, か+な: said together at the end of a sentence
    if tok.pos == "助動詞":
        return prev.pos in _INFLECTING or prev.pos == "接尾辞"
    if tok.pos == "接尾辞":
        return prev.pos in {"名詞", "動詞", "形容詞", "形状詞", "接尾辞"}
    if tok.pos == "助詞" and tok.pos2 == "接続助詞" and tok.surface in _CONJUNCTIVE_ATTACH:
        return prev.pos in _INFLECTING
    if tok.pos == "動詞" and tok.pos2 == "非自立可能" and tok.lemma in TE_DEPENDENT:
        # Helper verbs (〜ている, 〜てみる) are written in kana; 見る/行く in kanji after
        # て are usually a new main verb (売り切れていて見られなかった).
        return prev.surface in _TE_PARTICLES and not has_kanji(tok.surface)
    return False


def _notes(tokens: list[Token]) -> tuple[str, ...]:
    notes: list[str] = []
    for tok in tokens[1:]:
        note = suffix_note(tok.surface, to_hiragana(tok.reading)) if tok.pos == "接尾辞" else None
        note = note or note_for(tok.lemma) or note_for(tok.surface)
        if note and note not in notes:
            notes.append(note)
    return tuple(notes)


def group(tokens: list[Token]) -> list[Word]:
    groups: list[list[Token]] = []
    for tok in tokens:
        if groups and _attaches(groups[-1][-1], tok) and groups[-1][0].pos not in _PUNCT_POS:
            groups[-1] = [*groups[-1], tok]
        else:
            groups.append([tok])
    return [Word(tuple(g), _notes(g)) for g in groups]
