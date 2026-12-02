"""TranslationService: the translations of sentences, shared by the hover card, the reader and Study."""

import pytest
from PySide6.QtWidgets import QApplication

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


@pytest.fixture
def service(qapp, monkeypatch):
    calls = []

    def fake_translate(text, spelled_out=""):
        calls.append((text, spelled_out))
        if text.startswith("壊"):
            raise RuntimeError("translator crashed")
        return f"<{text}>" if text != "。" else ""

    monkeypatch.setattr("kanjilens.translate.translate", fake_translate)
    bg = HeldBackground()
    s = TranslationService(lambda: bg, lambda text: text.replace("綾城", "アヤシロ"))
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

    monkeypatch.setattr("kanjilens.translate.translate", missing)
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
