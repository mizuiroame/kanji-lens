"""The toolbar: Settings and Help stay in sight however narrow the window (they used to hide behind »)."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from .test_hover import qapp, window  # noqa: F401 (fixtures)


def _shown(win, text):
    action = next(a for a in win.findChildren(type(win.update_action)) if a.text() == text)
    bar = win.options_bar if action in win.options_bar.actions() else win.main_bar
    widget = bar.widgetForAction(action)
    return widget is not None and widget.isVisible() and bar.rect().contains(widget.geometry())


def _sized(win, width):
    win.show()
    win.resize(width, 700)
    QApplication.processEvents()


def test_wide_the_toolbar_is_one_row(window):  # noqa: F811
    _sized(window, window.toolbar_width() + 40)
    assert window.toolBarBreak(window.options_bar) is False
    assert _shown(window, "Settings") and _shown(window, "Help") and _shown(window, "Hover")


def test_narrow_the_options_go_to_a_second_row_with_settings_and_help(window):  # noqa: F811
    _sized(window, window.main_bar.sizeHint().width() + 40)  # room for the first row only
    assert window.toolBarBreak(window.options_bar) is True
    assert _shown(window, "Settings") and _shown(window, "Help") and _shown(window, "Hover")
    _sized(window, window.toolbar_width() + 40)  # wide again: one row
    assert window.toolBarBreak(window.options_bar) is False


def test_it_opens_wide_enough_for_the_whole_toolbar_when_the_screen_has_room(window):  # noqa: F811
    window.place_on_screen()
    room = window.screen().availableGeometry().width()
    assert window.width() >= min(window.toolbar_width(), room - 100)
    assert window.toolBarArea(window.options_bar) == Qt.ToolBarArea.TopToolBarArea


def test_the_window_never_gets_narrower_than_settings_and_help(window):  # noqa: F811
    window.place_on_screen()
    first_row = window.main_bar.sizeHint().width()
    _sized(window, 300)
    if first_row < window.screen().availableGeometry().width() - 100:
        assert _shown(window, "Settings") and _shown(window, "Help") and _shown(window, "Hover")
    else:  # a screen narrower than the first row (the tests' one): as wide as the screen lets it be
        assert window.width() >= window.screen().availableGeometry().width() - 100
