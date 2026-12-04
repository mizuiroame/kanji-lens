from kanjilens.annotate import to_bracket_text
from kanjilens.reader import Reader


def test_analyze_full_sentence(tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    result = reader.analyze("日本に行きたい。")
    assert to_bracket_text(list(result.words)) == "日本[にほん]に行[い]きたい。"
    levels = {aw.word.surface: aw.jlpt for aw in result.content_words}
    assert levels["行きたい"] == 5
    assert result.jlpt_counts == {"N5": 1, "?": 1}


def test_detail_includes_dictionary_and_grammar(tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    word = next(aw.word for aw in reader.annotate("行きました") if aw.word.is_content)
    detail = reader.detail(word)
    assert detail.entries[0].headword == "行く"
    assert detail.jlpt == 5
    assert "polite (-masu)" in detail.grammar


def test_works_without_dictionary(tokenizer, known):
    reader = Reader(tokenizer, known, None)
    result = reader.analyze("映画")
    assert not reader.has_dictionary
    assert result.words[0].jlpt is None
    assert reader.detail(result.words[0].word).entries == ()


def test_a_word_with_an_honorific_suffix_is_looked_up_whole(tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    for text in ("おじさま", "叔父様"):
        word = reader.annotate(text)[0].word
        detail = reader.detail(word)
        assert detail.entries[0].senses[0].glosses == ("uncle (honorific)",), text
        assert any("-sama" in note for note in detail.grammar), text


def test_without_a_whole_entry_the_word_and_its_suffix_are_told(tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    word = reader.annotate("叔父さん")[0].word
    detail = reader.detail(word)
    assert detail.entries[0].senses[0].glosses == ("uncle",)
    assert any("-san" in note for note in detail.grammar)


def test_a_whole_entry_read_another_way_is_not_taken(tokenizer, known, dictionary, monkeypatch):
    reader = Reader(tokenizer, known, dictionary)
    word = reader.annotate("叔父様")[0].word
    monkeypatch.setattr(type(word), "reading", property(lambda w: "しゅくふよう"))  # not おじさま
    assert reader.detail(word).entries[0].senses[0].glosses == ("uncle",)


def test_a_kana_word_starting_with_o_is_not_split_into_a_prefix(tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    words = reader.annotate("おやおや、どうしたのか。")
    assert words[0].word.surface == "おやおや" and words[0].word.lemma == "おやおや"
    assert reader.detail(words[0].word).entries[0].senses[0].glosses == ("oh my!",)


def test_a_prefix_before_a_word_the_dictionary_lacks_stays_apart(tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    assert [aw.word.surface for aw in reader.annotate("おかしを食べる")][:2] == ["お", "かし"]  # no おかし here


def test_a_particle_is_explained(tokenizer, known, dictionary):
    reader = Reader(tokenizer, known, dictionary)
    words = reader.annotate("行くのか？")
    particle = next(aw.word for aw in words if aw.word.surface == "のか")
    assert particle.explained and not particle.is_content
    assert any("explanation" in note for note in reader.detail(particle).grammar)
    topic = next(aw.word for aw in reader.annotate("私は行く") if aw.word.surface == "は")
    assert any("topic" in note for note in reader.detail(topic).grammar)
