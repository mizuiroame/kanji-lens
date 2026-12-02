"""LearningActions: the one place where known words, Study and names change, whatever view asks."""

import pytest
from PySide6.QtWidgets import QApplication

from kanjilens.names import NameStore
from kanjilens.study import Context, StudyStore
from kanjilens.ui.learning import LearningActions


class FakeTranslations:
    def __init__(self):
        self.asked, self.forgotten = [], 0

    def request(self, sentence):
        self.asked.append(sentence)

    def forget(self):
        self.forgotten += 1


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def actions(qapp, known, tmp_path):
    study, names = StudyStore(tmp_path / "user.sqlite"), NameStore(tmp_path / "user.sqlite")
    messages = []
    a = LearningActions(known, study, names, FakeTranslations(), lambda text, ms=0: messages.append(text))
    a.messages, a.events = messages, []
    for name in ("knownChanged", "studyChanged", "namesChanged"):
        getattr(a, name).connect(lambda name=name: a.events.append(name))
    yield a
    study.close()
    names.close()


def test_word_to_study_is_not_a_known_word(actions):
    actions.known.add_word("行く")
    assert actions.start_studying("行く", Context("日本に行く。", 3, "I go to Japan."))
    assert not actions.known.is_word_known("行く") and actions.study.card("行く").translation == "I go to Japan."
    assert actions.events == ["knownChanged"] and actions.messages == ["行く: added to Study"]
    assert not actions.start_studying("行く", Context("日本に行く。", 3))
    assert actions.events[-1] == "studyChanged" and actions.messages[-1] == "行く: already in Study"


def test_translation_of_the_sentence_is_asked_for_and_added_when_it_comes(actions):
    actions.start_studying("猫", Context("猫がいる。", 0))
    assert actions.translations.asked == ["猫がいる。"]
    actions.on_translated("猫がいる。", "There is a cat.")
    assert actions.study.card("猫").translation == "There is a cat." and actions.events[-1] == "studyChanged"
    actions.events.clear()
    actions.on_translated("犬がいる。", "There is a dog.")
    assert actions.events == []


def test_stopping_studying_puts_it_back_as_it_was(actions):
    actions.known.add_word("猫")
    actions.start_studying("猫", Context("猫。", 0, "Cat."))
    actions.start_studying("犬", Context("犬。", 0, "Dog."))
    actions.stop_studying("猫")
    assert actions.known.is_word_known("猫") and actions.events[-1] == "knownChanged"
    actions.stop_studying("犬")  # it wasn't known before
    assert actions.events[-1] == "studyChanged" and not actions.known.is_word_known("犬")


def test_toggles(actions):
    assert actions.toggle_word("猫") and actions.known.is_word_known("猫")
    assert actions.messages[-1] == "猫: marked known"
    assert not actions.toggle_word("猫") and actions.messages[-1] == "猫: furigana on"
    actions.toggle_kanji("猫")
    assert actions.known.is_kanji_known("猫")
    actions.toggle_kanji("猫")
    assert not actions.known.is_kanji_known("猫")
    assert actions.events == ["knownChanged"] * 4


def test_names(actions):
    actions.mark_name("空木", "うつぎ")
    assert actions.names.reading("空木") == "うつぎ" and actions.translations.forgotten == 1
    assert actions.events == ["namesChanged"] and actions.messages[-1] == "空木: a name, read うつぎ"
    actions.forget_name("空木")
    assert actions.names.reading("空木") is None and actions.messages[-1] == "空木: not marked as a name"


def test_a_name_that_cannot_be_saved_changes_nothing(actions):
    actions.mark_name("", "うつぎ")
    assert actions.events == [] and actions.translations.forgotten == 0
    assert actions.messages[-1].startswith("Could not save the name:")
