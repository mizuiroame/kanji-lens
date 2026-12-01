"""Character classification helpers for Japanese script."""

from __future__ import annotations

import jaconv

# 々 (repetition mark) and ヶ/ヵ (counter) are read like kanji, so they get furigana.
_KANJI_LIKE = {"々", "〆", "ヶ", "ヵ"}


def is_kanji(ch: str) -> bool:
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF  # CJK Unified Ideographs
        or 0x3400 <= code <= 0x4DBF  # Extension A
        or 0xF900 <= code <= 0xFAFF  # Compatibility Ideographs
        or 0x20000 <= code <= 0x2FA1F  # Extensions B+ and supplement
        or ch in _KANJI_LIKE
    )


def is_hiragana(ch: str) -> bool:
    return 0x3041 <= ord(ch) <= 0x309F


def is_katakana(ch: str) -> bool:
    return 0x30A0 <= ord(ch) <= 0x30FF or 0x31F0 <= ord(ch) <= 0x31FF


def is_kana(ch: str) -> bool:
    return (is_hiragana(ch) or is_katakana(ch)) and ch not in _KANJI_LIKE


def has_kanji(text: str) -> bool:
    return any(is_kanji(ch) for ch in text)


def kanji_in(text: str) -> list[str]:
    """Unique kanji in order of appearance (excluding kanji-like marks)."""
    seen: list[str] = []
    for ch in text:
        if is_kanji(ch) and ch not in _KANJI_LIKE and ch not in seen:
            seen.append(ch)
    return seen


def to_hiragana(text: str) -> str:
    return jaconv.kata2hira(text)


def to_romaji(kana: str) -> str:
    return jaconv.kana2alphabet(to_hiragana(kana)).capitalize()


def is_japanese(text: str) -> bool:
    return any(is_kanji(ch) or is_kana(ch) for ch in text)
