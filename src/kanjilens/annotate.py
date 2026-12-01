"""Decide where furigana is shown, honoring the user's known words/kanji."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Protocol

from .text.furigana import Segment, align
from .text.words import Word


class KnownLookup(Protocol):
    def is_word_known(self, lemma: str) -> bool: ...
    def is_kanji_known(self, kanji: str) -> bool: ...


@dataclass(frozen=True)
class AnnotatedWord:
    word: Word
    segments: tuple[Segment, ...]
    known: bool
    jlpt: int | None = None  # 5..1, None when not in the lists


def _hide_known_kanji(segment: Segment, known: KnownLookup) -> Segment:
    if segment.ruby is None:
        return segment
    kanji = [ch for ch in segment.text if ch not in "々ヶヵ〆"]
    if kanji and all(known.is_kanji_known(ch) for ch in kanji):
        return Segment(segment.text, None)
    return segment


def annotate_word(word: Word, known: KnownLookup, jlpt: int | None = None) -> AnnotatedWord:
    is_known = word.is_content and known.is_word_known(word.lemma)
    segments: list[Segment] = []
    for tok in word.tokens:
        for seg in align(tok.surface, tok.reading):
            if is_known:
                segments.append(Segment(seg.text, None))
            else:
                segments.append(_hide_known_kanji(seg, known))
    return AnnotatedWord(word=word, segments=tuple(_merge_plain(segments)), known=is_known, jlpt=jlpt)


def _merge_plain(segments: list[Segment]) -> list[Segment]:
    """Join adjacent ruby-less segments so rendering produces fewer pieces."""
    merged: list[Segment] = []
    for seg in segments:
        if merged and seg.ruby is None and merged[-1].ruby is None:
            merged[-1] = Segment(merged[-1].text + seg.text, None)
        else:
            merged.append(seg)
    return merged


def without_ruby(aw: AnnotatedWord) -> AnnotatedWord:
    return replace(aw, segments=tuple(_merge_plain([Segment(s.text, None) for s in aw.segments])))


def to_ruby_html(words: list[AnnotatedWord]) -> str:
    """HTML with <ruby> tags; handy for export and debugging."""
    from html import escape

    parts: list[str] = []
    for aw in words:
        for seg in aw.segments:
            if seg.ruby:
                parts.append(f"<ruby>{escape(seg.text)}<rt>{escape(seg.ruby)}</rt></ruby>")
            else:
                parts.append(escape(seg.text))
    return "".join(parts)


def to_bracket_text(words: list[AnnotatedWord]) -> str:
    """Plain-text furigana: 食[た]べる. Used by the CLI."""
    return "".join(
        f"{seg.text}[{seg.ruby}]" if seg.ruby else seg.text for aw in words for seg in aw.segments
    )


def word_spans(text: str, words: list[AnnotatedWord]) -> list[tuple[int, int]]:
    """[start, end) of each word in ``text``.

    The tokenizer drops whitespace (incl. full-width spaces), so surfaces are
    located sequentially instead of assuming they concatenate back to ``text``.
    """
    spans: list[tuple[int, int]] = []
    pos = 0
    for aw in words:
        surface = aw.word.surface
        found = text.find(surface, pos)
        start = found if found >= 0 else pos
        end = start + len(surface)
        spans.append((start, end))
        pos = end
    return spans


def word_at(spans: list[tuple[int, int]], offset: int) -> int | None:
    return next((i for i, (a, b) in enumerate(spans) if a <= offset < b), None)
