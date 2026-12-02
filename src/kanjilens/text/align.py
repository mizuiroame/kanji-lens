"""Which English words of a machine translation a Japanese word became, when that can be told.

The dictionary meanings of the word are looked for in the translation: the whole meaning
first ("on the sea"), in the order of the senses, then its single words ("clue" of "clue to
a mystery"). Plurals and verb forms are found too, with the common irregular ones; a
translation that says it another way finds nothing, and nothing is marked.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from functools import lru_cache
from html import escape

_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]|\{[^}]*\}")
_LEADING = re.compile(r"^(?:to|a|an|the)\s+", re.IGNORECASE)
MIN_WORD_CHARS = 3  # a single word taken from a longer meaning
SMALL_WORDS = frozenset(["a", "an", "the", "to", "be", "of", "in", "on", "at", "for", "with", "and", "or", "by", "from", "as", "it", "its", "one", "someone", "something", "oneself", "one's", "someone's", "etc", "is", "are", "do", "does", "have", "has", "make", "get", "go", "come", "up", "out", "off", "into", "over", "not", "no"])
FILLER = frozenset(["a", "an", "the", "to", "of", "in", "on", "at", "for", "with", "and", "or", "by", "from", "as", "it", "one", "someone", "something", "oneself", "etc"])
IRREGULAR = {
    "be": ("is", "are", "was", "were", "been"), "begin": ("began", "begun"), "break": ("broke", "broken"),
    "bring": ("brought",), "buy": ("bought",), "catch": ("caught",), "choose": ("chose", "chosen"),
    "come": ("came",), "do": ("did", "done"), "drink": ("drank", "drunk"), "eat": ("ate", "eaten"),
    "fall": ("fell", "fallen"), "feel": ("felt",), "fight": ("fought",), "find": ("found",),
    "fly": ("flew", "flown"), "forget": ("forgot", "forgotten"), "get": ("got", "gotten"),
    "give": ("gave", "given"), "go": ("went", "gone"), "have": ("had", "has"), "hear": ("heard",),
    "hide": ("hid", "hidden"), "hold": ("held",), "keep": ("kept",), "know": ("knew", "known"),
    "leave": ("left",), "lose": ("lost",), "make": ("made",), "mean": ("meant",), "meet": ("met",),
    "pay": ("paid",), "run": ("ran",), "say": ("said",), "see": ("saw", "seen"), "sell": ("sold",),
    "send": ("sent",), "sit": ("sat",), "sleep": ("slept",), "speak": ("spoke", "spoken"),
    "stand": ("stood",), "take": ("took", "taken"), "teach": ("taught",), "tell": ("told",),
    "think": ("thought",), "understand": ("understood",), "wake": ("woke", "woken"), "win": ("won",),
    "write": ("wrote", "written"), "child": ("children",), "man": ("men",), "woman": ("women",),
    "person": ("people",),
}
_VOWELS = "aeiou"


def _forms(word: str) -> list[str]:
    """The ways an English word shows up in a sentence, the longest first."""
    forms = {word, word + "s", word + "es", word + "ed", word + "ing", word + "'s"}
    if word.endswith("e"):
        forms |= {word + "d", word[:-1] + "ing"}
    if word.endswith("y") and len(word) > 2 and word[-2] not in _VOWELS:
        forms |= {word[:-1] + "ies", word[:-1] + "ied"}
    if len(word) >= 3 and word[-1] not in _VOWELS + "wxy" and word[-2] in _VOWELS and word[-3] not in _VOWELS:
        forms |= {word + word[-1] + "ed", word + word[-1] + "ing"}  # stop -> stopped
    forms |= set(IRREGULAR.get(word, ()))
    return sorted(forms, key=len, reverse=True)


def _phrases(gloss: str) -> list[str]:
    """The meanings in one gloss, without notes in brackets, "to" or an article in front."""
    found = []
    for part in re.split(r"[;,/]", _BRACKETS.sub(" ", gloss)):
        phrase = _LEADING.sub("", " ".join(part.lower().split()))
        if phrase and not all(word in FILLER for word in phrase.split()):  # "to go" is go, "to a" nothing
            found.append(phrase)
    return found


@lru_cache(maxsize=4096)
def _pattern(phrase: str) -> re.Pattern[str]:
    *head, last = phrase.split()
    words = [re.escape(word) for word in head] + ["(?:" + "|".join(map(re.escape, _forms(last))) + ")"]
    return re.compile(r"(?<![\w'])" + r"\s+".join(words) + r"(?![\w'])", re.IGNORECASE)


def _candidates(glosses: Iterable[str]) -> list[str]:
    phrases = [phrase for gloss in glosses for phrase in _phrases(gloss)]
    words = [word for phrase in phrases if " " in phrase for word in phrase.split()
             if word not in SMALL_WORDS and len(word) >= MIN_WORD_CHARS]
    return list(dict.fromkeys(phrases + words))


def find_meaning(translation: str, glosses: Iterable[str]) -> tuple[int, int] | None:
    """Where the first meaning of the word that is in the translation is, as [start, end)."""
    if not translation:
        return None
    for phrase in _candidates(glosses):
        match = _pattern(phrase).search(translation)
        if match:
            return match.span()
    return None


def meaning_span_in(parts: Sequence[str], index: int, glosses: Iterable[str]) -> tuple[int, int] | None:
    """In the translations of the sentences of a text, joined by spaces: only that of sentence ``index``."""
    if not 0 <= index < len(parts):
        return None
    span = find_meaning(parts[index], glosses)
    if span is None:
        return None
    offset = sum(len(part) + 1 for part in parts[:index])
    return span[0] + offset, span[1] + offset


def highlighted_html(text: str, span: tuple[int, int] | None, color: str) -> str:
    """The text as rich text, with the span marked."""
    if span is None:
        return escape(text)
    start, end = span
    marked = escape(text[start:end])
    return (escape(text[:start]) + f'<span style="color:{color}; font-weight:600; text-decoration:underline;">'
            + marked + "</span>" + escape(text[end:]))


def glosses_of(entries: Iterable[object]) -> tuple[str, ...]:
    """The English meanings of dictionary entries, the first sense first."""
    return tuple(gloss for entry in entries for sense in getattr(entry, "senses", ())
                 for gloss in getattr(sense, "glosses", ()))
