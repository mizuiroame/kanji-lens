"""The translation of the reader's text, at the top of the Sentence tab."""

import pytest

from kanjilens.scene.layout import sentences
from kanjilens.translate import Translated
from kanjilens.ui import main_window

from .test_hover import TEXT, FakeTarget, point_at, qapp, settle, window  # noqa: F401 (fixtures)

TWO = "映画を見た。" + TEXT


class Jobs:
    def __init__(self):
        self.waiting = []

    def run(self, fn, on_done, on_error):
        self.waiting.append((on_done, on_error))

    def wait(self):
        pass


@pytest.fixture
def jobs(window):  # noqa: F811
    window._bg = Jobs()
    window.show()
    return window._bg.waiting


def open_tab(window):  # noqa: F811
    window.tabs.setCurrentWidget(window.sentence_tab)


def shown(window):  # noqa: F811
    return window.sentence_view.toPlainText()


def test_sentences_of_a_text():
    assert sentences(TWO) == ["映画を見た。", TEXT]
    assert sentences("「行くぞ！」え？　") == ["「行くぞ！」", "え？"]
    assert sentences("  ") == [] and sentences("終わらない") == ["終わらない"]


def test_whole_text_is_translated_without_being_asked(window, jobs):  # noqa: F811
    open_tab(window)
    window.show_text(TWO)
    assert "translating…" in shown(window) and not window.translate_button.isVisible()
    jobs[0][0](Translated("I saw a film.", "", ""))
    assert "I saw a film." not in shown(window)  # not in pieces
    jobs[1][0](Translated("I want to go to Japan.", "", ""))
    assert "I saw a film. I want to go to Japan." in shown(window)
    assert shown(window).index("I saw a film.") < shown(window).index("WORD BY WORD")
    assert not window.translate_button.isVisible()


def test_nothing_is_translated_until_the_tab_is_seen(window, jobs):  # noqa: F811
    window.tabs.setCurrentWidget(window.word_view)
    window.show_text(TEXT)
    assert jobs == []
    open_tab(window)
    assert len(jobs) == 1


def test_translation_of_the_hover_card_is_used_again(window, monkeypatch):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    monkeypatch.setattr("kanjilens.translate.translate_with_engine",
                        lambda text, spelled_out="": pytest.fail("it was translated already"))
    open_tab(window)
    assert "I want to go to Japan." in shown(window)


def test_changing_text_before_the_translation_comes(window, jobs):  # noqa: F811
    open_tab(window)
    window.show_text("映画を見た。")
    window.show_text(TEXT)
    jobs[0][0](Translated("I saw a film.", "", ""))
    assert "I saw a film." not in shown(window) and "translating…" in shown(window)
    jobs[1][0](Translated("I want to go to Japan.", "", ""))
    assert "I want to go to Japan." in shown(window)
    window.show_text("映画を見た。")
    assert "I saw a film." in shown(window) and len(jobs) == 2  # it wasn't wasted


def test_marking_a_word_as_known_keeps_the_translation(window, jobs):  # noqa: F811
    open_tab(window)
    window.show_text(TEXT)
    jobs[0][0](Translated("I want to go to Japan.", "", ""))
    window.learning.know_word("行く")
    assert "I want to go to Japan." in shown(window)


def test_failure_offers_to_try_again(window, jobs):  # noqa: F811
    open_tab(window)
    window.show_text(TEXT)
    jobs[0][1]("it broke")
    assert window.translate_button.isVisible() and "translating…" not in shown(window)
    window.translate_button.click()
    jobs[1][0](Translated("I want to go to Japan.", "", ""))
    assert "I want to go to Japan." in shown(window)


def test_without_any_translator_it_says_how_to_get_one(window, jobs):  # noqa: F811
    open_tab(window)
    window.show_text(TEXT)
    jobs[0][1]("ja->en model missing. Run: kanjilens setup --translation")
    assert "not installed" in shown(window)


def test_empty_translation_is_told(window, jobs):  # noqa: F811
    open_tab(window)
    window.show_text(TEXT)
    jobs[0][0](Translated("", "", ""))
    assert "(no translation)" in shown(window)


def test_live_panel_text_is_translated_only_when_asked(window, jobs, monkeypatch):  # noqa: F811
    monkeypatch.setattr(type(window.live), "active", property(lambda self: True))
    open_tab(window)
    window.show_text(TEXT)
    assert jobs == [] and window.translate_button.isVisible()
    window.translate_button.click()
    assert len(jobs) == 1


def test_very_long_text_waits_for_the_button(window, jobs, monkeypatch):  # noqa: F811
    monkeypatch.setattr(main_window, "MAX_SENTENCES", 1)
    open_tab(window)
    window.show_text(TWO)
    assert jobs == [] and window.translate_button.isVisible()


def test_new_translator_translates_it_again(window, jobs):  # noqa: F811
    open_tab(window)
    window.show_text(TEXT)
    jobs[0][0](Translated("from the old one", "", ""))
    window._translate_again()
    assert "from the old one" not in shown(window) and len(jobs) == 2
    jobs[1][0](Translated("from the new one", "", ""))
    assert "from the new one" in shown(window)
