"""Hover and the game panel together: the card of the line under the mouse, the English word it became,
and a word card that goes away when it is no longer wanted."""

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from kanjilens.ui import panel_session

from .test_hover import TEXT, FakeTarget, point_at, qapp, settle, window  # noqa: F401 (fixtures)


def _process(win):
    for _ in range(3):
        win.background.wait()
        QApplication.processEvents()


@pytest.fixture
def panel(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(panel_session, "STABLE_MS", 0)
    session = window.panel
    session._stable.setInterval(0)
    window.hover.start(FakeTarget())
    session.open()
    settle(window)
    _process(window)
    yield session
    session.stop()


def _view(session):
    return session.views[session.deck.find(TEXT).id]


def test_hovering_a_word_in_the_game_marks_it_in_its_card(panel, window, monkeypatch):  # noqa: F811
    point_at(monkeypatch, window, TEXT.index("日"))
    content = _view(panel).content
    assert content.words[content.focus].word.lemma == "日本"
    start, end = content.highlight
    assert content.translation[start:end] == "Japan"
    assert _view(panel).ruby.selected_index() == content.focus
    assert "Japan</span>" in _view(panel).translation.text()


def test_the_mark_moves_with_the_mouse(panel, window, monkeypatch):  # noqa: F811
    point_at(monkeypatch, window, TEXT.index("日"))
    point_at(monkeypatch, window, TEXT.index("行"))
    content = _view(panel).content
    assert content.words[content.focus].word.lemma == "行く"
    start, end = content.highlight
    assert content.translation[start:end] == "go"


def test_the_hover_card_marks_the_english_word_too(panel, window, monkeypatch):  # noqa: F811
    point_at(monkeypatch, window, TEXT.index("日"))
    assert "Japan</span>" in window.hover.card.translation.text()


def test_the_same_text_read_again_does_not_draw_the_card_again(panel, window, monkeypatch):  # noqa: F811
    point_at(monkeypatch, window, TEXT.index("日"))
    shown = []
    monkeypatch.setattr(window.hover.card, "show_word", lambda *a: shown.append(a))
    settle(window, scans=3)
    point_at(monkeypatch, window, TEXT.index("日"))
    assert shown == []


def _click_word(session, view):
    rect = view.ruby.word_rect(0)
    view.ruby.wordActivated.emit(0)
    QApplication.processEvents()
    return rect


def test_a_word_card_of_the_panel_goes_when_hover_shows_another(panel, window, monkeypatch):  # noqa: F811
    _click_word(panel, _view(panel))
    assert panel.word_card.isVisible()
    point_at(monkeypatch, window, TEXT.index("行"))
    assert not panel.word_card.isVisible()


def test_a_word_card_of_the_panel_goes_on_a_click_elsewhere(panel, window):  # noqa: F811
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    _click_word(panel, _view(panel))
    press = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(2, 2), QPointF(2, 2),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(panel.panel.status, press)
    assert not panel.word_card.isVisible()


def test_a_word_card_of_the_panel_goes_when_the_mouse_leaves_the_panel(panel, window, monkeypatch):  # noqa: F811
    _click_word(panel, _view(panel))
    far = panel.panel.frameGeometry().bottomRight() + QPoint(500, 500)
    monkeypatch.setattr("kanjilens.ui.panel_session.QCursor.pos", staticmethod(lambda: far))
    panel._check_word_card()
    assert not panel.word_card.isVisible()


def test_in_a_repeated_sentence_the_meaning_is_marked_where_the_word_is(panel, window):  # noqa: F811
    twice = TEXT + TEXT
    panel._on_text_read((twice,))
    _process(window)
    panel._follow_hover(twice, 0, len(TEXT))  # 日本 of the second sentence
    content = panel.views[panel.deck.find(twice).id].content
    start, end = content.highlight
    assert content.translation[start:end] == "Japan" and start > len("I want to go to Japan.")


def test_the_card_of_exactly_that_line_is_chosen(panel, window):  # noqa: F811
    panel._on_text_read(("あ" + TEXT,))
    _process(window)
    panel._follow_hover(TEXT, 0, 0)
    assert panel._focus == (panel.deck.find(TEXT).id, 0)


def test_hovering_the_newest_card_follows_the_bottom_again(panel):
    view = _view(panel)
    panel.panel._stick_to_bottom, panel.panel._left_for_hover = False, True
    panel.panel.show_hovered(view)
    assert panel.panel._stick_to_bottom and not panel.panel._left_for_hover


def test_the_hover_card_keeps_off_the_panel(panel, window, monkeypatch):  # noqa: F811
    from PySide6.QtCore import QRect

    panel.panel.setGeometry(QRect(500, 0, 300, 780))  # at the right of the 800 px wide test screen
    QApplication.processEvents()
    point_at(monkeypatch, window, TEXT.index("行"))
    card = window.hover.card
    assert card.isVisible()
    assert not card.frameGeometry().intersects(panel.panel.frameGeometry())


def test_with_the_panel_closed_the_card_has_the_whole_screen(panel, window, monkeypatch):  # noqa: F811
    panel.panel.close()
    point_at(monkeypatch, window, TEXT.index("行"))
    assert window.hover.card.width() > 500


def test_the_free_area_is_beside_the_panel_or_the_whole_screen():
    from PySide6.QtCore import QRect

    from kanjilens.ui.hover_popup import free_area

    screen = QRect(0, 0, 2560, 1400)
    panel_right = QRect(2140, 0, 420, 1400)
    assert free_area(screen, panel_right, 900).right() < panel_right.left()
    assert free_area(screen, None, 900) == screen
    assert free_area(screen, QRect(3000, 0, 400, 1400), 900) == screen  # on another screen
    assert free_area(screen, QRect(100, 0, 2400, 1400), 900) == screen  # no room beside it
    both = QRect(1000, 0, 400, 1400)
    assert free_area(screen, both, 1800).left() > both.right()  # the side the word is on


def test_the_free_area_edges_are_exact():
    from PySide6.QtCore import QRect

    from kanjilens.ui.hover_popup import free_area

    screen = QRect(0, 0, 2560, 1400)
    assert free_area(screen, QRect(2140, 0, 420, 1400), 900) == QRect(0, 0, 2132, 1400)
    assert free_area(screen, QRect(0, 0, 420, 1400), 900) == QRect(428, 0, 2132, 1400)


def test_with_little_room_the_card_covers_the_game_rather_than_the_panel():
    from PySide6.QtCore import QRect

    from kanjilens.ui.hover_popup import HARD_FLOOR_PX, free_area

    screen = QRect(0, 0, 1000, 800)
    narrow = free_area(screen, QRect(500, 0, 500, 800), 200, min_room=600)
    assert narrow == QRect(0, 0, 492, 800)  # below the minimum, still beside the panel
    assert free_area(screen, QRect(HARD_FLOOR_PX - 50, 0, 1000, 800), 200, min_room=600) == screen  # no room at all


def test_a_minimised_panel_is_not_kept_clear(panel):
    panel.panel.showMinimized()
    QApplication.processEvents()
    assert panel._panel_area() is None or not panel.panel.isMinimized()
