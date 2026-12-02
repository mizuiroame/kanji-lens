"""0.7: Study to Anki from the app: send everything, save a deck file, and new words on their own."""

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog

from kanjilens import anki
from kanjilens.study import Context
from kanjilens.ui import anki_export

from .test_hover import qapp, window  # noqa: F401 (fixtures)

SENTENCE = "日本に行きたい。"


class FakeConnect:
    def __init__(self, open_=True, there=()):
        self.open, self.there, self.added = open_, set(there), []

    def available(self):
        return self.open

    def add(self, note):
        if not self.open:
            raise OSError("Anki is closed")
        if note.lemma in self.there:
            return False
        self.added.append(note)
        self.there.add(note.lemma)
        return True


def _settle(win):
    for _ in range(3):
        win.background.wait()
        QApplication.processEvents()


@pytest.fixture
def export(window, monkeypatch):  # noqa: F811
    fake = FakeConnect()
    window.anki.connect = fake
    window.ctx.study.add("日本", Context(SENTENCE, 0, "I want to go to Japan.", b"\xff\xd8jpeg"))
    window.ctx.study.add("行く", Context(SENTENCE, 3, "", None))
    return window.anki, fake


def test_a_study_word_becomes_a_note_with_reading_meaning_and_its_word_marked(export):
    note = export[0].note("日本")
    fields = dict(zip(anki.FIELDS, note.fields))
    assert fields["Word"] == "日本" and fields["Reading"] == "にほん"
    assert "Japan" in fields["Meaning"]
    assert fields["Sentence"] == "<b>日本</b>に行きたい。"
    assert fields["Picture"].startswith("<img") and len(note.media) == 1
    verb = dict(zip(anki.FIELDS, export[0].note("行く").fields))
    assert verb["Sentence"] == "日本に<b>行きたい</b>。"  # the form in the sentence, not the dictionary one


def test_send_all_adds_every_word_and_says_how_many(export, window):  # noqa: F811
    exporter, fake = export
    fake.there.add("行く")
    exporter.send_all()
    _settle(window)
    assert [n.lemma for n in fake.added] == ["日本"]
    assert "1 added" in window.statusBar().currentMessage() and "1 already" in window.statusBar().currentMessage()


def test_with_anki_closed_it_says_how_to_connect(export, window):  # noqa: F811
    exporter, fake = export
    fake.open = False
    exporter.send_all()
    _settle(window)
    assert fake.added == [] and "AnkiConnect" in window.statusBar().currentMessage()


def test_a_deck_file_is_saved_where_the_user_chooses(export, window, tmp_path, monkeypatch):  # noqa: F811
    target = tmp_path / "mine.apkg"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    export[0].save_deck()
    _settle(window)
    assert target.exists() and target.stat().st_size > 0
    assert "2 words" in window.statusBar().currentMessage()


def test_a_new_word_goes_to_anki_once_its_translation_is_there(window, monkeypatch):  # noqa: F811
    fake = FakeConnect()
    window.anki.connect = fake
    window.learning.start_studying("日本", Context(SENTENCE, 0, "", None))
    assert fake.added == []  # waiting for the translation
    window.learning.on_translated(SENTENCE, "I want to go to Japan.")
    window.anki.send_waiting()
    _settle(window)
    assert [n.lemma for n in fake.added] == ["日本"]
    assert "Japan" in dict(zip(anki.FIELDS, fake.added[0].fields))["Translation"]


def test_a_new_word_goes_without_translation_after_a_while(window, monkeypatch):  # noqa: F811
    fake = FakeConnect()
    window.anki.connect = fake
    monkeypatch.setattr(anki_export, "WAIT_FOR_TRANSLATION_S", 0)
    window.learning.start_studying("日本", Context(SENTENCE, 0, "", None))
    window.anki.send_waiting()
    _settle(window)
    assert [n.lemma for n in fake.added] == ["日本"]


def test_no_new_word_is_sent_when_it_is_turned_off(window):  # noqa: F811
    fake = FakeConnect()
    window.anki.connect = fake
    window.update_settings(anki_auto_send=False)
    window.learning.start_studying("日本", Context(SENTENCE, 0, "I want to go to Japan.", None))
    window.anki.send_waiting()
    _settle(window)
    assert fake.added == []


def test_both_study_tabs_have_the_anki_menu(window):  # noqa: F811
    for panel in (window.study_panel, window.panel.study_panel):
        texts = [action.text() for action in panel.anki_button.menu().actions()]
        assert any("Send" in t for t in texts) and any(".apkg" in t for t in texts)


def test_turning_it_off_stops_the_words_already_waiting(window):  # noqa: F811
    fake = FakeConnect()
    window.anki.connect = fake
    window.learning.start_studying("日本", Context(SENTENCE, 0, "", None))
    window.update_settings(anki_auto_send=False)
    window.learning.on_translated(SENTENCE, "I want to go to Japan.")
    window.anki.send_waiting()
    _settle(window)
    assert fake.added == []


def test_a_word_sent_without_translation_is_sent_again_once_it_has_one(window, monkeypatch):  # noqa: F811
    fake = FakeConnect()
    window.anki.connect = fake
    monkeypatch.setattr(anki_export, "WAIT_FOR_TRANSLATION_S", 0)
    window.learning.start_studying("日本", Context(SENTENCE, 0, "", None))
    window.anki.send_waiting()
    _settle(window)
    fake.there.clear()  # a fake that adds again what a real one would update
    window.learning.on_translated(SENTENCE, "I want to go to Japan.")
    window.anki.send_waiting()
    _settle(window)
    assert [dict(zip(anki.FIELDS, n.fields))["Translation"] for n in fake.added] == ["", "I want to go to Japan."]
