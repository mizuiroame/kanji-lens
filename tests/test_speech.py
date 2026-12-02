"""0.7: Windows says the word in Study; without a Japanese voice it opens the place to install one."""

from kanjilens import speech
from kanjilens.study import Context

from .test_hover import TEXT, qapp, window  # noqa: F401 (fixtures)


class FakeVoices:
    def __init__(self, has_japanese=True):
        self.has_japanese, self.said = has_japanese, []

    def japanese(self):
        return self.has_japanese

    def say(self, text):
        self.said.append(text)
        return b"RIFF-wav" if self.has_japanese else None


def _ready(window, voices):  # noqa: F811
    opened, played = [], []
    window.speaker.voices = voices
    window.speaker.open_url = opened.append
    window.speaker.play = played.append
    return opened, played


def _settle(window):  # noqa: F811
    from PySide6.QtWidgets import QApplication

    window.background.wait()
    QApplication.processEvents()


def test_the_word_is_said_with_a_japanese_voice(window):  # noqa: F811
    voices = FakeVoices()
    opened, played = _ready(window, voices)
    window.speaker.say("にほん")
    _settle(window)
    assert voices.said == ["にほん"] and played == [b"RIFF-wav"] and opened == []


def test_without_a_japanese_voice_windows_settings_open_once(window):  # noqa: F811
    opened, played = _ready(window, FakeVoices(has_japanese=False))
    window.speaker.say("にほん")
    _settle(window)
    window.speaker.say("にほん")
    _settle(window)
    assert opened == [speech.SPEECH_SETTINGS] and played == []
    assert "Japanese voice" in window.statusBar().currentMessage()


def test_study_says_the_reading_of_the_word_with_its_answer(window):  # noqa: F811
    window.show()
    panel = window.study_panel
    asked = []
    panel.sayRequested.connect(asked.append)
    window.ctx.study.add("日本", Context(TEXT, 0, "", None))
    panel.refresh()
    assert panel.say_button.isHidden()
    panel.reveal()
    panel.say_button.click()
    assert asked == ["にほん"]


def test_no_windows_voices_means_no_japanese_voice(monkeypatch):
    def broken():
        raise OSError("no WinRT")

    monkeypatch.setattr(speech, "_all_voices", broken)
    voices = speech.WindowsVoices()
    assert voices.japanese() is False and voices.say("にほん") is None
