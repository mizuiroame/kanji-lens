"""0.9: translations kept on disk between sessions, per translator and the exact text it was given."""

from kanjilens.translation_store import TranslationStore


def test_a_translation_is_found_again_after_closing(tmp_path):
    path = tmp_path / "user.sqlite"
    store = TranslationStore(path)
    store.put("cat:3.3b", "猫だ。", "It's a cat.")
    store.close()
    again = TranslationStore(path)
    assert again.get("cat:3.3b", "猫だ。") == "It's a cat."


def test_another_translator_or_text_is_not_the_same_translation(tmp_path):
    store = TranslationStore(tmp_path / "user.sqlite")
    store.put("cat:3.3b", "猫だ。", "It's a cat.")
    assert store.get("argos", "猫だ。") is None
    assert store.get("cat:1.4b", "猫だ。") is None
    assert store.get("cat:3.3b", "犬だ。") is None


def test_putting_it_again_replaces_it(tmp_path):
    store = TranslationStore(tmp_path / "user.sqlite")
    store.put("argos", "猫だ。", "Cat.")
    store.put("argos", "猫だ。", "It's a cat.")
    assert store.get("argos", "猫だ。") == "It's a cat."


def test_empty_translations_are_not_kept(tmp_path):
    store = TranslationStore(tmp_path / "user.sqlite")
    store.put("argos", "。", "")
    store.put("", "猫だ。", "It's a cat.")  # no translator known: nothing to file it under
    assert store.get("argos", "。") is None and store.get("", "猫だ。") is None


def test_the_least_recently_used_are_dropped_past_the_limit(tmp_path):
    ticks = iter(range(1000))
    store = TranslationStore(tmp_path / "user.sqlite", limit=3, clock=lambda: float(next(ticks)))
    for word in ("一", "二", "三"):
        store.put("argos", word, word * 2)
    assert store.get("argos", "一") == "一一"  # used just now: kept (noted with the next put)
    store.put("argos", "四", "四四")
    assert store.get("argos", "二") is None
    assert [store.get("argos", w) for w in ("一", "三", "四")] == ["一一", "三三", "四四"]


def test_reading_does_not_write(tmp_path):
    store = TranslationStore(tmp_path / "user.sqlite")
    store.put("argos", "猫。", "Cat.")
    before = store._conn.total_changes
    assert store.get("argos", "猫。") == "Cat."
    assert store._conn.total_changes == before  # nothing waits for the other stores' writes


def test_a_database_that_fails_is_not_an_error(tmp_path, caplog):
    store = TranslationStore(tmp_path / "user.sqlite")
    store.put("argos", "猫。", "Cat.")
    store._conn.close()  # as a locked or broken file would fail
    assert store.get("argos", "猫。") is None
    store.put("argos", "犬。", "Dog.")  # no exception: it is only a cache
    assert "translations" in caplog.text
