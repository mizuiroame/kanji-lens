"""0.8: the Progress tab, and what hover, the panel and the reader record for it."""

from PySide6.QtWidgets import QApplication

from kanjilens.progress import LOOKUP_GAP_S
from kanjilens.study import Context

from .test_hover import TEXT, FakeTarget, point_at, qapp, settle, window  # noqa: F401 (fixtures)


def _progress_tab(win):
    win.show()
    win.tabs.setCurrentWidget(win.progress_panel)
    QApplication.processEvents()
    return win.progress_panel


def test_lines_read_in_the_game_are_counted_once(window):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window, scans=3)
    window.progress.flush()  # as when the line has stayed a moment
    today = window.ctx.progress.days(1)[-1]
    assert today.lines == 1 and today.words == 1  # 行きたい; 日本 is a name, not a word to know


def test_a_word_looked_at_for_a_moment_is_a_look_up(window, monkeypatch):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    window.progress.commit()  # as when the card has stayed on it
    often = window.ctx.progress.often_looked_up(min_times=1)
    assert [(o.lemma, o.sentence) for o in often] == [("行く", TEXT)]


def test_a_word_only_passed_over_is_not(window, monkeypatch):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("日"))
    point_at(monkeypatch, window, TEXT.index("行"))  # before the first one counted
    window.progress.commit()
    assert [o.lemma for o in window.ctx.progress.often_looked_up(min_times=1)] == ["行く"]


def test_the_word_tab_counts_as_a_look_up(window):  # noqa: F811
    window.show_text(TEXT)
    window.show_word(next(i for i, aw in enumerate(window._analysis.words) if aw.word.lemma == "日本"))
    assert [o.lemma for o in window.ctx.progress.often_looked_up(min_times=1)] == ["日本"]


def test_the_tab_shows_today_the_last_two_weeks_and_jlpt(window):  # noqa: F811
    window.ctx.progress.read(TEXT, words=4, understood=1)
    panel = _progress_tab(window)
    assert panel.tiles["lines"].text() == "1"
    assert len(panel.chart.days) == 14 and panel.chart.days[-1].lines == 1
    assert set(panel.meters) == {5, 4, 3, 2, 1}
    assert "25%" in panel.tiles["understood"].text()


def _looked_up_three_times(progress, lemma, start):
    progress._conn.executemany("INSERT INTO progress_lookups(lemma, looked, sentence, start) VALUES (?, ?, ?, ?)",
                               [(lemma, 1e12 + i * (LOOKUP_GAP_S + 1), TEXT, start) for i in range(3)])


def test_a_word_looked_up_often_can_be_studied_with_its_sentence(window):  # noqa: F811
    _looked_up_three_times(window.ctx.progress, "行く", TEXT.index("行"))
    panel = _progress_tab(window)
    assert [b.property("lemma") for b in panel.suggestion_buttons] == ["行く"]
    panel.suggestion_buttons[0].click()
    card = window.ctx.study.card("行く")
    assert card is not None and card.sentence == TEXT and card.start == TEXT.index("行")
    assert panel.suggestion_buttons == []  # studied now: no longer suggested


def test_known_and_studied_words_are_not_suggested(window):  # noqa: F811
    _looked_up_three_times(window.ctx.progress, "日本", 0)
    _looked_up_three_times(window.ctx.progress, "行く", 3)
    window.ctx.known.add_word("日本")
    window.ctx.study.add("行く", Context(TEXT, 3))
    panel = _progress_tab(window)
    assert panel.suggestion_buttons == []


# --- review of 0.8 ------------------------------------------------------------------------------------------
def test_text_typed_letter_by_letter_is_one_line_read(window):  # noqa: F811
    for text in ("今日はいい", "今日はいい天気", "今日はいい天気ですね。"):
        window.progress.read((text,))
    window.progress.flush()
    assert window.ctx.progress.days(1)[-1].lines == 1
    rows = window.ctx.progress._conn.execute("SELECT text FROM progress_lines").fetchall()
    assert rows == [("今日はいい天気ですね。",)]


def test_buttons_and_labels_are_no_lines(window):  # noqa: F811
    window.progress.read(("はい", "OK"))
    window.progress.flush()
    assert window.ctx.progress.days(1)[-1].lines == 0


def test_a_word_left_before_the_moment_is_not_a_look_up(window, monkeypatch):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    window.hover._hide_card()  # the mouse went elsewhere
    window.progress._dwelt()
    assert window.ctx.progress.often_looked_up(min_times=1) == []


def _panel_progress_tab(win):
    game = win.panel.panel
    game.show()
    game.tabs.setCurrentWidget(win.panel.progress_panel)
    QApplication.processEvents()
    return win.panel.progress_panel


def test_the_game_panel_has_a_progress_tab_too(window):  # noqa: F811
    tabs = window.panel.panel.tabs
    assert [tabs.tabText(i) for i in range(tabs.count())][-1] == "Progress"
    window.ctx.progress.read(TEXT, words=4, understood=1)
    panel = _panel_progress_tab(window)  # opening the tab shows what is there now
    assert panel.tiles["lines"].text() == "1"


def test_the_game_panel_progress_follows_what_is_read(window):  # noqa: F811
    panel = _panel_progress_tab(window)
    window.ctx.progress.read(TEXT, words=4, understood=1)
    window._refresh_progress()  # as when the recorder says something changed
    assert panel.tiles["lines"].text() == "1"


def test_a_word_looked_up_often_can_be_studied_from_the_game_panel(window):  # noqa: F811
    _looked_up_three_times(window.ctx.progress, "行く", TEXT.index("行"))
    panel = _panel_progress_tab(window)
    panel.suggestion_buttons[0].click()
    assert window.ctx.study.card("行く") is not None
    assert panel.suggestion_buttons == [] and window.progress_panel.suggestion_buttons == []


def test_marking_a_word_known_redraws_the_progress_on_view(window):  # noqa: F811
    _looked_up_three_times(window.ctx.progress, "行く", TEXT.index("行"))
    panel, main = _panel_progress_tab(window), _progress_tab(window)
    window.ctx.known.add_word("行く")
    window.learning.knownChanged.emit()
    assert panel.suggestion_buttons == [] and main.suggestion_buttons == []
