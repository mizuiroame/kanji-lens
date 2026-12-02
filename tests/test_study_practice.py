"""0.7.1: practice beyond the day's reviews, as Anki's Custom Study; practice never moves a word's next review."""

import pytest
from PySide6.QtWidgets import QApplication

from kanjilens.study import Context, Practice, Rating

from .test_hover import TEXT, qapp, window  # noqa: F401 (fixtures)
from .test_study import clock, graduate, store  # noqa: F401 (fixtures)


def _started(store, clock, *lemmas):  # noqa: F811
    for lemma in lemmas:
        store.add(lemma)
        graduate(store, clock, lemma)


# --- which words ------------------------------------------------------------------------------------------
def test_forgotten_are_the_words_answered_again_lately(store, clock):  # noqa: F811
    _started(store, clock, "行く", "見る", "食べる")
    store.review("見る", Rating.Again)
    clock.forward(days=10)
    store.review("食べる", Rating.Again)
    assert store.practice(Practice.FORGOTTEN) == ["食べる"]  # 見る was forgotten too long ago


def test_ahead_are_the_reviews_of_the_coming_days_soonest_first(store, clock):  # noqa: F811
    _started(store, clock, "行く", "見る")
    store.add("新しい")  # never answered: not a review
    ahead = store.practice(Practice.AHEAD)
    assert sorted(ahead) == ["行く", "見る"]
    assert [store.card(w).due for w in ahead] == sorted(store.card(w).due for w in ahead)


def test_all_are_every_word_already_answered_once(store, clock):  # noqa: F811
    _started(store, clock, "行く", "見る")
    store.add("新しい")
    assert sorted(store.practice(Practice.ALL)) == ["行く", "見る"]


def test_practice_never_changes_the_schedule(store, clock):  # noqa: F811
    _started(store, clock, "行く")
    before = store.card("行く")
    store.practiced("行く", Rating.Again)
    assert store.card("行く").due == before.due and store.card("行く").state == before.state
    assert store.practice(Practice.FORGOTTEN) == []  # nor what counts as forgotten


# --- the Study tab ----------------------------------------------------------------------------------------
@pytest.fixture
def panel(window):  # noqa: F811
    window.show()
    window.tabs.setCurrentWidget(window.study_panel)
    for lemma, char in (("日本", "日"), ("行く", "行")):
        window.ctx.study.add(lemma, Context(TEXT, TEXT.index(char)))
        for _ in range(6):
            if window.ctx.study.card(lemma).in_review:
                break
            window.ctx.study.review(lemma, Rating.Easy)
    window.study_panel.refresh()
    QApplication.processEvents()
    return window.study_panel


def test_the_practice_menu_offers_the_three_ways(panel):
    texts = [a.text() for a in panel.practice_button.menu().actions()]
    assert any("forgot" in t for t in texts) and any("ahead" in t.lower() for t in texts)
    assert any("All" in t for t in texts)


def test_practice_goes_through_the_words_again_comes_back_and_then_ends(panel, window):  # noqa: F811
    due = {w: window.ctx.study.card(w).due for w in ("日本", "行く")}
    panel.start_practice(Practice.ALL)
    assert panel.practicing and "Practice" in panel.notice.text()
    seen = []
    for _ in range(3):
        seen.append(panel._card.lemma)
        panel.reveal()
        panel.answer(Rating.Again if len(seen) == 1 else Rating.Good)
    assert seen[0] == seen[2] and set(seen) == {"日本", "行く"}  # Again: once more at the end
    assert not panel.practicing and "done" in panel.notice.text().lower()
    assert {w: window.ctx.study.card(w).due for w in due} == due


def test_practice_can_be_ended_at_any_time(panel):
    panel.start_practice(Practice.ALL)
    panel.end_practice()
    assert not panel.practicing and panel.undo_button.isEnabled() is False


def test_nothing_to_practice_says_so(panel):
    panel.start_practice(Practice.FORGOTTEN)
    assert not panel.practicing and "No words" in panel.notice.text()


# --- review of 0.7.1 --------------------------------------------------------------------------------------
def test_undo_does_nothing_while_practising(panel, window):  # noqa: F811
    panel.start_practice(Practice.ALL)
    first = panel._card.lemma
    states = {w: window.ctx.study.card(w).state for w in ("日本", "行く")}
    panel.undo()
    assert panel.practicing and panel._card.lemma == first
    assert {w: window.ctx.study.card(w).state for w in states} == states


def test_a_word_known_meanwhile_keeps_its_answer_shown(panel, window):  # noqa: F811
    panel.start_practice(Practice.ALL)
    lemma = panel._card.lemma
    panel.reveal()
    window.ctx.known.add_word(lemma)
    panel.refresh()
    assert panel._revealed and panel._card.lemma == lemma


def test_changing_options_while_practising_updates_the_counts(panel):
    changed = []
    panel.changed.connect(lambda: changed.append(True))
    panel.start_practice(Practice.ALL)
    panel.new_per_day.setValue(panel.new_per_day.value() + 1)
    assert changed


def test_removing_a_word_forgets_its_practice(store, clock):  # noqa: F811
    _started(store, clock, "行く")
    store.practiced("行く", Rating.Good)
    store.remove("行く")
    assert store._conn.execute("SELECT COUNT(*) FROM study_practice").fetchone()[0] == 0


def test_a_message_goes_once_a_card_is_shown_again(panel):
    panel.start_practice(Practice.FORGOTTEN)  # nothing: says so
    panel.start_practice(Practice.ALL)
    panel.reveal()
    panel.end_practice()
    assert "No words" not in panel.notice.text()
