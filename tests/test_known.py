import pytest

from kanjilens.known import KnownStore


def test_words_persist_across_instances(tmp_path):
    path = tmp_path / "u.sqlite"
    store = KnownStore(path)
    store.add_word("食べる")
    store.add_kanji("食")
    store.close()

    reopened = KnownStore(path)
    assert reopened.is_word_known("食べる")
    assert reopened.is_kanji_known("食")
    reopened.close()


def test_remove(known):
    known.add_word("行く")
    known.remove_word("行く")
    known.add_kanji("行")
    known.remove_kanji("行")
    assert not known.is_word_known("行く") and not known.is_kanji_known("行")


def test_rejects_invalid_input(known):
    with pytest.raises(ValueError):
        known.add_word("  ")
    with pytest.raises(ValueError):
        known.add_kanji("食べ")
    with pytest.raises(ValueError):
        known.add_kanji("た")


def test_snapshots_are_immutable(known):
    known.add_word("見る")
    snapshot = known.words()
    known.add_word("聞く")
    assert snapshot == frozenset({"見る"})


def test_import_lines_splits_words_and_kanji(known):
    lines = ["# comment", "食べる\tたべる\tto eat", "日", "映画,えいが", "", "日"]
    assert known.import_lines(lines) == (2, 1)
    assert known.import_lines(lines) == (0, 0)
    assert known.words() == {"食べる", "映画"}
    assert known.kanji() == {"日"}
