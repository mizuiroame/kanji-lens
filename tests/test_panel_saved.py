"""0.7: the cards of the game panel are still there after KanjiLens is closed and opened again."""

import pytest
from PySide6.QtWidgets import QApplication

from kanjilens.ui import panel_session
from kanjilens.ui.panel_session import PanelSession

from .test_hover import TEXT, FakeTarget, qapp, settle, window  # noqa: F401 (fixtures)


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


def test_a_line_read_is_kept_on_disk(panel, window):  # noqa: F811
    assert [c.text for c in window.ctx.cards.deck().cards] == [TEXT]


def test_a_correction_and_a_removal_are_kept(panel, window):  # noqa: F811
    card = panel.deck.find(TEXT)
    panel._replace_text(card.id, "東京に行きたい。")
    assert [c.text for c in window.ctx.cards.deck().cards] == ["東京に行きたい。"]
    panel.delete(card.id)
    assert window.ctx.cards.deck().cards == ()


def test_the_next_session_shows_the_cards_again(panel, window):  # noqa: F811
    panel.stop()
    again = PanelSession(window)
    again.open()
    _process(window)
    assert [again.deck.card(i).text for i in again.views] == [TEXT]
    content = next(iter(again.views.values())).content
    assert content is not None and content.text == TEXT
    again.stop()


def test_clear_removes_every_card_here_and_on_disk(panel, window):  # noqa: F811
    panel.clear()
    assert panel.views == {} and panel.deck.cards == ()
    assert window.ctx.cards.deck().cards == ()
    assert not panel.panel.empty.isHidden()


def test_without_the_disk_the_panel_still_works(panel, window, monkeypatch):  # noqa: F811
    import sqlite3

    def locked(*args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(window.ctx.cards, "add", locked)
    panel._on_text_read(("東京に行きたい。",))
    _process(window)
    assert "東京に行きたい。" in [panel.deck.card(i).text for i in panel.views]
