"""The cards of the game panel: one per line of the game, and which of its words to offer to study."""

import pytest

from kanjilens.game_cards import (
    IMAGES_KEPT,
    MAX_CARDS,
    CardDeck,
    key_words,
    word_context,
)
from kanjilens.reader import Reader


@pytest.fixture
def reader(tokenizer, known, dictionary):
    return Reader(tokenizer, known, dictionary)


def test_cards_are_added_and_found():
    deck, first = CardDeck().add("お手紙です！")
    deck, second = deck.add("STARTをおしてね", manual=True)
    assert [c.text for c in deck.cards] == ["お手紙です！", "STARTをおしてね"] and first.id != second.id
    assert second.manual and not first.manual
    assert deck.find("STARTをおしてね") == second and deck.find("ない") is None
    assert deck.card(first.id) == first and deck.card(999) is None


def test_a_card_changes_without_changing_the_deck_it_came_from():
    deck, card = CardDeck().add("今日は")
    longer = deck.replace_text(card.id, "今日はいい天気")
    assert deck.cards[0].text == "今日は" and longer.cards[0].text == "今日はいい天気"
    assert longer.cards[0].id == card.id
    assert longer.remove(card.id).cards == () and deck.remove(12345) == deck


def test_the_deck_is_bounded_and_keeps_pictures_only_of_the_newest():
    deck = CardDeck()
    picture = b"jpeg"
    for n in range(MAX_CARDS + 3):
        deck, _ = deck.add(f"セリフ{n}", picture)
    assert len(deck.cards) == MAX_CARDS and deck.cards[-1].text == f"セリフ{MAX_CARDS + 2}"
    with_picture = [c for c in deck.cards if c.picture is not None]
    assert len(with_picture) == IMAGES_KEPT and with_picture[0] is deck.cards[-IMAGES_KEPT]


def test_key_words_are_the_hardest_not_known_yet(reader, known):
    analysis = reader.analyze("私は図書館で本を読んで、勉強した。")
    known.add_word("本")
    words = key_words(analysis, known.is_word_known, lambda lemma: lemma == "勉強")
    lemmas = [analysis.words[i].word.lemma for i in words]
    assert "本" not in lemmas and "勉強" not in lemmas and len(lemmas) <= 3
    levels = [analysis.words[i].jlpt or 0 for i in words]
    assert levels == sorted(levels, key=lambda level: level or 9)  # N1 first, words without a level last


def test_key_words_skip_names_and_repeats(reader):
    analysis = reader.analyze("田中さんは田中の猫を見た。猫が好き。")
    lemmas = [analysis.words[i].word.lemma for i in key_words(analysis, lambda lemma: False, lambda lemma: False, limit=9)]
    assert "田中" not in lemmas and lemmas.count("猫") == 1


def test_the_sentence_a_word_is_in(reader):
    analysis = reader.analyze("映画を見た。日本に行きたい。")
    index = next(i for i, aw in enumerate(analysis.words) if aw.word.lemma == "行く")
    assert word_context(analysis, index) == ("日本に行きたい。", 3)


def test_key_words_are_japanese_words_to_learn(reader):
    analysis = reader.analyze("おてがみです！STARTをおしてね")
    lemmas = [analysis.words[i].word.lemma for i in key_words(analysis, lambda lemma: False, lambda lemma: False, limit=9)]
    assert "START" not in lemmas and "です" not in lemmas and "お" not in lemmas
    assert "押す" in lemmas or "おす" in lemmas
