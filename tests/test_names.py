"""Names of people are told apart from the words that sound like them."""

import pytest

from kanjilens.dictionary.lookup import Entry, Sense
from kanjilens.reader import Reader
from kanjilens.text.chars import to_romaji
from kanjilens.ui import detail_html


def entry(kanji, readings, gloss, common=True, misc=()):
    return Entry(1, tuple(kanji), tuple(readings), (Sense(("noun (common)",), (gloss,), misc),), common)


class FakeDictionary:
    WORDS = {"あゆみ": entry(["歩み"], ["あゆみ"], "walking"), "仲間": entry(["仲間"], ["なかま"], "companion"),
             "東京": entry(["東京"], ["とうきょう"], "Tokyo")}

    def lookup(self, text, reading=None, limit=5):
        return [self.WORDS[text]] if text in self.WORDS else []

    def jlpt_level(self, lemma, reading=None):
        return None


@pytest.fixture
def reader(tokenizer, known):
    return Reader(tokenizer, known, FakeDictionary())


def detail(reader, text, surface):
    return next(reader.detail(aw.word) for aw in reader.annotate(text) if aw.word.surface.startswith(surface))


def test_given_name_comes_before_the_word_it_sounds_like(reader):
    found = detail(reader, "あゆみが言った。", "あゆみ")
    assert (found.name, found.name_kind) == ("Ayumi", "given name")
    html = detail_html.hover_html(found, False)
    assert html.index("Ayumi") < html.index("As an ordinary word") < html.index("walking")
    assert "Ayumi" in detail_html.word_html(found, False, set())
    assert "Ayumi (given name)" in detail_html.sentence_html(reader.analyze("あゆみが言った。"), [found])


def test_everyday_word_is_not_a_name(reader):
    found = detail(reader, "助手仲間あゆみは来た。", "仲間")
    assert found.word.head.name_kind == "surname" and found.name == ""
    assert "As an ordinary word" not in detail_html.hover_html(found, False)


def test_word_that_is_no_name_at_all(reader):
    assert detail(reader, "日々の歩みを続ける。", "歩み").name == ""


def test_name_that_is_not_in_the_dictionary(reader):
    found = detail(reader, "綾城家の財産", "綾城")
    html = detail_html.hover_html(found, False)
    assert found.name == "Ayashiro" and "No dictionary entry" not in html and "As an ordinary word" not in html


def test_names_go_to_the_translator_as_they_are_read(reader):
    assert reader.names_spelled_out("綾城キクさんが亡くなった。") == "Ayashiro Kikuさんが亡くなった。"
    assert reader.names_spelled_out("田中さんと　綾城さん！") == "Tanakaさんと　Ayashiroさん！"


@pytest.mark.parametrize("text", ["助手仲間は来た。", "東京へ行った。", "猫　が\nいる。", "あゆみが言った。", ""])
def test_the_rest_of_the_text_is_left_alone(reader, text):
    assert reader.names_spelled_out(text) == text


def test_old_reading_of_a_surname(reader):
    assert detail(reader, "橘あゆみです。", "橘").word.reading == "たちばな"
    assert reader.names_spelled_out("橘あゆみです。") == "Tachibana Ayumiです。"


def test_without_a_dictionary(tokenizer, known):
    assert detail(Reader(tokenizer, known, None), "あゆみが言った。", "あゆみ").name == "Ayumi"


@pytest.mark.parametrize("kana, romaji", [("あゆみ", "Ayumi"), ("キク", "Kiku"), ("しんじ", "Shinji"), ("きょうこ", "Kyouko"), ("ぜんぞう", "Zenzou")])
def test_romaji(kana, romaji):
    assert to_romaji(kana) == romaji
