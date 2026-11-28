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
