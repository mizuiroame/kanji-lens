"""0.7: the voice of the game goes with the word to Study and to Anki; nothing is recorded with hover off."""

import sqlite3
from typing import ClassVar

import numpy as np
from PySide6.QtWidgets import QApplication

from kanjilens import anki, voice
from kanjilens.study import Context, StudyStore

from .test_hover import TEXT, FakeTarget, qapp, settle, window  # noqa: F401 (fixtures)


class FakeRecorder:
    made: ClassVar[list] = []

    def __init__(self, ring):
        self.ring, self.running = ring, False
        FakeRecorder.made.append(self)

    def start(self):
        self.running = True

    def stop(self):
        self.running = False


def _voice_line(win, seconds=2.0):
    """The game says something now, for ``seconds``."""
    import time

    t = np.arange(int(voice.RATE * seconds)) / voice.RATE
    win.voice.ring.add((0.3 * np.sin(2 * np.pi * 220 * t)).astype("float32"), ended_at=time.monotonic())


def _use_fake(win):
    FakeRecorder.made.clear()
    win.voice.recorder_class = FakeRecorder


def test_the_voice_is_heard_only_while_hover_is_on(window):  # noqa: F811
    _use_fake(window)
    window.hover.start(FakeTarget())
    assert FakeRecorder.made and FakeRecorder.made[-1].running
    window.hover.stop()
    assert not FakeRecorder.made[-1].running


def test_turned_off_nothing_is_heard(window):  # noqa: F811
    _use_fake(window)
    window.update_settings(game_voice=False)
    window.hover.start(FakeTarget())
    assert not any(r.running for r in FakeRecorder.made)


def test_a_word_added_to_study_keeps_the_voice_of_its_line(window):  # noqa: F811
    _use_fake(window)
    window.hover.start(FakeTarget())
    settle(window)  # the line is on screen
    _voice_line(window)
    window.learning.start_studying("日本", Context(TEXT, 0, "", None))
    audio = window.ctx.study.audio("日本")
    assert audio is not None and audio[:4] == b"OggS"
    note = window.anki.note("日本")
    assert dict(zip(anki.FIELDS, note.fields))["Audio"].startswith("[sound:")


def test_a_word_from_a_line_not_on_screen_has_no_voice(window):  # noqa: F811
    _use_fake(window)
    window.hover.start(FakeTarget())
    settle(window)
    _voice_line(window)
    window.learning.start_studying("天気", Context("今日はいい天気。", 4, "", None))
    assert window.ctx.study.audio("天気") is None


def test_an_old_study_database_gets_the_voice_column(tmp_path):
    path = tmp_path / "user.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE study_cards (lemma TEXT PRIMARY KEY, source TEXT NOT NULL, sentence TEXT NOT NULL "
                   "DEFAULT '', start INTEGER NOT NULL DEFAULT 0, translation TEXT NOT NULL DEFAULT '', image BLOB, "
                   "was_known INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, due REAL NOT NULL, state TEXT NOT NULL)")
    store = StudyStore(path)
    store.add("日本", Context("日本。", 0, "", None, b"OggS..."))
    assert store.audio("日本") == b"OggS..."
    store.close()


def test_the_voice_setting_is_in_the_settings_window(qapp):  # noqa: F811
    from kanjilens.config import Settings
    from kanjilens.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Settings())
    dialog.game_voice.setChecked(False)
    assert dialog.settings().game_voice is False
    QApplication.processEvents()


def test_study_plays_the_voice_of_a_word_once_its_answer_is_shown(window):  # noqa: F811
    window.show()
    panel = window.study_panel
    window.tabs.setCurrentWidget(panel)
    played = []
    panel.play_audio = played.append
    window.ctx.study.add("日本", Context(TEXT, 0, "", None, b"OggS-voice"))
    panel.refresh()
    assert panel.voice_button.isHidden()  # not before the answer: it would say the word
    panel.reveal()
    assert not panel.voice_button.isHidden()
    panel.voice_button.click()
    assert played == [b"OggS-voice"]


def test_a_word_without_voice_has_no_voice_button(window):  # noqa: F811
    window.show()
    panel = window.study_panel
    window.ctx.study.add("日本", Context(TEXT, 0, "", None))
    panel.refresh()
    panel.reveal()
    assert panel.voice_button.isHidden()


def test_audio_is_played_on_a_thread_of_its_own(monkeypatch):
    import threading

    heard = []
    monkeypatch.setattr(voice, "_play_now", lambda data: heard.append((data, threading.current_thread().name)))
    voice.play(b"OggS")
    for thread in threading.enumerate():
        if thread.name == "kanjilens-play":
            thread.join(2)
    assert heard == [(b"OggS", "kanjilens-play")]


def test_a_known_word_studied_after_all_gets_the_voice_too(window):  # noqa: F811
    from kanjilens.study import Rating

    _use_fake(window)
    window.hover.start(FakeTarget())
    settle(window)
    _voice_line(window)
    window.ctx.study.review("日本", Rating.Good)  # asked once among the known words
    window.learning.start_studying("日本", Context(TEXT, 0, "", None))
    assert window.ctx.study.audio("日本") is not None


def test_two_starts_two_stores(tmp_path):
    path = tmp_path / "user.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE study_cards (lemma TEXT PRIMARY KEY, source TEXT NOT NULL, sentence TEXT NOT NULL "
                   "DEFAULT '', start INTEGER NOT NULL DEFAULT 0, translation TEXT NOT NULL DEFAULT '', image BLOB, "
                   "was_known INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, due REAL NOT NULL, state TEXT NOT NULL)")
    first = StudyStore(path)
    original = StudyStore._columns
    StudyStore._columns = lambda self: set()  # as if the other one had not added it yet
    try:
        second = StudyStore(path)
    finally:
        StudyStore._columns = original
    first.close()
    second.close()


def test_the_recorder_never_runs_twice():
    import threading

    from kanjilens.capture.loopback import LoopbackRecorder

    stuck = threading.Event()
    recorder = LoopbackRecorder(voice.Ring())
    recorder._run = lambda stop: stuck.wait(3)
    recorder.start()
    recorder.stop(wait_s=0.05)  # it does not end at once
    recorder.start()
    assert sum(t.name == "kanjilens-loopback" and t.is_alive() for t in threading.enumerate()) == 1
    stuck.set()
