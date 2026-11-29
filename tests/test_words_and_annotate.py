from kanjilens.annotate import annotate_word, to_bracket_text, to_ruby_html
from kanjilens.text.furigana import Segment
from kanjilens.text.words import group


def surfaces(words):
    return [w.surface for w in words]


def test_group_glues_conjugations(tokenizer):
    words = group(tokenizer.tokenize("食べられなかった。"))
    assert surfaces(words) == ["食べられなかった", "。"]
    eat = words[0]
    assert eat.lemma == "食べる"
    assert "negative (-nai)" in eat.grammar and "past / completed (-ta)" in eat.grammar


def test_group_keeps_particles_separate(tokenizer):
    words = group(tokenizer.tokenize("友達と映画を見に行きました"))
    assert surfaces(words) == ["友達", "と", "映画", "を", "見", "に", "行きました"]
    assert [w.is_content for w in words] == [True, False, True, False, True, False, True]


def test_group_te_iru(tokenizer):
    words = group(tokenizer.tokenize("本を読んでいる"))
    assert surfaces(words)[-1] == "読んでいる"
    assert any("te-form" in g for g in words[-1].grammar)


def test_kanji_verb_after_te_starts_a_new_word(tokenizer):
    words = group(tokenizer.tokenize("売り切れていて見られなかった"))
    assert surfaces(words) == ["売り切れていて", "見られなかった"]
    assert group(tokenizer.tokenize("食べてみる"))[0].surface == "食べてみる"


def test_annotate_unknown_word_gets_ruby(tokenizer, known):
    word = group(tokenizer.tokenize("食べる"))[0]
    aw = annotate_word(word, known)
    assert aw.segments == (Segment("食", "た"), Segment("べる", None))
    assert not aw.known


def test_known_word_hides_all_ruby_in_any_conjugation(tokenizer, known):
    known.add_word("食べる")
    word = group(tokenizer.tokenize("食べなかった"))[0]
    aw = annotate_word(word, known)
    assert aw.known
    assert all(seg.ruby is None for seg in aw.segments)
    assert aw.segments == (Segment("食べなかった", None),)


def test_known_kanji_hides_ruby_only_where_all_kanji_known(tokenizer, known):
    known.add_kanji("日")
    words = [annotate_word(w, known) for w in group(tokenizer.tokenize("日曜日"))]
    assert to_bracket_text(words) == "日曜[にちよう]日"  # 曜 unknown keeps 日曜 ruby; lone 日 hidden
    known.add_kanji("曜")
    words = [annotate_word(w, known) for w in group(tokenizer.tokenize("日曜日"))]
    assert to_bracket_text(words) == "日曜日"


def test_ruby_html_escapes(tokenizer, known):
    words = [annotate_word(w, known) for w in group(tokenizer.tokenize("<映画>"))]
    html = to_ruby_html(words)
    assert "<ruby>映画<rt>えいが</rt></ruby>" in html
    assert "&lt;" in html


def test_word_spans_skip_full_width_spaces(tokenizer, known):
    from kanjilens.annotate import word_at, word_spans

    text = "『明神村　綾城』のメモ"
    words = [annotate_word(w, known) for w in group(tokenizer.tokenize(text))]
    spans = word_spans(text, words)
    assert all(text[a:b] == aw.word.surface for (a, b), aw in zip(spans, words, strict=True))
    memo = word_at(spans, text.index("メモ"))
    assert words[memo].word.surface == "メモ"
    space = word_at(spans, 4)  # the full-width space: no token, or a non-content one
    assert space is None or not words[space].word.is_content
