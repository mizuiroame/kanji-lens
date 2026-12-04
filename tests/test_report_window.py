"""Reporting from the hover (Ctrl+Alt+R) and from a card of the game panel."""

from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea

from kanjilens.game_cards import LineCard
from kanjilens.scene.detect import Box
from kanjilens.scene.layout import Scene, TextLine
from kanjilens.ui import report_flow
from kanjilens.ui.report_dialog import TITLE_BAR_PX, ReportDialog

from .test_hover import qapp, window  # noqa: F401 (fixtures)

GAME = Image.new("RGB", (800, 300), "black")
SCENE = Scene.from_lines([TextLine(Box(100, 100, 700, 150), "日本へ行く。")])


def _hovering(window):  # noqa: F811
    window.hover._take_scene(SCENE, QRect(200, 100, 800, 300), 1.0, GAME)
    window.hover._last_shown = (SCENE.paragraphs[0], 0, QPoint(0, 0))


def test_the_hover_report_has_the_word_its_line_and_the_game(window):  # noqa: F811
    _hovering(window)
    found = report_flow.from_hover(window)
    assert found is not None
    report, picture = found
    assert report.text == "日本へ行く。" and report.word.startswith("日本")
    assert report.boxes == ((100, 100, 700, 150),) and report.picture_size == (800, 300)
    assert picture is GAME and report.devices.startswith("Reading: ")


def test_with_nothing_read_there_is_nothing_to_report(window):  # noqa: F811
    assert report_flow.from_hover(window) is None


def test_a_card_is_reported_with_the_game_when_its_line_is_still_there(window):  # noqa: F811
    _hovering(window)
    report, picture = report_flow.from_card(window, LineCard(1, "日本へ行く。"))
    assert report.text == "日本へ行く。" and picture is GAME and report.boxes
    gone, picture = report_flow.from_card(window, LineCard(2, "もう見えない。", picture=None))
    assert picture is None and gone.boxes == ()


def test_the_dialog_sends_what_it_shows_and_keeps_a_copy(window, tmp_path):  # noqa: F811
    _hovering(window)
    report, picture = report_flow.from_hover(window)
    opened = []
    dialog = ReportDialog(report, picture, window, folder=tmp_path / "reports", open_url=opened.append)
    dialog.set_problem("translation")
    dialog.expected.setPlainText("I go to Japan.")
    assert "I go to Japan." in dialog.preview.toPlainText()
    dialog.send()
    query = parse_qs(urlsplit(opened[0]).query)
    assert "I go to Japan." in query["body"][0] and "Ctrl+V" in query["body"][0]
    assert not QApplication.clipboard().image().isNull()  # the game, ready to paste
    saved = dialog.saved
    assert (saved / "game.png").exists() and "I go to Japan." in (saved / "report.md").read_text(encoding="utf-8")


def test_the_picture_can_be_left_out(window, tmp_path):  # noqa: F811
    _hovering(window)
    report, picture = report_flow.from_hover(window)
    opened = []
    dialog = ReportDialog(report, picture, window, folder=tmp_path / "reports", open_url=opened.append)
    dialog.with_picture.setChecked(False)
    dialog.send()
    assert "Ctrl+V" not in parse_qs(urlsplit(opened[0]).query)["body"][0]
    assert not (dialog.saved / "game.png").exists()


def test_the_hotkey_reports_what_the_hover_shows(window, monkeypatch):  # noqa: F811
    shown = []
    monkeypatch.setattr(window, "report_problem", shown.append)
    _hovering(window)
    window.reportHotkeyPressed.emit()
    QApplication.processEvents()
    assert shown and shown[0][0].text == "日本へ行く。"


def test_with_nothing_to_report_it_says_so(window):  # noqa: F811
    window.report_problem(None)
    assert "Nothing" in window.statusBar().currentMessage()


def test_each_card_of_the_panel_can_be_reported(window, monkeypatch):  # noqa: F811
    from kanjilens.ui.game_card_view import GameCardView

    shown = []
    monkeypatch.setattr(window, "report_problem", shown.append)
    window.panel.deck, card = window.panel.deck.add("日本へ行く。")
    view = GameCardView(card.id)
    view.reportRequested.connect(window.panel.report)
    view.reportRequested.emit(card.id)
    assert shown and shown[0][0].text == "日本へ行く。"


def test_the_report_hotkey_is_in_the_settings():
    from kanjilens.config import Settings
    from kanjilens.ui.settings_dialog import HOTKEYS

    assert Settings().report_hotkey == "<ctrl>+<alt>+r"
    assert "report_hotkey" in dict(HOTKEYS)


def test_the_preview_is_exactly_what_is_sent(window, tmp_path):  # noqa: F811
    _hovering(window)
    report, picture = report_flow.from_hover(window)
    opened = []
    dialog = ReportDialog(report._replace(text="長" * 3000), picture, window, folder=tmp_path / "reports", open_url=opened.append)
    dialog.send()
    assert parse_qs(urlsplit(opened[0]).query)["body"][0] == dialog.preview.toPlainText()


def test_the_game_window_title_can_be_left_out(window, tmp_path):  # noqa: F811
    _hovering(window)
    report, picture = report_flow.from_hover(window)
    opened = []
    dialog = ReportDialog(report._replace(game="secret.docx - Word"), picture, window, folder=tmp_path / "reports",
                          open_url=opened.append)
    assert "secret.docx" in dialog.preview.toPlainText()
    dialog.with_title.setChecked(False)
    dialog.send()
    assert "secret.docx" not in opened[0] and "secret.docx" not in dialog.preview.toPlainText()


def test_when_the_copy_cannot_be_kept_the_issue_still_opens(window, tmp_path):  # noqa: F811
    _hovering(window)
    report, picture = report_flow.from_hover(window)
    blocked = tmp_path / "file"
    blocked.write_text("not a folder")
    opened = []
    dialog = ReportDialog(report, picture, window, folder=blocked, open_url=opened.append)
    dialog.send()
    assert opened and dialog.saved is None


def test_when_the_browser_does_not_open_the_user_is_told(window, tmp_path):  # noqa: F811
    _hovering(window)
    report, picture = report_flow.from_hover(window)
    dialog = ReportDialog(report, picture, window, folder=tmp_path / "reports", open_url=lambda url: False)
    dialog.send()
    assert dialog.opened is False


def test_a_second_hotkey_press_does_not_open_a_second_window(window, monkeypatch):  # noqa: F811
    opened = []

    class Dialog:
        DialogCode = ReportDialog.DialogCode

        def __init__(self, *args):
            opened.append(self)
            self.opened = True

        def exec(self):
            window.report_problem(report_flow.from_hover(window))  # the hotkey, again, while it is open
            return 0

    monkeypatch.setattr("kanjilens.ui.main_window.ReportDialog", Dialog)
    _hovering(window)
    window.report_problem(report_flow.from_hover(window))
    assert len(opened) == 1


def test_a_card_with_a_broken_picture_is_reported_without_it(window):  # noqa: F811
    report, picture = report_flow.from_card(window, LineCard(3, "もう見えない。", picture=b"not a jpeg"))
    assert picture is None and report.text == "もう見えない。"


def test_the_hover_report_uses_the_picture_the_word_was_read_from(window):  # noqa: F811
    _hovering(window)
    window.hover._shown_image = older = Image.new("RGB", (640, 200))
    report, picture = report_flow.from_hover(window)
    assert picture is older and report.picture_size == (640, 200)


def test_the_scrolling_area_takes_no_keyboard_focus(window, tmp_path):  # noqa: F811
    _hovering(window)
    report, picture = report_flow.from_hover(window)
    dialog = ReportDialog(report, picture, window, folder=tmp_path / "reports", open_url=lambda url: True)
    assert dialog.findChild(QScrollArea).focusPolicy() == Qt.FocusPolicy.NoFocus


@pytest.mark.parametrize("screen", [
    QRect(0, 0, 1536, 816),  # issue #1: 1920x1080 at 125 %, less the taskbar
    QRect(0, 0, 1024, 552),
    QRect(1920, 0, 1280, 672),  # a second monitor
])
def test_the_whole_dialog_and_its_buttons_fit_on_the_screen(window, tmp_path, screen):  # noqa: F811
    _hovering(window)
    report, _ = report_flow.from_hover(window)
    dialog = ReportDialog(report, Image.new("RGB", (964, 918)), window, folder=tmp_path / "reports",
                          open_url=lambda url: True)
    dialog.show()
    dialog.fit_into(screen)
    QApplication.processEvents()
    frame = dialog.geometry()
    assert screen.contains(frame)
    assert frame.top() - screen.top() >= TITLE_BAR_PX  # the title bar stays reachable
    for button in dialog.findChildren(QPushButton):
        assert button.isVisible()
        assert dialog.rect().contains(QRect(button.mapTo(dialog, QPoint(0, 0)), button.size()))
    dialog.close()
