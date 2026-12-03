"""TranslationService: the translations of sentences, shared by the hover card, the reader and Study."""

import pytest
from PySide6.QtWidgets import QApplication

from kanjilens.translate import Translated
from kanjilens.translation_store import TranslationStore
from kanjilens.ui.translations import (
    NO_TRANSLATION,
    TRANSLATING,
    TRANSLATION_NOT_INSTALLED,
    TranslationService,
    text_translation,
)


class HeldBackground:
    """Keeps the jobs until ``finish`` runs them, as the thread pool would later."""

    def __init__(self):
        self.jobs = []

    def run(self, fn, on_done, on_error):
        self.jobs.append((fn, on_done, on_error))

    def finish(self):
        jobs, self.jobs = self.jobs, []
        for fn, on_done, on_error in jobs:
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001 - as Background does
                on_error(str(exc))
            else:
                on_done(result)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _translate_with(monkeypatch, fake):
    """The translator answers with ``fake``; what it makes is filed under "fake", from the text it got."""
    def with_engine(text, spelled_out=""):
        return Translated(fake(text, spelled_out), "fake", spelled_out or text)

    monkeypatch.setattr("kanjilens.translate.translate_with_engine", with_engine)


@pytest.fixture
def service(qapp, monkeypatch):
    calls = []

    def fake_translate(text, spelled_out=""):
        calls.append((text, spelled_out))
        if text.startswith("壊"):
            raise RuntimeError("translator crashed")
        return f"<{text}>" if text != "。" else ""

    _translate_with(monkeypatch, fake_translate)
    monkeypatch.setattr("kanjilens.translate.engine_for", lambda text, spell_out: ("fake", spell_out() or text))
    bg = HeldBackground()
    s = TranslationService(lambda: bg, lambda text: text.replace("綾城", "アヤシロ"), store=None)
    s.calls, s.bg = calls, bg
    s.events = []
    s.translated.connect(lambda sentence, text: s.events.append(("translated", sentence, text)))
    s.failed.connect(lambda sentence, text: s.events.append(("failed", sentence, text)))
    return s


def test_translated_once_in_the_background(service):
    assert service.state("猫。") == (None, "")
    service.request("猫。")
    service.request("猫。")
    assert service.state("猫。") == (None, TRANSLATING) and len(service.bg.jobs) == 1
    service.bg.finish()
    assert service.state("猫。") == ("<猫。>", "") and service.translation("猫。") == "<猫。>"
    assert service.events == [("translated", "猫。", "<猫。>")]
    service.request("猫。")
    assert service.bg.jobs == []


def test_names_go_spelled_out(service):
    service.request("綾城さん。")
    service.bg.finish()
    assert service.calls == [("綾城さん。", "アヤシロさん。")]


def test_text_shows_what_there_is_meanwhile(service):
    assert service.text("猫。") == TRANSLATING
    service.bg.finish()
    assert service.text("猫。") == "<猫。>"


def test_empty_answer_is_remembered_as_none(service):
    service.request("。")
    service.bg.finish()
    assert service.text("。") == NO_TRANSLATION and service.translation("。") == ""


def test_failure_is_said_and_can_be_retried(service):
    service.request("壊れた。")
    service.bg.finish()
    assert service.events == [("failed", "壊れた。", "(translation failed — hover again to retry)")]
    assert service.state("壊れた。") == (None, "")
    service.request("壊れた。")
    assert len(service.bg.jobs) == 1


def test_missing_translator_stops_the_asking(service, monkeypatch):
    def missing(text, spelled_out=""):
        raise RuntimeError("ja->en model missing. Run: kanjilens setup --translation")

    _translate_with(monkeypatch, missing)
    service.request("猫。")
    service.bg.finish()
    assert service.events[-1] == ("failed", "猫。", TRANSLATION_NOT_INSTALLED)
    assert service.text("犬。") == TRANSLATION_NOT_INSTALLED and service.bg.jobs == []
    assert service.state("犬。") == (None, TRANSLATION_NOT_INSTALLED)


def test_answers_of_the_old_translator_are_dropped(service):
    service.request("猫。")
    service.request("犬。")
    service.current = "猫。"  # the one on the hover card
    service.forget()
    service.bg.finish()
    assert service.events == [] and service.translation("猫。") == ""
    assert len(service.bg.jobs) == 1  # asked again: it is still being looked at
    service.bg.finish()
    assert service.events == [("translated", "猫。", "<猫。>")]


def test_cache_is_bounded(service, monkeypatch):
    monkeypatch.setattr("kanjilens.ui.translations.TRANSLATION_CACHE", 2)
    for sentence in ("一。", "二。", "三。"):
        service.request(sentence)
    service.bg.finish()
    assert service.translation("一。") == "" and service.translation("三。") == "<三。>"


def test_a_text_of_several_sentences(service):
    text = "猫。犬。"
    assert text_translation(service, text) == (None, "")
    service.request("猫。")
    assert text_translation(service, text) == (None, TRANSLATING)
    service.request("犬。")
    service.bg.finish()
    assert text_translation(service, text) == ("<猫。> <犬。>", "")


# --- kept between sessions (0.9) --------------------------------------------------------------------
@pytest.fixture
def store(tmp_path):
    store = TranslationStore(tmp_path / "user.sqlite")
    yield store
    store.close()


@pytest.fixture
def kept(qapp, monkeypatch, store):
    calls = []
    _translate_with(monkeypatch, lambda text, spelled_out="": calls.append(text) or f"<{text}>")
    monkeypatch.setattr("kanjilens.translate.engine_for", lambda text, spell_out: ("fake", spell_out() or text))
    bg = HeldBackground()
    s = TranslationService(lambda: bg, lambda text: text.replace("綾城", "アヤシロ"), store=store)
    s.calls, s.bg, s.events = calls, bg, []
    s.translated.connect(lambda sentence, text: s.events.append(("translated", sentence, text)))
    return s


def test_what_is_translated_is_kept_for_the_next_session(kept, store):
    kept.request("猫。")
    kept.bg.finish()
    assert store.get("fake", "猫。") == "<猫。>"


def test_a_translation_kept_from_before_is_not_made_again(kept, store):
    store.put("fake", "猫。", "A cat, from yesterday.")
    assert kept.state("猫。") == ("A cat, from yesterday.", "")
    assert kept.text("猫。") == "A cat, from yesterday." and kept.translation("猫。") == "A cat, from yesterday."
    kept.request("猫。")
    assert kept.bg.jobs == [] and kept.calls == []


def test_asking_for_a_kept_one_still_says_it_is_there(kept, store):
    store.put("fake", "犬。", "A dog.")
    kept.request("犬。")  # as the panel does for a new card
    QApplication.processEvents()
    assert kept.events == [("translated", "犬。", "A dog.")] and kept.bg.jobs == []


def test_a_name_read_another_way_is_translated_again(kept, store):
    store.put("fake", "綾城さん。", "Mr. Ayashiro? (before the name was marked)")
    kept.request("綾城さん。")  # CAT now gets アヤシロさん。: another text, another translation
    assert len(kept.bg.jobs) == 1


def test_what_another_translator_made_is_not_filed_as_this_ones(kept, store, monkeypatch):
    monkeypatch.setattr("kanjilens.translate.translate_with_engine",
                        lambda text, spelled_out="": Translated("from Argos", "argos", text))
    kept.request("猫。")
    kept.bg.finish()
    assert store.get("fake", "猫。") is None and store.get("argos", "猫。") == "from Argos"


def test_without_a_translator_nothing_is_looked_up(kept, store, monkeypatch):
    monkeypatch.setattr("kanjilens.translate.engine_for", lambda text, spell_out: None)
    store.put("fake", "猫。", "A cat.")
    assert kept.state("猫。") == (None, "")


def test_a_store_that_fails_still_gives_the_translation(kept, store):
    store._conn.close()
    kept.request("猫。")
    kept.bg.finish()
    assert kept.events == [("translated", "猫。", "<猫。>")]


def test_a_sentence_gone_from_memory_is_found_on_disk_again(kept, monkeypatch):
    monkeypatch.setattr("kanjilens.ui.translations.TRANSLATION_CACHE", 1)
    kept.request("猫。")
    kept.bg.finish()
    kept.request("犬。")
    kept.bg.finish()  # 猫。 leaves memory
    assert kept.translation("猫。") == "<猫。>" and kept.calls == ["猫。", "犬。"]


def test_names_are_spelled_out_only_once_per_sentence(qapp, monkeypatch, store):
    spelled = []
    _translate_with(monkeypatch, lambda text, spelled_out="": f"<{text}>")
    monkeypatch.setattr("kanjilens.translate.engine_for",
                        lambda text, spell_out: ("fake", spell_out() or text))
    bg = HeldBackground()
    s = TranslationService(lambda: bg, lambda text: spelled.append(text) or text, store=store)
    s.state("猫。")
    s.request("猫。")
    assert spelled == ["猫。"]
