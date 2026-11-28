import pytest

from kanjilens.dictionary.lookup import Dictionary, DictionaryUnavailable


def test_lookup_by_kanji(dictionary):
    entries = dictionary.lookup("食べる")
    assert len(entries) == 1
    entry = entries[0]
    assert entry.headword == "食べる"
    assert entry.readings == ("たべる",)
    assert entry.senses[0].glosses == ("to eat",)
    assert "Ichidan verb" in entry.senses[0].pos  # DTD entity expanded


def test_pos_carries_over_to_following_senses(dictionary):
    entry = dictionary.lookup("食べる")[0]
    assert entry.senses[1].pos == entry.senses[0].pos


def test_lookup_by_reading_and_usually_kana(dictionary):
    entry = dictionary.lookup("あそこ")[0]
    assert entry.kanji == ("彼処",)
    assert entry.senses[0].misc == ("word usually written using kana alone",)


def test_reading_disambiguates_homographs(dictionary):
    assert dictionary.lookup("日本")[0].readings[0] == "にほん"  # most common first
    assert dictionary.lookup("日本", reading="ヒモト")[0].readings == ("ひもと",)


def test_kana_query_prefers_usually_kana_entries(dictionary):
    assert dictionary.lookup("この", reading="この")[0].senses[0].glosses == ("this",)
    assert dictionary.lookup("九")[0].senses[0].glosses == ("nine",)


def test_entries_without_english_are_skipped(dictionary):
    assert dictionary.lookup("ヽ") == []


def test_lookup_blank(dictionary):
    assert dictionary.lookup("  ") == []


def test_jlpt_levels(dictionary):
    assert dictionary.jlpt_level("食べる", "たべる") == 5
    assert dictionary.jlpt_level("行く", "いく") == 5  # duplicate keeps the easiest level
    assert dictionary.jlpt_level("政治") == 3
    assert dictionary.jlpt_level("逢う") == 3  # variants split
    assert dictionary.jlpt_level("存在しない") is None


def test_jlpt_kana_lemma_matches_reading(dictionary):
    assert dictionary.jlpt_level("たべる") == 5


def test_missing_database(tmp_path):
    with pytest.raises(DictionaryUnavailable):
        Dictionary(tmp_path / "nope.sqlite")
