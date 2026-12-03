"""The Study tab, and how words get into it from the game and the reader."""

import io

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from kanjilens import config
from kanjilens.config import Settings
from kanjilens.scene.layout import Scene
from kanjilens.study import LEARNED_DAYS, Context, Rating
from kanjilens.translate import Translated
from kanjilens.ui.hover_session import SNAPSHOT_PX, snapshot
from kanjilens.ui.study_panel import IMAGE_URL, PictureDialog, front_html

from .test_hover import TEXT, FakeTarget, point_at, qapp, settle, window  # noqa: F401 (fixtures)


@pytest.fixture
def panel(window):  # noqa: F811
    window.show()
    window.tabs.setCurrentWidget(window.study_panel)
    QApplication.processEvents()
    return window.study_panel


def sentence_text(panel):
    return "".join(aw.word.surface for aw in panel.sentence.words())


def furigana(panel):
    return {seg.text: seg.ruby for aw in panel.sentence.words() for seg in aw.segments if seg.ruby}


def wait_for(condition, milliseconds=3000):
    for _ in range(milliseconds // 10):
        if condition():
            return True
        QTest.qWait(10)
    return False


def answer_in_sight(panel):
    top = panel.view.y() - panel.scroll.verticalScrollBar().value()
    room = panel.scroll.viewport().height()
    return 0 <= top < room and (top + panel.view.height() <= room or top == 0)


def hover_word(window, monkeypatch, char):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, TEXT.index(char))


def tab_title(window):  # noqa: F811
    return window.tabs.tabText(window.tabs.indexOf(window.study_panel))


# --- getting words in -----------------------------------------------------------
def test_hotkey_saves_the_word_with_its_sentence_translation_and_picture(window, monkeypatch):  # noqa: F811
    hover_word(window, monkeypatch, "行")
    window.hover.study_hovered()
    card = window.ctx.study.card("行く")
    assert card.sentence == TEXT and card.sentence[card.start:].startswith("行")
    assert card.translation == "I want to go to Japan."
    assert Image.open(io.BytesIO(window.ctx.study.image("行く"))).format == "JPEG"
    assert "added to Study" in window.hover.card.header.text()
    assert tab_title(window) == "Study (1)"
    window.hover._last_study = ("行く", 0.0)  # pressed again a while later
    window.hover.study_hovered()
    assert "already in Study" in window.hover.card.header.text()


def test_a_key_bounce_counts_once(window, monkeypatch):  # noqa: F811
    hover_word(window, monkeypatch, "行")
    window.hover.study_hovered()
    window.hover.study_hovered()  # the same press, bounced
    assert "added to Study" in window.hover.card.header.text()


def test_studying_a_known_word_redraws_the_card_once(window, monkeypatch):  # noqa: F811
    window.ctx.known.add_word("行く")
    hover_word(window, monkeypatch, "行")
    before = window.hover._redraws
    window.hover.study_hovered()
    assert window.hover._redraws == before + 1 and "added to Study" in window.hover.card.header.text()


def test_hotkey_without_a_word_does_nothing(window):  # noqa: F811
    window.hover.study_hovered()
    assert window.ctx.study.is_empty()


def test_studying_a_known_word_brings_its_furigana_back(window, monkeypatch):  # noqa: F811
    window.ctx.known.add_word("行く")
    hover_word(window, monkeypatch, "行")
    window.hover.study_hovered()
    assert not window.ctx.known.is_word_known("行く") and window.ctx.study.is_marked("行く")


def test_snapshot_is_small():
    data = snapshot(Image.new("RGB", (3840, 2160)))
    assert max(Image.open(io.BytesIO(data)).size) == SNAPSHOT_PX


def test_word_of_the_reader_is_saved_with_its_own_sentence(window):  # noqa: F811
    window.show_text("映画を見た。" + TEXT)
    index = next(i for i, aw in enumerate(window.ruby.words()) if aw.word.lemma == "行く")
    window.ruby.select(index)
    QTest.keyClick(window.ruby, Qt.Key.Key_S)
    card = window.ctx.study.card("行く")
    assert card.sentence == TEXT and card.sentence[card.start] == "行"


def test_word_saved_in_the_reader_keeps_the_picture_of_the_game_it_comes_from(window, monkeypatch):  # noqa: F811
    hover_word(window, monkeypatch, "行")  # the reader follows the mouse
    window.study_word(window.ruby.selected_index())
    assert Image.open(io.BytesIO(window.ctx.study.image("行く"))).format == "JPEG"
    assert window.ctx.study.card("行く").translation == "I want to go to Japan."


def test_translation_that_comes_later_is_added_to_the_card(window, monkeypatch):  # noqa: F811
    jobs = []
    monkeypatch.setattr(window.background, "run", lambda *job: jobs.append(job))
    window.start_studying("行く", Context(TEXT, TEXT.index("行")))
    window.start_studying("日本", Context(TEXT, 0))
    assert len(jobs) == 1 and window.ctx.study.card("行く").translation == ""
    panel = window.study_panel
    panel.reveal()
    jobs[0][1](Translated("I want to go.", "", ""))
    assert window.ctx.study.card("行く").translation == window.ctx.study.card("日本").translation == "I want to go."
    assert "I want to go." in panel.view.toPlainText()  # on the card on screen too


def test_translation_of_an_earlier_text_does_not_land_on_the_next(window, monkeypatch):  # noqa: F811
    jobs = []
    monkeypatch.setattr(window.background, "run", lambda *job: jobs.append(job))
    window.ctx.study.add("行く", Context(TEXT, TEXT.index("行")))
    window.ctx.study.add("映画", Context("映画を見た。", 0))
    window.show_text(TEXT)
    window.translate_sentence()
    window.show_text("映画を見た。")
    jobs[0][1](Translated("I want to go.", "", ""))
    assert window._analysis.translation is None
    assert window.ctx.study.card("映画").translation == ""
    assert window.ctx.study.card("行く").translation == "I want to go."


def test_failed_translation_is_not_saved(window, monkeypatch):  # noqa: F811
    jobs = []
    monkeypatch.setattr(window.background, "run", lambda *job: jobs.append(job))
    window.start_studying("行く", Context(TEXT, TEXT.index("行")))
    jobs[0][1](Translated("", "", ""))
    assert window.ctx.study.card("行く").translation == "" == window.translations.translation(TEXT)


def test_marking_again_brings_the_missing_translation(window):  # noqa: F811
    window.ctx.study.add("行く", Context(TEXT, TEXT.index("行")))  # saved before there was one
    window.start_studying("行く", Context(TEXT, TEXT.index("行"), "I want to go."))
    assert window.ctx.study.card("行く").translation == "I want to go."


def test_picture_fills_the_tab_and_follows_its_width(window, panel):
    window.start_studying("行く", Context(TEXT, TEXT.index("行"), "", snapshot(Image.new("RGB", (1600, 900)))))
    panel.reveal()
    first = panel._image_width()
    assert panel.width() - 60 < first < panel.width() and f'width="{first}"' in panel.view.toHtml()
    window.resize(window.width() + 300, window.height())
    QApplication.processEvents()
    assert panel.view.horizontalScrollBar().maximum() == 0
    assert f'width="{panel._image_width()}"' in panel.view.toHtml()


def test_clicking_the_picture_enlarges_it(window, panel):
    window.start_studying("行く", Context(TEXT, TEXT.index("行"), "", snapshot(Image.new("RGB", (1600, 900)))))
    panel.zoom()
    assert panel.findChild(PictureDialog) is None  # not before the answer
    panel.reveal()
    panel.view.anchorClicked.emit(IMAGE_URL)
    dialog = panel.findChild(PictureDialog)
    assert dialog.isVisible() and dialog.width() > panel._image_width()
    for _ in range(5):
        QApplication.processEvents()  # it takes the keyboard
    assert dialog.isActiveWindow()
    closed = []
    dialog.finished.connect(closed.append)
    QTest.keyClick(dialog, Qt.Key.Key_Space)
    assert closed and panel._revealed  # put away, and the card not answered


def test_hotkey_keeps_the_picture_of_the_text_it_was_pressed_on(window, monkeypatch):  # noqa: F811
    hover_word(window, monkeypatch, "行")
    frame = window.hover._frame
    window.hover._on_scene(Scene(), frame.rect, frame.scale, Image.new("RGB", (80, 40), "black"))  # the game moved on
    window.hover.study_hovered()
    saved = Image.open(io.BytesIO(window.ctx.study.image("行く")))
    assert saved.getpixel((0, 0)) == (255, 255, 255)


def test_text_that_is_not_on_the_game_screen_gets_no_picture(window, monkeypatch):  # noqa: F811
    hover_word(window, monkeypatch, "行")
    window.show_text("映画を見た。")
    window.study_word(0)
    assert window.ctx.study.card("映画") and window.ctx.study.image("映画") is None


def test_particles_cannot_be_studied(window):  # noqa: F811
    window.show_text(TEXT)
    index = next(i for i, aw in enumerate(window.ruby.words()) if aw.word.surface == "に")
    window.study_word(index)
    assert window.ctx.study.is_empty()


# --- the card -------------------------------------------------------------------
def test_the_answer_is_hidden_until_asked_for(window, panel):
    window.start_studying("行く", Context(TEXT, TEXT.index("行"), "I want to go to Japan."))
    assert sentence_text(panel) == TEXT and panel.sentence.isVisible()
    assert panel.sentence.words()[panel.sentence.selected_index()].word.lemma == "行く"
    assert panel.view.toPlainText() == ""
    assert not any(b.isVisible() for b in panel.rating_buttons.values())
    panel.reveal()
    back = panel.view.toPlainText()
    assert "いく" in back and "to go" in back and "I want to go to Japan." in back
    assert all(b.isVisible() for b in panel.rating_buttons.values())
    assert "min" in panel.rating_buttons[Rating.Again].text()


def test_answering_before_seeing_the_answer_is_ignored(window, panel):
    window.start_studying("行く", Context())
    panel.answer(Rating.Easy)
    assert not window.ctx.study.card("行く").reviewed


def test_keyboard_reveals_and_answers(window, panel):
    window.start_studying("行く", Context(TEXT, TEXT.index("行")))
    panel.setFocus()
    QTest.keyClick(panel, Qt.Key.Key_Space)
    assert panel.rating_buttons[Rating.Good].isVisible()
    QTest.keyClick(panel, Qt.Key.Key_4)
    assert window.ctx.study.card("行く").in_review
    assert "Done for now" in panel.view.toPlainText() and tab_title(window) == "Study"


def test_undo_brings_the_card_back(window, panel):
    window.start_studying("行く", Context())
    panel.reveal()
    panel.answer(Rating.Easy)
    panel.undo()
    assert "行く" in panel.view.toPlainText() and not window.ctx.study.card("行く").reviewed
    assert not panel.undo_button.isEnabled()


def test_removing_the_card_on_screen(window, panel):
    window.start_studying("行く", Context())
    panel.remove()
    assert window.ctx.study.is_empty() and "Nothing to study yet" in panel.view.toPlainText()


def test_marking_another_word_does_not_take_away_the_one_being_answered(window, panel):
    window.start_studying("行く", Context())
    panel.reveal()
    window.start_studying("見る", Context())
    assert "いく" in panel.view.toPlainText() and panel.rating_buttons[Rating.Good].isVisible()


def test_marking_the_card_on_screen_as_known_puts_it_away(window, panel):
    window.start_studying("行く", Context())
    panel.reveal()
    window.learning.know_word("行く")
    assert "いく" not in panel.view.toPlainText()


def test_undo_never_reaches_answers_of_an_earlier_session(window, panel):
    window.ctx.study.review("古い", Rating.Good)  # before this session
    window.start_studying("行く", Context())
    panel.reveal()
    panel.answer(Rating.Easy)
    window.stop_studying("行く")  # from the reader's menu
    panel.undo()
    assert window.ctx.study.card("古い").reviewed and not panel.undo_button.isEnabled()


def test_undo_of_a_known_word_shows_it_again(window, panel):
    for word in ("映画", "電話"):
        window.ctx.known.add_word(word)
    panel.include_known.setChecked(True)
    first = panel._card.lemma
    panel.reveal()
    panel.answer(Rating.Easy)
    assert panel._card.lemma != first
    panel.undo()
    assert panel._card.lemma == first


def test_card_being_thought_about_is_not_swapped(window, panel):
    window.start_studying("行く", Context())
    window.ctx.study.review("見る", Rating.Again)
    window.ctx.study.add("見る")
    window.known_changed()
    panel._tick()
    assert panel._card.lemma == "行く"


def test_a_word_marked_by_mistake_goes_back_to_known(window, panel):
    window.ctx.known.add_word("行く")
    window.start_studying("行く", Context())
    panel.remove()
    assert window.ctx.known.is_word_known("行く") and window.ctx.study.is_empty()


def test_enter_in_the_daily_limit_does_not_answer(window, panel):
    window.start_studying("行く", Context())
    panel.reveal()
    panel.new_per_day.setFocus()
    QTest.keyClick(panel.new_per_day, Qt.Key.Key_Return)
    assert not window.ctx.study.card("行く").reviewed


def test_word_that_is_split_on_its_own_gets_its_own_dictionary_entry(window, panel, monkeypatch):
    window.start_studying("行く", Context())
    monkeypatch.setattr(panel, "_detail", lambda card: None)
    panel.reveal()
    assert "いく" in panel.view.toPlainText() and "to go" in panel.view.toPlainText()


def test_known_words_join_when_asked_for(window, panel):
    window.ctx.known.add_word("映画")
    window.known_changed()
    assert panel.total() == 0
    panel.include_known.setChecked(True)
    assert "映画" in panel.view.toPlainText() and tab_title(window) == "Study (1)"
    assert window.ctx.settings.study_include_known
    assert not panel.remove_button.isVisible()  # it isn't a marked word: unmark it as known instead
    panel.include_known.setChecked(False)
    assert panel.total() == 0


def test_daily_limit_is_saved(window, panel):
    window.start_studying("行く", Context())
    panel.new_per_day.setValue(0)
    assert window.ctx.settings.study_new_per_day == 0 and panel.total() == 0


def test_a_learned_word_is_offered_as_known(window, panel, monkeypatch):
    window.start_studying("行く", Context())
    panel.reveal()
    real = window.ctx.study.review

    def learned(lemma, rating, duration):
        card = real(lemma, rating, duration)
        monkeypatch.setattr(type(card), "stability", property(lambda self: LEARNED_DAYS + 1))
        return card

    monkeypatch.setattr(window.ctx.study, "review", learned)
    panel.answer(Rating.Easy)
    assert panel.know_button.isVisible()
    panel.know_button.click()
    assert window.ctx.known.is_word_known("行く") and not panel.know_button.isVisible()


def test_picture_is_shown_with_the_answer(window, panel):
    window.start_studying("行く", Context(TEXT, TEXT.index("行"), "", snapshot(Image.new("RGB", (80, 40), "red"))))
    panel.reveal()
    assert "study:image" in panel.view.toHtml()
    panel.answer(Rating.Easy)
    assert "study:image" not in panel.view.toHtml()


def test_text_from_the_game_is_escaped(window):  # noqa: F811
    window.ctx.study.add("<b>行く")
    assert "<b>" not in front_html(window.ctx.study.card("<b>行く"))


def test_question_has_furigana_except_on_the_word_asked_for(window, panel):
    text = "日本に行った。また日本に行きたい。"
    window.start_studying("行く", Context(text, text.rindex("行")))
    assert set(furigana(panel)) == {"日本"}  # nor on the same word elsewhere: it would give the answer away
    panel.reveal()
    assert set(furigana(panel)) == {"日本", "行"}


def test_furigana_follows_what_is_known_and_what_is_being_learned(window, panel):
    window.ctx.known.add_word("日本")
    window.start_studying("行く", Context(TEXT, TEXT.index("行")))
    assert furigana(panel) == {}
    window.start_studying("日本", Context())  # to learn: not known any more
    assert panel._card.lemma == "行く" and set(furigana(panel)) == {"日本"}


def test_furigana_button_reaches_the_study_tab(window, panel):
    window.start_studying("行く", Context(TEXT, TEXT.index("行")))
    tall = panel.sentence._layout[0].bounds.height()
    window._toggle_ruby(False)
    assert panel.sentence._layout[0].bounds.height() < tall


def test_word_without_a_sentence_is_shown_on_its_own(window, panel):
    window.start_studying("行く", Context())
    assert not panel.sentence.isVisible() and "行く" in panel.view.toPlainText()


def test_sentence_follows_the_text_size_of_the_tab(window, panel):
    window.start_studying("行く", Context(TEXT, TEXT.index("行")))
    before = panel.sentence._base_font.pointSizeF()
    window._step_text("study", +1)
    assert panel.sentence._base_font.pointSizeF() > before


def test_the_whole_answer_scrolls_together(window, panel):
    long = TEXT * 8
    window.resize(900, 620)
    picture = snapshot(Image.new("RGB", (800, 450)))
    window.start_studying("行く", Context(long, long.index("行"), "I want to go.", picture))
    panel.reveal()
    QApplication.processEvents()
    assert panel.scroll.verticalScrollBar().maximum() > 0
    assert panel.view.verticalScrollBar().maximum() == 0 and panel.view.horizontalScrollBar().maximum() == 0


def test_answer_is_in_sight_under_a_long_sentence(window, panel):
    long = TEXT * 12
    window.resize(900, 800)
    window.start_studying("行く", Context(long, long.index("行")))
    assert panel.scroll.verticalScrollBar().value() == 0
    panel.reveal()
    assert wait_for(lambda: answer_in_sight(panel))
    before = panel.height()
    window.resize(900, 620)  # the window settles later on some systems
    assert wait_for(lambda: panel.height() < before and answer_in_sight(panel))


def test_answer_is_not_followed_once_the_user_scrolls(window, panel):
    long = TEXT * 12
    window.resize(900, 620)
    window.start_studying("行く", Context(long, long.index("行")))
    panel.reveal()
    assert wait_for(lambda: answer_in_sight(panel))
    bar = panel.scroll.verticalScrollBar()
    bar.triggerAction(bar.SliderAction.SliderToMinimum)
    window.resize(900, 640)
    QTest.qWait(50)
    assert bar.value() == 0


def test_wheel_over_the_answer_is_left_to_the_scroll_area(window, panel):
    window.start_studying("行く", Context(TEXT, TEXT.index("行")))
    panel.reveal()
    event = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(panel.view.viewport(), event)
    assert not event.isAccepted()


def test_text_size_of_the_tab(window, panel):
    window.start_studying("行く", Context())
    before = panel.view.toHtml()
    window._step_text("study", +1)
    assert panel.view.toHtml() != before and window.ctx.settings.text_percent["study"] == 110


# --- settings ---------------------------------------------------------------------
@pytest.mark.parametrize("raw, expected", [(0.85, 0.85), (2, 0.9), ("x", 0.9), (True, 0.9), (0.1, 0.9)])
def test_odd_retention_falls_back(raw, expected):
    assert config._from_dict({"study_retention": raw}).study_retention == expected


def test_odd_daily_limit_falls_back():
    assert config._from_dict({"study_new_per_day": -3}).study_new_per_day == Settings().study_new_per_day
