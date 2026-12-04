"""0.7: Windows says the word in Study; without a Japanese voice it opens the place to install one."""

import types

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


# --- choosing the voice (after 0.9) ---------------------------------------------------------------
AYUMI, HARUKA, ICHIRO = "jaJP_Ayumi", "jaJP_Haruka", "jaJP_Ichiro"


def _installed(monkeypatch):
    voices = [types.SimpleNamespace(id="esMX_Sabina", display_name="Microsoft Sabina", language="es-MX"),
              types.SimpleNamespace(id=AYUMI, display_name="Microsoft Ayumi", language="ja-JP"),
              types.SimpleNamespace(id=HARUKA, display_name="Microsoft Haruka", language="ja-JP"),
              types.SimpleNamespace(id=ICHIRO, display_name="Microsoft Ichiro", language="ja-JP")]
    monkeypatch.setattr(speech, "_all_voices", lambda: voices)
    used = []

    async def synthesize(found, text):
        used.append(found.id)
        return b"RIFF"

    monkeypatch.setattr(speech, "_synthesize", synthesize)
    return used


def test_the_japanese_voices_are_listed_by_name(monkeypatch):
    _installed(monkeypatch)
    assert speech.WindowsVoices().japanese_voices() == [(AYUMI, "Ayumi"), (HARUKA, "Haruka"), (ICHIRO, "Ichiro")]


def test_the_chosen_voice_says_it_or_else_the_first_japanese_one(monkeypatch):
    used = _installed(monkeypatch)
    voices = speech.WindowsVoices(ICHIRO)
    voices.say("にほん")
    voices.choose("")
    voices.say("にほん")
    voices.choose("jaJP_Uninstalled")  # removed from Windows since
    voices.say("にほん")
    assert used == [ICHIRO, AYUMI, AYUMI]


def test_no_windows_voices_lists_none(monkeypatch):
    def broken():
        raise OSError("no WinRT")

    monkeypatch.setattr(speech, "_all_voices", broken)
    assert speech.WindowsVoices().japanese_voices() == []


def test_the_voice_comes_from_the_settings_and_follows_them(window, monkeypatch):  # noqa: F811
    from kanjilens.ui.speaker import Speaker

    _installed(monkeypatch)
    window.ctx.settings = window.ctx.settings.with_changes(speech_voice=HARUKA)
    assert Speaker(window).voices.chosen == HARUKA
    window.apply_settings(window.ctx.settings.with_changes(speech_voice=ICHIRO))
    assert window.speaker.voices.chosen == ICHIRO


def test_a_sample_that_fails_does_not_free_a_word_being_said(window):  # noqa: F811
    window.speaker._busy = True  # a word is being said
    window.speaker._on_listen_error("no audio device")
    assert window.speaker._busy and "voice" in window.statusBar().currentMessage()
