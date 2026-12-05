"""0.6: the settings window, the first-start tour and the update notice, in the main window."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from kanjilens import config, ocr, updates
from kanjilens.config import Settings
from kanjilens.reader import Reader
from kanjilens.study import StudyStore
from kanjilens.ui.main_window import AppContext, MainWindow
from kanjilens.ui.settings_dialog import HOTKEYS, SettingsDialog
from kanjilens.ui.welcome import WelcomeDialog, tour_pages


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class FakeOcr(ocr.OcrEngine):
    def __init__(self):
        super().__init__()
        self._model = object()


@pytest.fixture
def window(qapp, tokenizer, known, dictionary):
    ctx = AppContext(Reader(tokenizer, known, dictionary), known, FakeOcr(), Settings(watch_screenshots=False))
    win = MainWindow(ctx)
    yield win
    win._bg.wait()
    win.close()


# --- the tour --------------------------------------------------------------------------------
def test_the_tour_shows_the_hotkeys_the_user_has():
    text = " ".join(page.body for page in tour_pages(Settings(hover_hotkey="<ctrl>+<shift>+<f8>")))
    assert "Ctrl+Shift+F8" in text
    assert "Ctrl+Alt+T" in text  # translate, unchanged


def test_the_tour_goes_forward_and_back(qapp):
    dialog = WelcomeDialog(Settings())
    count = len(tour_pages(Settings()))
    assert dialog.page == 0 and not dialog.back.isEnabled()
    for _ in range(count - 1):
        dialog.next.click()
    assert dialog.page == count - 1 and dialog.next.text() == "Start"
    dialog.back.click()
    assert dialog.page == count - 2


def test_the_tour_is_shown_once(window, monkeypatch):
    shown = []
    monkeypatch.setattr(WelcomeDialog, "exec", lambda self: shown.append(self) or 0)
    window.welcome_if_new()
    window.welcome_if_new()
    assert len(shown) == 1 and window.ctx.settings.welcome_shown
    window.show_welcome()  # from the Help button, always
    assert len(shown) == 2


# --- the settings window -----------------------------------------------------------------------
def test_untouched_the_dialog_gives_back_the_same_settings(qapp):
    settings = Settings(use_gpu=False, panel_width=500, study_retention=0.85, screenshot_dirs=("C:/shots",),
                        hover_hotkey="<shift>+<f8>", hotkey="")
    assert SettingsDialog(settings).settings() == settings


def test_a_hotkey_used_twice_keeps_the_dialog_open(qapp):
    dialog = SettingsDialog(Settings())
    first, second = HOTKEYS[0][0], HOTKEYS[1][0]
    dialog.set_hotkey(second, dialog.settings().__getattribute__(first))
    dialog.accept()
    assert dialog.result() != SettingsDialog.DialogCode.Accepted
    assert "twice" in dialog.problem.text()
    assert not dialog.problem.isHidden()


def test_a_hotkey_can_be_turned_off(qapp):
    dialog = SettingsDialog(Settings())
    dialog.set_hotkey("live_hotkey", "")
    assert dialog.settings().live_hotkey == ""


def test_retention_can_change_while_studying(tmp_path):
    store = StudyStore(tmp_path / "s.sqlite", retention=0.9)
    store.set_retention(0.8)
    assert store.retention == pytest.approx(0.8)
    store.close()


def test_applying_settings_reaches_the_open_views(window):
    hotkeys = []
    window.hotkeysChanged.connect(lambda: hotkeys.append(1))
    new = window.ctx.settings.with_changes(study_new_per_day=25, study_include_known=True, panel_follow=False,
                                           panel_layout="arrange", panel_side="left", translate_hotkey="<ctrl>+<alt>+y",
                                           study_retention=0.8)
    window.apply_settings(new)
    assert window.ctx.settings == new
    assert config.load() == new  # saved
    for panel in (window.study_panel, window.panel.study_panel):
        assert panel.new_per_day.value() == 25 and panel.include_known.isChecked()
    assert not window.panel.panel.follow.isChecked()
    assert window.panel.panel.layout_choice() == ("arrange", "left")
    assert "Ctrl+Alt+Y" in window.panel.panel.translate.text()
    assert window.ctx.study.retention == pytest.approx(0.8)
    assert hotkeys == [1]
    assert "Ctrl+Alt+Y" in window.panel_action.toolTip()


def test_the_gpu_takes_a_restart(window):
    window.apply_settings(window.ctx.settings.with_changes(use_gpu=False))
    assert "restart" in window.statusBar().currentMessage().lower()


# --- the update notice -----------------------------------------------------------------------
RELEASE = updates.Release("9.0.0", "https://github.com/mizuiroame/kanji-lens/releases/tag/v9.0.0")


def test_a_newer_version_shows_its_button(window):
    assert not window.update_action.isVisible()
    window.on_update_checked(RELEASE)
    assert window.update_action.isVisible() and "9.0.0" in window.update_action.text()
    assert window.ctx.settings.last_update_check == ""  # not installed yet: asked again at the next start


def test_a_version_left_for_later_is_offered_again_the_same_day(window, monkeypatch):
    calls = []
    monkeypatch.setattr(updates, "fetch_newest", lambda: calls.append(1) or RELEASE)
    window.update_settings(check_updates=True, last_update_check="")
    for _start in range(2):
        window.update_action.setVisible(False)  # as a KanjiLens just opened
        window.check_for_updates()
        window._bg.wait()
        QApplication.processEvents()
        assert window.update_action.isVisible()
    assert calls == [1, 1]


def test_the_same_version_shows_nothing(window):
    window.on_update_checked(updates.Release(updates.__version__, RELEASE.url))
    assert not window.update_action.isVisible()
    assert window.ctx.settings.last_update_check  # up to date: not asked again today


def test_the_check_runs_once_a_day_and_only_when_wanted(window, monkeypatch):
    calls = []
    monkeypatch.setattr(updates, "fetch_newest", lambda: calls.append(1) or None)
    window.update_settings(check_updates=False)
    window.check_for_updates()
    window.update_settings(check_updates=True, last_update_check="")
    window.check_for_updates()
    window._bg.wait()
    QApplication.processEvents()
    window.check_for_updates()  # already today
    window._bg.wait()
    assert calls == [1]


# --- after the review ---------------------------------------------------------------------------
def test_hand_written_hotkeys_come_back_as_they_were(qapp):
    settings = Settings(hover_hotkey="<Alt>+<Ctrl>+H", live_hotkey="<ctrl>+<alt>", hotkey="<ctrl>+<alt>+<left>",
                        study_hotkey="h")
    dialog = SettingsDialog(settings)
    assert dialog.settings() == settings


def test_an_old_bad_hotkey_does_not_block_other_changes(qapp):
    dialog = SettingsDialog(Settings(study_hotkey="h"))
    dialog.use_gpu.setChecked(False)
    dialog.accept()
    assert dialog.result() == SettingsDialog.DialogCode.Accepted


def test_a_gpu_change_leaves_the_study_card_alone(window, monkeypatch):
    calls = []
    monkeypatch.setattr(type(window.study_panel), "set_options", lambda *a: calls.append(a))
    window.apply_settings(window.ctx.settings.with_changes(use_gpu=False))
    assert calls == []


def test_a_width_set_while_the_panel_is_open_survives_closing_it(window):
    window.panel._place()
    window.panel.panel.show()
    window.apply_settings(window.ctx.settings.with_changes(panel_width=640))
    window.panel.panel.close()
    assert window.ctx.settings.panel_width == 640


def test_offline_nothing_is_recorded(window, monkeypatch):
    def offline():
        raise OSError("no network")

    monkeypatch.setattr(updates, "fetch_newest", offline)
    window.update_settings(check_updates=True, last_update_check="")
    window.check_for_updates()
    window._bg.wait()
    QApplication.processEvents()
    assert window.ctx.settings.last_update_check == ""
    window.check_for_updates()  # may ask again
    window._bg.wait()
    QApplication.processEvents()


def test_the_voice_of_the_words_can_be_chosen_and_listened_to(qapp):
    heard = []
    voices = [("jaJP_Ayumi", "Ayumi"), ("jaJP_Ichiro", "Ichiro")]
    dialog = SettingsDialog(Settings(), voices=voices, listen=heard.append)
    box = dialog.voice_box
    assert [box.itemText(i) for i in range(box.count())] == ["The first Japanese voice", "Ayumi", "Ichiro"]
    box.setCurrentIndex(box.findData("jaJP_Ichiro"))
    dialog.listen_button.click()
    assert heard == ["jaJP_Ichiro"] and dialog.settings().speech_voice == "jaJP_Ichiro"


def test_without_japanese_voices_there_is_nothing_to_listen_to(qapp):
    dialog = SettingsDialog(Settings(speech_voice="jaJP_Gone"))
    assert not dialog.listen_button.isEnabled()
    assert dialog.settings().speech_voice == "jaJP_Gone"  # kept as it was, the voice may come back


def test_a_voice_no_longer_installed_cannot_be_listened_to(qapp):
    dialog = SettingsDialog(Settings(speech_voice="jaJP_Gone"), voices=[("jaJP_Ayumi", "Ayumi")], listen=print)
    assert not dialog.listen_button.isEnabled()  # it would say it with another voice
    dialog.voice_box.setCurrentIndex(dialog.voice_box.findData("jaJP_Ayumi"))
    assert dialog.listen_button.isEnabled()
