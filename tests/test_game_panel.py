"""The game panel: a card for each line of the game, Translate, and the words of a card."""

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication

from kanjilens.ui import panel_session

from .test_hover import TEXT, FakeTarget, qapp, settle, window  # noqa: F401 (fixtures)

LONGER = TEXT + "でも雨だ。"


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
    yield session
    session.stop()


def _cards(session):
    return [session.deck.card(card_id) for card_id in session.views]


def _content(session, text):
    card = session.deck.find(text)
    return session.views[card.id].content


def test_a_line_of_the_game_becomes_a_card(panel, window):  # noqa: F811
    settle(window)
    _process(window)
    assert [c.text for c in _cards(panel)] == [TEXT]
    content = _content(panel, TEXT)
    assert content.translation == "I want to go to Japan." and content.translated
    assert [w.word.lemma for w in content.words][:3] == ["日本", "に", "行く"]
    assert content.notes and len(content.notes) <= 3
    assert content.study and all(window.ctx.reader.analyze(TEXT).words[i].word.lemma == lemma for i, lemma in content.study)


def test_a_line_still_being_typed_stays_one_card(panel, window):  # noqa: F811
    panel._on_text_read((TEXT,))
    panel._on_text_read((LONGER,))
    _process(window)
    assert [c.text for c in _cards(panel)] == [LONGER]


def test_translate_makes_a_card_also_for_what_was_already_there(panel, window):  # noqa: F811
    panel.panel.follow.setChecked(False)
    settle(window)
    assert _cards(panel) == []  # not following the game
    panel.translate()
    _process(window)
    cards = _cards(panel)
    assert [c.text for c in cards] == [TEXT] and cards[0].manual
    panel.translate()  # again: the same card, shown again
    _process(window)
    assert len(_cards(panel)) == 1
    assert window.ctx.settings.panel_follow is False


def test_translate_with_hover_off_starts_it(window, monkeypatch):  # noqa: F811
    picked = []

    def pick():
        picked.append(1)
        window.hover.start(FakeTarget())

    monkeypatch.setattr(window, "toggle_hover", pick)
    window.panel.translate()
    assert window.panel.visible and picked == [1] and window.panel._want_screen
    window.panel.panel.close()
    assert not window.hover.active  # the panel started it
    window.panel.stop()


def test_a_word_of_a_card_goes_to_study_with_its_sentence_and_picture(panel, window):  # noqa: F811
    settle(window)
    _process(window)
    card = _cards(panel)[0]
    index, lemma = _content(panel, TEXT).study[0]
    panel.study(card.id, index)
    _process(window)
    studied = window.ctx.study.card(lemma)
    assert studied is not None and studied.sentence == TEXT and studied.translation == "I want to go to Japan."
    assert window.ctx.study.image(lemma)  # the game when the line was read
    content = _content(panel, TEXT)
    assert lemma in content.studying and (index, lemma) in content.study  # the button stays, as done
    assert panel.panel.tabs.tabText(1).startswith("Study (")


def test_delete_and_a_late_translation(panel, window, monkeypatch):  # noqa: F811
    jobs = []
    monkeypatch.setattr(window._bg, "run", lambda fn, done, failed: jobs.append((fn, done)))
    panel._on_text_read((TEXT,))
    panel._translate_waiting()
    card = _cards(panel)[0]
    panel.delete(card.id)
    assert _cards(panel) == [] and panel.panel.empty.isVisibleTo(panel.panel)
    for fn, done in jobs:
        done(fn())  # the answer comes after the card is gone: nothing to update, nothing breaks


def test_editing_a_card_reads_and_translates_it_again(panel, window, monkeypatch):  # noqa: F811
    panel._on_text_read((TEXT,))
    _process(window)
    card = _cards(panel)[0]
    monkeypatch.setattr(panel_session.QInputDialog, "getMultiLineText", staticmethod(lambda *a, **k: ("猫が好きだ。", True)))
    panel._edit(card.id)
    _process(window)
    content = _content(panel, "猫が好きだ。")
    assert content.words[0].word.lemma == "猫" and content.translated


def test_a_word_shows_its_meaning_and_has_a_menu(panel, window, monkeypatch):  # noqa: F811
    panel._on_text_read((TEXT,))
    _process(window)
    card = _cards(panel)[0]
    index = next(i for i, w in enumerate(_content(panel, TEXT).words) if w.word.lemma == "行く")
    panel._show_word(card.id, index, QPoint(100, 100))
    assert panel.word_card.isVisible() and "to go" in panel.word_card.header.text()
    shown = []

    class Menu:
        def __init__(self, menu):
            self.menu = menu

        def exec(self, pos):
            shown.append([a.text() for a in self.menu.actions()])

        def deleteLater(self):
            self.menu.deleteLater()

    build = panel_session.word_menu.build
    monkeypatch.setattr(panel_session.word_menu, "build", lambda *args: Menu(build(*args)))
    panel._word_menu(card.id, index, QPoint(100, 100))
    assert shown and any("行く" in text for text in shown[0])


def test_known_words_change_the_cards(panel, window):  # noqa: F811
    panel._on_text_read((TEXT,))
    _process(window)
    _, lemma = _content(panel, TEXT).study[0]
    window.learning.toggle_word(lemma)
    _process(window)
    assert lemma not in [lem for _, lem in _content(panel, TEXT).study]


def test_study_keeps_counting_after_the_panel_is_opened_again(panel, window):  # noqa: F811
    assert panel.study_panel._timer.isActive()
    panel.panel.close()
    assert not panel.study_panel._timer.isActive()
    panel.open()
    assert panel.study_panel._timer.isActive()


def test_closing_the_panel_leaves_hover_on_when_the_panel_did_not_start_it(panel, window):  # noqa: F811
    assert window.hover.active  # started before the panel opened
    panel.panel.close()
    assert window.hover.active


def test_a_cancelled_window_choice_waits_for_nothing(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(window, "toggle_hover", lambda: None)  # the picker was cancelled
    window.panel.translate()
    assert not window.panel._want_screen
    window.panel.translate()  # the panel is open, hover still off: one more chance to pick
    assert not window.panel._want_screen
    window.panel.stop()


def test_a_deleted_card_stays_deleted_while_its_line_is_typed(panel, window):  # noqa: F811
    panel._on_text_read((TEXT[:4],))
    card = _cards(panel)[0]
    panel.delete(card.id)
    panel._on_text_read((TEXT,))
    assert _cards(panel) == []


def test_marking_a_name_translates_again_only_the_newest_cards(panel, window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(panel_session, "RETRANSLATE_NEWEST", 2)
    for n in range(4):
        panel._on_text_read((f"セリフ番号{n}です。",))
    asked = []
    monkeypatch.setattr(window.translations, "request", asked.append)
    panel._waiting.clear()
    panel._on_names_changed()
    panel._translate_waiting()
    assert asked == ["セリフ番号3です。", "セリフ番号2です。"]


def test_the_reader_button_opens_the_line_in_the_main_window(panel, window):  # noqa: F811
    panel._on_text_read((TEXT,))
    card = _cards(panel)[0]
    panel._to_reader(card.id)
    assert window.current_analysis().text == TEXT
    assert window.isVisible()


def test_the_main_window_makes_way_for_the_panel(window, monkeypatch):  # noqa: F811
    window.show()
    monkeypatch.setattr(window, "toggle_hover", lambda: window.hover.start(FakeTarget()))
    window.panel.open()
    assert window.isMinimized()  # also after a window was picked
    window.showNormal()
    window.panel.panel.close()
    window.hover.start(FakeTarget())  # hover from the main window, panel closed: nothing moves
    assert not window.isMinimized()
    window.panel.open()  # hover already on
    assert window.isMinimized()
    window.panel.stop()



def test_choosing_an_area_does_not_bring_the_main_window_back(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(window, "toggle_hover", lambda: None)
    window.show()
    window.panel.open()
    window.capture._restore_after_capture()  # the area was chosen
    assert window.isMinimized()
    window.panel.stop()


def test_the_panel_docks_to_a_game_window_and_gives_it_back(window, monkeypatch):  # noqa: F811
    from kanjilens.ui.targets import WindowTarget

    from .test_panel_dock import FakeGame

    game = FakeGame(QRect(300, 200, 1280, 720))
    monkeypatch.setattr(panel_session, "Win32Game", lambda handle: game)
    monkeypatch.setattr(window, "toggle_hover", lambda: window.hover.start(WindowTarget(1, "Game")))
    monkeypatch.setattr(window.hover, "scan", lambda: None)
    session = window.panel
    session.open()
    assert session.dock.active
    chosen = next(a for a in session.panel._layouts.actions() if a.data() == "arrange")
    chosen.trigger()
    assert window.ctx.settings.panel_layout == "arrange" and game.moves
    session.panel.close()
    assert game.rect == QRect(300, 200, 1280, 720) and not session.dock.active
    window.hover.stop()
    session.stop()


def test_an_area_of_the_screen_has_no_window_to_dock_to(panel):
    assert not panel.dock.active  # FakeTarget is an area, not a window
