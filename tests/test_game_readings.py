"""Readings the game itself gives in its furigana: they win over the dictionary's guess."""

from dataclasses import replace

from kanjilens.reader import Reader
from kanjilens.scene.detect import Box
from kanjilens.text.game_readings import apply

from .test_hover import qapp, window  # noqa: F401 (fixtures)


def _read(tokenizer, text, readings):
    return [(t.surface, t.reading, t.lemma_reading, t.from_game) for t in apply(text, tokenizer.tokenize(text), readings)]


def test_a_word_takes_the_reading_the_game_gives_it(tokenizer):
    tokens = _read(tokenizer, "海上の崖", {"海上": "うなかみ"})
    assert tokens[0] == ("海上", "うなかみ", "うなかみ", True)
    assert tokens[2][3] is False  # 崖: the dictionary's


def test_furigana_over_several_words_makes_them_one(tokenizer):
    tokens = apply("明神村へ", tokenizer.tokenize("明神村へ"), {"明神村": "みょうじんむら"})
    assert (tokens[0].surface, tokens[0].reading, tokens[0].pos) == ("明神村", "みょうじんむら", "名詞")
    assert tokens[0].lemma == "明神村" and tokens[0].from_game


def test_furigana_over_the_kanji_of_a_verb_keeps_its_ending(tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    assert reader.learn_readings([("行", "ゆ", "く道")])  # seen over 行 in 行く道
    words = [aw.word for aw in reader.annotate("旅に行きます。行う")]
    assert (words[2].surface, words[2].reading, words[2].from_game) == ("行きます", "ゆきます", True)  # 行く, as seen
    assert not words[-1].from_game  # 行う is another word: the game didn't say how to read it


def test_furigana_over_several_words_joins_nouns_only(tokenizer):
    assert not any(t.from_game for t in apply("見て行く", tokenizer.tokenize("見て行く"), {"見て行": "みてゆ"}))


def test_a_name_you_marked_is_never_swallowed(tokenizer):
    from kanjilens.text.tokenizer import MARKED_NAME, Token

    tokens = tokenizer.tokenize("明神村へ")
    tokens[1] = Token("村", "むら", "村", "むら", "名詞", "固有名詞", name_kind=MARKED_NAME)
    assert not apply("明神村へ", tokens, {"明神村": "みょうじんむら"})[0].from_game


def test_a_reading_that_differs_only_by_its_dakuten_was_misread(tokenizer):
    # small furigana loses its dakuten: おとす over 訪 is おとず read badly, not the game's own reading
    assert not any(t[3] for t in _read(tokenizer, "ここを訪れた", {"訪": "おとす"}))
    assert not any(t[3] for t in _read(tokenizer, "崖の上", {"崖": "かけ"}))
    assert _read(tokenizer, "崖の上", {"崖": "がけ"})[0][3]  # the same reading: confirmed, it does no harm


def test_only_whole_words_or_their_kanji_take_it(tokenizer):
    assert not any(t[3] for t in _read(tokenizer, "海上の崖", {"海": "うみ"}))  # 海 in 海上 is half a word
    assert not any(t[3] for t in _read(tokenizer, "東海上空", {"海上": "うなかみ"}))


def test_the_reader_remembers_them_for_the_rest_of_the_game(tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    assert reader.learn_readings([("海上", "ウナカミ")])  # new: katakana from the reader is turned to hiragana
    assert not reader.learn_readings([("海上", "うなかみ")])  # already known
    word = reader.annotate("海上へ行く")[0].word
    assert (word.surface, word.reading, word.from_game) == ("海上", "うなかみ", True)


def test_what_isnt_furigana_is_not_learned(tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    assert not reader.learn_readings([("海上", "sea"), ("うみ", "うみ"), ("", "うみ"), ("海上", "")])
    assert reader.game_readings == {}


def test_the_card_says_the_reading_is_the_games(tokenizer, known, dictionary):
    from kanjilens.ui.detail_html import hover_html, word_html

    reader = Reader(tokenizer, known, dictionary)
    reader.learn_readings([("日本", "ひもと")])
    detail = reader.detail(reader.annotate("日本へ行く")[0].word)
    assert detail.entries[0].readings[0] == "ひもと"  # the game's reading ranks the entry that has it first
    for html in (word_html(detail, False, set()), hover_html(detail, False)):
        assert "ひもと" in html and "as the game reads it" in html
    plain = Reader(tokenizer, known, dictionary).detail(Reader(tokenizer, known, dictionary).annotate("日本")[0].word)
    assert "as the game reads it" not in hover_html(plain, False)


def test_hover_teaches_the_reader_the_games_furigana(window):  # noqa: F811
    from PySide6.QtCore import QRect

    from kanjilens.scene.layout import Scene, TextLine

    scene = Scene.from_lines([TextLine(Box(100, 100, 700, 150), "日本へ行く")])
    window.hover._words(scene.paragraphs[0])  # annotated before the furigana was seen
    window.hover._on_scene(replace(scene, readings=(("日本", "ひもと"),)), QRect(200, 100, 800, 400), 1.0)
    assert window.ctx.reader.game_readings == {"日本": "ひもと"}
    word = window.hover._words(scene.paragraphs[0])[0].word
    assert word.reading == "ひもと"  # annotated again with it
