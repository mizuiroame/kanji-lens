"""Short grammar notes for a sentence, from a table of rules over UniDic tokens (see grammar_rules).

A note only ever says what its rule says: no rule matched, no note."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from .tokenizer import Token, token_spans

Kind = Literal["pattern", "conjugation", "ending", "particle"]
PRIORITY: dict[str, int] = {"pattern": 40, "conjugation": 30, "ending": 20, "particle": 10}
DEFAULT_LIMIT = 3


@dataclass(frozen=True)
class Spec:
    """Matches one token; a field left empty matches anything."""

    surface: frozenset[str] = frozenset()
    lemma: frozenset[str] = frozenset()
    pos: str = ""
    pos2: str = ""
    form: str = ""  # the beginning of the conjugation form: 連用形, 仮定形…
    ctype: str = ""  # the conjugation type: 助動詞-タ (た, and だ after ん)…
    optional: bool = False

    def matches(self, token: Token) -> bool:
        return ((not self.surface or token.surface in self.surface)
                and (not self.lemma or token.lemma in self.lemma)
                and (not self.pos or token.pos == self.pos)
                and (not self.pos2 or token.pos2 == self.pos2)
                and (not self.form or token.conj_form.startswith(self.form))
                and (not self.ctype or token.conj_type == self.ctype))


@dataclass(frozen=True)
class Rule:
    id: str
    kind: Kind
    label: str  # what it is about: を, 〜て, 〜なければならない
    note: str  # what it means, in a few English words
    pattern: tuple[Spec, ...]
    focus: tuple[int, int] | None = None  # the parts of the pattern the note is about; None = all of it
    priority: int | None = None  # None = that of its kind
    examples: tuple[tuple[str, str], ...] = ()  # (sentence, the part the note is about)
    counter_examples: tuple[str, ...] = ()  # sentences where it must not be said

    @property
    def rank(self) -> int:
        return PRIORITY[self.kind] if self.priority is None else self.priority


@dataclass(frozen=True)
class GrammarNote:
    rule_id: str
    label: str
    note: str
    start: int  # where it is in the text
    end: int


def _match(specs: Sequence[Spec], tokens: Sequence[Token], i: int) -> list[int | None] | None:
    """The token of each part of the pattern from ``i`` (None for an optional part left out), or None."""
    if not specs:
        return []
    spec, rest = specs[0], specs[1:]
    if i < len(tokens) and spec.matches(tokens[i]):
        tail = _match(rest, tokens, i + 1)
        if tail is not None:
            return [i, *tail]
    if spec.optional:
        tail = _match(rest, tokens, i)
        if tail is not None:
            return [None, *tail]
    return None


@dataclass(frozen=True)
class _Hit:
    rule: Rule
    first: int  # tokens the note is about
    last: int


def _hits(rules: Sequence[Rule], tokens: Sequence[Token]) -> list[_Hit]:
    hits = []
    for rule in rules:
        a, b = rule.focus or (0, len(rule.pattern))
        for i in range(len(tokens)):
            matched = _match(rule.pattern, tokens, i)
            if matched is None:
                continue
            focus = [t for t in matched[a:b] if t is not None]
            if focus:
                hits.append(_Hit(rule, focus[0], focus[-1]))
    return hits


def notes_for(tokens: Sequence[Token], text: str, rules: Sequence[Rule] | None = None,
              limit: int | None = DEFAULT_LIMIT) -> tuple[GrammarNote, ...]:
    """The most useful notes first: patterns, then conjugations, sentence endings, particles."""
    if rules is None:
        from .grammar_rules import RULES

        rules = RULES
    # A higher rule, or a longer match, takes its tokens: てはいけない says more than て and は.
    ranked = sorted(_hits(rules, tokens), key=lambda h: (-h.rule.rank, h.first - h.last, h.first))
    taken: set[int] = set()
    said: set[str] = set()
    kept: list[_Hit] = []
    for hit in ranked:
        span = set(range(hit.first, hit.last + 1))
        if hit.rule.id in said or span & taken:
            continue
        kept.append(hit)
        taken |= span
        said.add(hit.rule.id)
    kept.sort(key=lambda h: (-h.rule.rank, h.first))
    spans = token_spans(text, tokens)
    notes = tuple(GrammarNote(h.rule.id, h.rule.label, h.rule.note, spans[h.first][0], spans[h.last][1]) for h in kept)
    return notes if limit is None else notes[:limit]
