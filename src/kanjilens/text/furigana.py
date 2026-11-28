"""Align a word's reading to its surface so furigana sits only over kanji.

Example: ``align("食べる", "たべる")`` -> ``[Segment("食", "た"), Segment("べる", None)]``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .chars import has_kanji, is_kanji, to_hiragana


@dataclass(frozen=True)
class Segment:
    text: str
    ruby: str | None  # reading in hiragana, None for kana/punctuation


def _runs(surface: str) -> list[tuple[str, bool]]:
    """Split surface into alternating (text, is_kanji_run) chunks."""
    runs: list[tuple[str, bool]] = []
    for ch in surface:
        kanji = is_kanji(ch)
        if runs and runs[-1][1] == kanji:
            runs[-1] = (runs[-1][0] + ch, kanji)
        else:
            runs.append((ch, kanji))
    return runs


def align(surface: str, reading: str) -> list[Segment]:
    """Return segments of ``surface`` with hiragana ruby on kanji runs only.

    Falls back to a single ruby over the whole word when the reading cannot be
    matched (e.g. irregular readings or a tokenizer that returned no reading).
    """
    if not surface:
        return []
    if not has_kanji(surface):
        return [Segment(surface, None)]
    hira_reading = to_hiragana(reading or "")
    if not hira_reading:
        return [Segment(surface, None)]

    runs = _runs(surface)
    pattern = "".join(
        "(.+?)" if kanji else f"({re.escape(to_hiragana(text))})" for text, kanji in runs
    )
    match = re.fullmatch(pattern, hira_reading)
    if match is None:
        return [Segment(surface, hira_reading)]

    segments: list[Segment] = []
    for (text, kanji), group in zip(runs, match.groups(), strict=True):
        segments.append(Segment(text, group if kanji else None))
    return segments
