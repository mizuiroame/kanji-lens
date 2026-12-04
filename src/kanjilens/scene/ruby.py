"""The game's own furigana over the kanji it belongs to: (kanji, reading) pairs for the reader to learn.

Only a furigana over one unbroken run of kanji counts: over 海上の崖 it can't be told which part is whose."""

from __future__ import annotations

from collections.abc import Sequence

from ..text.chars import is_kana, is_kanji, to_hiragana
from .detect import RUBY_MAX_GAP, Box, _overlap
from .layout import TextLine

AFTER = 5  # characters after the kanji given with them: their okurigana tells 生きる from 生まれる
EDGE = 0.3  # a character belongs to the furigana when its centre is under it, give or take this * its width
_SEPARATORS = set("・･.．,，、。 　「」『』（）()")


def kana_of(text: str) -> str | None:
    """The reading in a furigana's text: kana only (the reader sometimes puts dots between its syllables)."""
    kana = to_hiragana("".join(ch for ch in text if ch not in _SEPARATORS))
    return kana if kana and all(map(is_kana, kana)) else None


def _base(ruby: Box, lines: Sequence[TextLine]) -> TextLine | None:
    """The line it sits on: right below it, under the same stretch of screen."""
    for line in lines:
        box = line.box
        if box.vertical or box.height <= ruby.height:
            continue
        gap = box.y0 - ruby.y1
        if -ruby.height <= gap <= box.height * RUBY_MAX_GAP and _overlap(ruby.x0, ruby.x1, box.x0, box.x1) > 0:
            return line
    return None


def _covered(line: TextLine, ruby: Box) -> tuple[int, int] | None:
    """Where the kanji under the furigana are in the line, if they are one unbroken run of kanji."""
    under = []
    for i in range(len(line.text)):
        span = line.char_span_box(i, i + 1)
        centre, width = (span.x0 + span.x1) / 2, span.x1 - span.x0
        if ruby.x0 - EDGE * width <= centre <= ruby.x1 + EDGE * width:
            under.append(i)
    if not under or under != list(range(under[0], under[-1] + 1)):
        return None
    start, end = under[0], under[-1] + 1
    return (start, end) if all(map(is_kanji, line.text[start:end])) else None


def readings_over(lines: Sequence[TextLine],
                  rubies: Sequence[tuple[Box, str]]) -> tuple[tuple[str, str, str], ...]:
    """(kanji, reading, the characters after them) for each furigana that fits."""
    found = []
    for box, text in rubies:
        line, kana = _base(box, lines), kana_of(text)
        span = _covered(line, box) if line is not None and kana else None
        if span is None:
            continue
        surface, after = line.text[span[0]:span[1]], line.text[span[1]:span[1] + AFTER]
        if len(surface) <= len(kana) <= 4 * len(surface):
            found.append((surface, kana, after))
    return tuple(dict.fromkeys(found))
