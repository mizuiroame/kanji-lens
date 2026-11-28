import pytest

from kanjilens.text.chars import has_kanji, is_kanji, kanji_in, to_hiragana
from kanjilens.text.furigana import Segment, align


@pytest.mark.parametrize(
    "surface, reading, expected",
    [
        ("食べる", "たべる", [Segment("食", "た"), Segment("べる", None)]),
        ("映画", "えいが", [Segment("映画", "えいが")]),
        ("お茶", "おちゃ", [Segment("お", None), Segment("茶", "ちゃ")]),
        ("取り扱い", "とりあつかい", [Segment("取", "と"), Segment("り", None), Segment("扱", "あつか"), Segment("い", None)]),
        ("時々", "トキドキ", [Segment("時々", "ときどき")]),
        ("ゲーム", "げーむ", [Segment("ゲーム", None)]),
        ("見", "ミ", [Segment("見", "み")]),
    ],
)
def test_align_puts_ruby_only_on_kanji(surface, reading, expected):
    assert align(surface, reading) == expected


def test_align_falls_back_to_whole_word_when_reading_does_not_match():
    assert align("今日は", "きょうわ") == [Segment("今日は", "きょうわ")]


def test_align_without_reading_returns_plain_text():
    assert align("漢字", "") == [Segment("漢字", None)]


def test_align_empty_surface():
    assert align("", "") == []


def test_char_helpers():
    assert is_kanji("漢") and is_kanji("々") and not is_kanji("か")
    assert has_kanji("ひらがな漢") and not has_kanji("カタカナ")
    assert kanji_in("時々日本日") == ["時", "日", "本"]
    assert to_hiragana("カタカナ") == "かたかな"
