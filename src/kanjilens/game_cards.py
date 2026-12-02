"""The cards of the game panel: one per line read from the game, kept for the session.

Pure data: the deck never changes in place, each operation gives a new one."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from .annotate import word_spans
from .reader import SentenceAnalysis
from .scene.layout import sentence_span
from .text.chars import is_japanese

MAX_CARDS = 200
IMAGES_KEPT = 30  # the game picture of the newest cards, for "+ word"
KEY_WORDS = 3
NO_LEVEL = 9  # sorts words without a JLPT level after N5
STUDY_POS = frozenset({"名詞", "動詞", "形容詞", "形状詞", "副詞"})  # not です, お-, これ...


@dataclass(frozen=True)
class LineCard:
    id: int
    text: str
    picture: bytes | None = None  # the game when the line was read (JPEG)
    manual: bool = False  # made by Translate, not by following the game


@dataclass(frozen=True)
class CardDeck:
    cards: tuple[LineCard, ...] = ()
    next_id: int = 1

    def add(self, text: str, picture: bytes | None = None, manual: bool = False) -> tuple[CardDeck, LineCard]:
        card = LineCard(self.next_id, text, picture, manual)
        cards = (*self.cards, card)[-MAX_CARDS:]
        old = len(cards) - IMAGES_KEPT
        cards = tuple(replace(c, picture=None) if i < old and c.picture is not None else c for i, c in enumerate(cards))
        return CardDeck(cards, self.next_id + 1), card

    def card(self, card_id: int) -> LineCard | None:
        return next((c for c in self.cards if c.id == card_id), None)

    def find(self, text: str) -> LineCard | None:
        """The newest card with this text."""
        return next((c for c in reversed(self.cards) if c.text == text), None)

    def replace_text(self, card_id: int, text: str) -> CardDeck:
        return replace(self, cards=tuple(replace(c, text=text) if c.id == card_id else c for c in self.cards))

    def remove(self, card_id: int) -> CardDeck:
        if self.card(card_id) is None:
            return self
        return replace(self, cards=tuple(c for c in self.cards if c.id != card_id))


def key_words(analysis: SentenceAnalysis, is_known: Callable[[str], bool], is_studied: Callable[[str], bool],
              limit: int = KEY_WORDS) -> list[int]:
    """Indexes of the words worth a "+ word" button: not known, not studied, not names; the hardest first."""
    seen: set[str] = set()
    found = []
    for index, aw in enumerate(analysis.words):
        word = aw.word
        lemma = word.lemma
        if (word.head.pos not in STUDY_POS or word.head.name_kind or lemma in seen or not is_japanese(lemma)
                or is_known(lemma) or is_studied(lemma)):
            continue
        seen.add(lemma)
        found.append(index)
    found.sort(key=lambda i: (analysis.words[i].jlpt or NO_LEVEL, i))
    return found[:limit]


def word_context(analysis: SentenceAnalysis, index: int) -> tuple[str, int]:
    """The sentence the word is in, and where the word starts in it."""
    start = word_spans(analysis.text, list(analysis.words))[index][0]
    s0, s1 = sentence_span(analysis.text, start)
    return analysis.text[s0:s1], start - s0
