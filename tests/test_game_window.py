"""The main window while hover mode reads a game: text log, reader, toggles and known levels."""

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QPainter, QWheelEvent
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem

from kanjilens import config
from kanjilens.config import Settings
from kanjilens.reader import Reader
from kanjilens.ui import theme
from kanjilens.ui.known_panel import LEVEL_ROLE, NO_LEVEL
from kanjilens.ui.main_window import BLOCKS
from kanjilens.ui.ruby_view import RubyView
from kanjilens.ui.text_log import LOG_LIMIT, TextLog
from kanjilens.ui.text_size import MAX_PERCENT, MIN_PERCENT, scaled_html

from .test_hover import TEXT, FakeTarget, point_at, qapp, settle, window  # noqa: F401 (fixtures)

A, B, C = "日本に行きたい。", "映画を見たことがない。", "電話を待っている人。"


@pytest.fixture
def log(qapp):  # noqa: F811
    return TextLog()


# --- text log ---------------------------------------------------------------
def test_log_keeps_every_new_text_once(log):
    assert log.add_scene((A,)) == A
    assert log.add_scene((A, B)) == B
    assert log.add_scene((A, B)) is None
    assert log.add_scene((C,)) == C
    assert log.texts() == [A, B, C]


def test_text_typed_out_on_screen_becomes_one_entry(log):
    for size in (4, 7, len(B)):
        log.add_scene((B[:size],))
    assert log.texts() == [B]


def test_a_slightly_different_reading_is_not_a_new_entry(log):
    long = "記憶を失ったあなたが、海上の崖で再会した助手仲間"
    log.add_scene((long,))
    log.add_scene((long.replace("崖", "岸"),))
    assert log.texts() == [long.replace("崖", "岸")]


def test_a_similar_line_never_replaces_another_one(log):
    log.add_scene(("わかりました。すぐに行きます",))
    log.add_scene(("わかりました。",))  # shorter: another line
    assert log.texts() == ["わかりました。すぐに行きます", "わかりました。"]
    log.add_scene(("第一の部屋に入りますか、はい", "第二の部屋に入りますか、はい"))  # both on screen
    assert len(log.texts()) == 4
    log.add_scene(("はい、わかりました。",))
    log.add_scene(("はい、わかりまスた。",))  # short: may be another line
    assert len(log.texts()) == 6
    log.add_scene((A,))
    log.add_scene(("わかりました。すぐに行きましょう",))  # not on screen any more
    assert len(log.texts()) == 8


def test_the_dialogue_is_shown_rather_than_the_label_next_to_it(log):
    assert log.add_scene((C + B, "●スキップ")) == C + B
    assert log.texts() == [C + B, "●スキップ"]


def test_buttons_and_labels_are_left_out(log):
    assert log.add_scene(("はい", "戻る")) is None
    assert log.texts() == []


def test_new_text_does_not_take_away_an_earlier_one(log):
    log.add_scene((A,))
    log.add_scene((B,))
    chosen = []
    log.chosen.connect(chosen.append)
    log.setCurrentRow(0)
    log.itemClicked.emit(log.item(0))
    assert chosen == [A]
    assert log.add_scene((C,)) is None and log.currentRow() == 0
    assert log.texts() == [A, B, C]
    log.itemClicked.emit(log.item(2))  # back to the newest: follows again
    assert log.add_scene((A + "そう思う。",)) is not None


def test_log_is_bounded(log):
    for i in range(LOG_LIMIT + 20):
        log.add_scene((f"{i:04d}" * 3 + "番",))
    assert log.count() <= LOG_LIMIT


def test_empty_log_says_what_it_is_for(log):
    log.resize(300, 200)
    log.grab()


# --- main window ------------------------------------------------------------
def test_hover_mode_fills_the_window_with_the_game_text(window):  # noqa: F811
    window.hover.start(FakeTarget())
    assert window.top.currentWidget() is window.game_log
    settle(window)
    assert window.game_log.texts() == [TEXT]
    assert "".join(aw.word.surface for aw in window.ruby.words()) == TEXT
    window.hover.stop()
    assert window.top.currentWidget() is window.game_log  # what was read can still be reviewed
    window.show_picture(Image.new("RGB", (40, 40)))
    assert window.top.currentWidget() is window.canvas


def test_stopping_before_anything_was_read_goes_back_to_the_screenshot(window):  # noqa: F811
    window.hover.start(FakeTarget())
    window.hover.stop()
    assert window.top.currentWidget() is window.canvas


def test_reader_and_word_tab_follow_the_mouse(window, monkeypatch):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    assert window.ruby.words()[window.ruby.selected_index()].word.lemma == "行く"
    assert "行く" in window.word_view.toPlainText()


def test_text_changing_elsewhere_does_not_take_the_reader_from_the_mouse(window, monkeypatch):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    window._on_game_text((TEXT, B + C))
    assert window._analysis.text == TEXT and B + C in window.game_log.texts()


def test_marking_a_word_in_the_reader_keeps_it_selected(window, monkeypatch):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    window.ruby.select(0)
    window.toggle_known(0)
    assert window.ruby.selected_index() == 0


def test_following_the_mouse_keeps_the_open_tab(window, monkeypatch):  # noqa: F811
    window.open_known()
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    assert window.tabs.currentWidget() is window.known_panel


def test_choosing_an_earlier_text_shows_it_in_the_reader(window):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    window.game_log.add_scene((B,))
    window.game_log.itemClicked.emit(window.game_log.item(0))
    assert window._analysis.text == TEXT


def test_window_minimises_only_when_it_covers_the_game(window, monkeypatch):  # noqa: F811
    minimised = []
    monkeypatch.setattr(window, "showMinimized", lambda: minimised.append(1))
    window.setGeometry(QRect(0, 0, 1000, 700))
    window._start_hover(FakeTarget(QRect(5000, 0, 800, 400)))
    assert minimised == []
    window._start_hover(FakeTarget(QRect(100, 100, 800, 400)))
    assert minimised == [1]


# --- toggles ----------------------------------------------------------------
def test_furigana_and_jlpt_toggles_reach_the_hover_card(window, monkeypatch):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    card = window.hover.card
    with_furigana = card.grab().toImage()
    window.ruby_action.setChecked(False)
    assert not card.sentence._show_ruby and not window.ruby._show_ruby
    without = card.grab().toImage()
    assert without != with_furigana
    window.jlpt_action.setChecked(False)
    assert not card.sentence._show_jlpt
    assert card.grab().toImage() != without


# --- known words ------------------------------------------------------------
def test_known_words_show_their_jlpt_level(window):  # noqa: F811
    for word in ("行く", "存在しない語"):
        window.ctx.known.add_word(word)
    window.known_changed()
    items = window.known_panel.words_tab.list
    levels = {items.item(i).text(): items.item(i).data(LEVEL_ROLE) for i in range(items.count())}
    assert levels == {"行く": 5, "存在しない語": NO_LEVEL}
    window.jlpt_action.setChecked(False)
    assert items.item(0).data(LEVEL_ROLE) is None


def test_level_is_drawn_in_the_colour_of_the_legend(window):  # noqa: F811
    from PySide6.QtGui import QImage

    window.ctx.known.add_word("行く")
    window.known_changed()
    items = window.known_panel.words_tab.list
    image = QImage(300, 30, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.black)
    option = QStyleOptionViewItem()
    option.rect = QRect(QPoint(0, 0), image.size())
    painter = QPainter(image)
    items.itemDelegate().paint(painter, option, items.model().index(0, 0))
    painter.end()
    colours = {image.pixelColor(x, y).name() for x in range(240, 300) for y in range(30)}
    assert theme.JLPT_COLORS[5] in colours


# --- text size --------------------------------------------------------------
def test_japanese_lists_are_readable_by_default(window):  # noqa: F811
    for widget in (window.game_log, window.source, window.known_panel.words_tab.list, window.known_panel.kanji_tab.list):
        assert "font-size: 18.0pt" in widget.styleSheet()


def _sizes(window):  # noqa: F811
    card = window.hover.card
    return {
        "log": window.game_log.styleSheet(),
        "reader": window.ruby._base_font.pointSize(),
        "source": window.source.styleSheet(),
        "word": window.word_view.styleSheet(),
        "sentence": window.sentence_view.styleSheet(),
        "known": window.known_panel.words_tab.list.styleSheet(),
        "study": window.study_panel._percent,
        "card": card.sentence._base_font.pointSize(),
    }


@pytest.mark.parametrize("block", BLOCKS)
def test_each_block_has_its_own_text_size(window, block):  # noqa: F811
    before = _sizes(window)
    window._step_text(block, +1)
    after = _sizes(window)
    assert [b for b in BLOCKS if before[b] != after[b]] == [block]
    assert window.ctx.settings.text_percent == {block: 110}
    window._step_text(block, -1)
    assert _sizes(window) == before


def test_buttons_and_wheel_change_their_own_block(window):  # noqa: F811
    window.reader_block.buttons.larger.click()
    window.source_block.buttons.smaller.click()
    window.card_buttons.larger.click()
    window.tabs.setCurrentWidget(window.known_panel)
    window.tabs.cornerWidget().larger.click()
    for widget in (window.game_log.viewport(), window.word_view.viewport()):
        for modifier in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier):
            event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                                modifier, Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(widget, event)
    assert window.ctx.settings.text_percent == {"reader": 110, "source": 90, "card": 110, "known": 110, "log": 110, "word": 110}


def test_text_size_is_bounded_and_scales_the_html(window):  # noqa: F811
    for _ in range(60):
        window._step_text("word", +1)
    assert window._percent("word") == MAX_PERCENT
    assert scaled_html('<b style="font-size:10pt;">', 150) == '<b style="font-size:15.0pt;">'
    window.analyze("日本に行きたい")
    assert "font-size:78" in window.word_view.toHtml()  # 26 pt x 3


def test_sizes_are_saved_and_restored(tmp_path):
    path = tmp_path / "settings.json"
    config.save(Settings(text_percent={"log": 130}), path)
    assert config.load(path).text_percent == {"log": 130}
    path.write_text('{"font_size": 28}', encoding="utf-8")  # from an earlier version
    assert config.load(path).text_percent == {}
    path.write_text('{"font_size": 28, "text_percent": {"log": "big", "card": 120}}', encoding="utf-8")
    assert config.load(path).text_percent == {"card": 120} and config.load(path).font_size == 28
    path.write_text('{"font_size": 28, "text_percent": null}', encoding="utf-8")
    assert config.load(path).font_size == 28


def test_absurd_saved_sizes_are_bounded(window):  # noqa: F811
    window.update_settings(text_percent={"card": 0, "reader": -50, "log": 99999})
    for block in BLOCKS:
        window._apply_text_size(block)
    assert window._percent("card") == MIN_PERCENT and window._percent("log") == MAX_PERCENT


def test_touchpad_pieces_add_up_to_one_step(window):  # noqa: F811
    for _ in range(8):  # 8 x 15 = one notch
        event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 15), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(window.source.viewport(), event)
    assert window.ctx.settings.text_percent == {"source": 110}


def test_card_grows_with_its_text_but_fits_the_screen(window, monkeypatch):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index("行"))
    card = window.hover.card
    height = card.height()
    window._step_text("card", +1)
    assert card.height() > height and "行く" in card.header.text()
    for _ in range(30):
        window._step_text("card", +1)
    assert card.width() <= card.screen().availableGeometry().width()


def test_live_panel_has_its_own_size(window):  # noqa: F811
    before = window.ctx.settings.overlay_font_size
    window.live._step_size(+1)
    assert window.ctx.settings.overlay_font_size == before + 2


# --- JLPT colour of known words ----------------------------------------------
def test_known_words_keep_their_jlpt_colour(qapp, tokenizer, known, dictionary):  # noqa: F811
    known.add_word("行く")
    view = RubyView()
    view.resize(400, 160)
    view.set_words(Reader(tokenizer, known, dictionary).annotate("行く"))
    view.select(None)

    def painted():
        image = view.grab().toImage()
        return sum(image.pixelColor(x, y).name() == theme.JLPT_COLORS[5] for x in range(image.width()) for y in range(image.height()))

    dotted = painted()
    assert dotted > 0
    known.remove_word("行く")
    view.set_words(Reader(tokenizer, known, dictionary).annotate("行く"))
    view.select(None)
    assert painted() > dotted  # a full line: not known yet
    view.set_show_jlpt(False)
    assert painted() == 0
