"""A katakana word UniDic doesn't know stays whole instead of showing the words hidden in it (issue #2)."""

import pytest

from kanjilens.names import candidates, mark
from kanjilens.text.words import group


@pytest.mark.parametrize("text, name", [
    ("平気よ！それよりセバスはどこ？", "セバス"),  # was セ + バス, "bus"
    ("それよりエゼロ！", "エゼロ"),  # was エ + ゼロ, "zero"
])
def test_a_name_cut_into_a_lone_letter_and_a_word_is_one_word(tokenizer, text, name):
    word = next(w for w in group(tokenizer.tokenize(text)) if w.surface.startswith(name[0]))
    assert (word.surface, word.lemma, word.pos) == (name, name, "名詞")
    assert word.reading == {"セバス": "せばす", "エゼロ": "えぜろ"}[name]


@pytest.mark.parametrize("text, surfaces", [
    ("ゲームセンター", ["ゲーム", "センター"]),  # two real words
    ("ア、イ", ["ア", "、", "イ"]),  # letters listed apart
    ("セ バス", ["セ", "バス"]),  # a space between them
    ("セ・バス", ["セ", "・", "バス"]),
    ("ロは", ["ロ", "は"]),
])
def test_other_katakana_is_cut_as_before(tokenizer, text, surfaces):
    assert [t.surface for t in tokenizer.tokenize(text)] == surfaces


def test_the_whole_name_can_be_marked_as_a_name(tokenizer):
    text = "それよりセバスはどこ？"
    assert candidates(text, tokenizer.tokenize(text), text.index("バ"))[0] == ("セバス", "せばす")


@pytest.mark.parametrize("text, surfaces", [
    ("セバスサン", ["セバス", "サン"]),  # an honorific stays apart
    ("セバスハウス", ["セバス", "ハウス"]),  # and so does the word after the name
])
def test_only_the_letter_and_the_word_after_it_are_joined(tokenizer, text, surfaces):
    assert [t.surface for t in tokenizer.tokenize(text)] == surfaces


def test_a_name_marked_before_its_honorific_still_counts(tokenizer):
    text = "セバスサン"
    assert [t.surface for t in mark(text, tokenizer.tokenize(text), {"セバス": "せばす"})] == ["セバス", "サン"]
