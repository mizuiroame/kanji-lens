"""Grammar notes: each note comes from the table of rules, tested with the dictionary KanjiLens ships."""

import pytest

from kanjilens.text.grammar_notes import GrammarNote, Rule, Spec, notes_for
from kanjilens.text.grammar_rules import RULES
from kanjilens.text.tokenizer import Token

MAX_NOTE_CHARS = 70


def tok(surface, lemma=None, pos="助詞", pos2="", form=""):
    return Token(surface=surface, reading=surface, lemma=lemma or surface, lemma_reading=surface,
                 pos=pos, pos2=pos2, conj_form=form)


WO = Rule("wo", "particle", "を", "marks the object", (Spec(surface=frozenset({"を"})),))
TE = Rule("te", "conjugation", "〜て", "te-form", (Spec(surface=frozenset({"て"}), pos2="接続助詞"),))
TE_MO_II = Rule("temoii", "pattern", "〜てもいい", "it's OK to",
                (Spec(surface=frozenset({"て"})), Spec(surface=frozenset({"も"}), optional=True),
                 Spec(lemma=frozenset({"いい"}))))
PAST = Rule("past", "conjugation", "〜た", "past", (Spec(lemma=frozenset({"た"}), pos="助動詞"),))
TARA = Rule("tara", "conjugation", "〜たら", "if / when", (Spec(lemma=frozenset({"た"}), form="仮定形"),), priority=35)
QUOTE = Rule("quote", "particle", "と", "quotes", (Spec(surface=frozenset({"と"})), Spec(lemma=frozenset({"言う"}))),
             focus=(0, 1))


# --- the matcher, with tokens made by hand ---------------------------------------------
def test_a_note_says_where_it_is_in_the_text():
    tokens = [tok("本", pos="名詞"), tok("を"), tok("読む", pos="動詞")]
    assert notes_for(tokens, "本を 読む", rules=(WO,)) == (GrammarNote("wo", "を", "marks the object", 1, 2),)


def test_a_longer_pattern_covers_what_is_inside_it():
    tokens = [tok("見", pos="動詞"), tok("て", pos2="接続助詞"), tok("も"), tok("いい", pos="形容詞")]
    notes = notes_for(tokens, "見てもいい", rules=(TE, TE_MO_II))
    assert [n.rule_id for n in notes] == ["temoii"] and (notes[0].start, notes[0].end) == (1, 5)


def test_optional_parts_may_be_missing():
    tokens = [tok("見", pos="動詞"), tok("て", pos2="接続助詞"), tok("いい", pos="形容詞")]
    assert [n.rule_id for n in notes_for(tokens, "見ていい", rules=(TE, TE_MO_II))] == ["temoii"]


def test_conjugation_form_is_matched_by_its_beginning_and_priority_decides():
    tokens = [tok("行っ", "行く", pos="動詞"), tok("たら", "た", pos="助動詞", form="仮定形-一般")]
    assert [n.rule_id for n in notes_for(tokens, "行ったら", rules=(PAST, TARA))] == ["tara"]


def test_focus_is_only_part_of_the_pattern():
    tokens = [tok("と", pos2="格助詞"), tok("言っ", "言う", pos="動詞"), tok("た", pos="助動詞")]
    notes = notes_for(tokens, "と言った", rules=(QUOTE, PAST))
    assert [(n.rule_id, n.start, n.end) for n in notes] == [("past", 3, 4), ("quote", 0, 1)]


def test_one_note_per_rule_and_a_limit():
    tokens = [tok("を"), tok("見", pos="動詞"), tok("を"), tok("て", pos2="接続助詞"), tok("た", pos="助動詞")]
    assert [n.rule_id for n in notes_for(tokens, "を見をてた", rules=(WO, TE, PAST))] == ["te", "past", "wo"]
    assert len(notes_for(tokens, "を見をてた", rules=(WO, TE, PAST), limit=2)) == 2


def test_nothing_to_say():
    assert notes_for([], "", rules=(WO,)) == ()
    assert notes_for([tok("猫", pos="名詞")], "猫", rules=(WO,)) == ()


# --- every rule, with the real dictionary ---------------------------------------------------
@pytest.mark.parametrize(("rule", "sentence", "focus"),
                         [(r, s, f) for r in RULES for s, f in r.examples], ids=lambda v: getattr(v, "id", None) or str(v))
def test_rule_fires_on_its_examples(tokenizer, rule, sentence, focus):
    notes = notes_for(tokenizer.tokenize(sentence), sentence, limit=None)
    found = [sentence[n.start:n.end] for n in notes if n.rule_id == rule.id]
    assert found == [focus], [(n.rule_id, sentence[n.start:n.end]) for n in notes]


@pytest.mark.parametrize(("rule", "sentence"),
                         [(r, s) for r in RULES for s in r.counter_examples], ids=lambda v: getattr(v, "id", None) or str(v))
def test_rule_does_not_fire_on_its_counter_examples(tokenizer, rule, sentence):
    notes = notes_for(tokenizer.tokenize(sentence), sentence, limit=None)
    assert rule.id not in [n.rule_id for n in notes]


def test_a_game_line():
    text = "STARTをおしてね"
    from kanjilens.text.tokenizer import FugashiTokenizer

    notes = notes_for(FugashiTokenizer().tokenize(text), text)
    assert [text[n.start:n.end] for n in notes] == ["て", "ね", "を"]


# --- the table itself ---------------------------------------------------------------------------
def test_rules_are_well_formed():
    ids = [r.id for r in RULES]
    assert len(ids) == len(set(ids))
    for rule in RULES:
        assert rule.examples, rule.id
        assert rule.label and rule.note.isascii() and len(rule.note) <= MAX_NOTE_CHARS, rule.id
        assert rule.pattern and not all(spec.optional for spec in rule.pattern), rule.id
        assert all(spec != Spec() for spec in rule.pattern), rule.id  # a part that matches anything is a mistake


# --- where they are shown ----------------------------------------------------------------------
def test_the_reader_gives_the_notes_of_an_analysis(tokenizer, known):
    from kanjilens.reader import Reader

    reader = Reader(tokenizer, known, None)
    notes = reader.grammar_notes(reader.analyze("本を読んでください。"))
    assert [n.rule_id for n in notes] == ["te_kudasai", "wo"]


def test_the_sentence_tab_lists_them(tokenizer, known):
    from kanjilens.reader import Reader
    from kanjilens.ui.detail_html import sentence_html

    reader = Reader(tokenizer, known, None)
    analysis = reader.analyze("<猫>を見て")
    html = sentence_html(analysis, grammar=reader.grammar_notes(analysis))
    assert "GRAMMAR" in html and "marks the direct object" in html and "te-form" in html
    assert "<猫>" not in html and "GRAMMAR" not in sentence_html(reader.analyze("猫"))
