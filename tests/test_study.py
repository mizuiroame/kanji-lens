"""Spaced repetition: queue, scheduling, known words and undo (no widgets)."""

from datetime import datetime, timedelta, timezone

import pytest

from kanjilens.study import DAY_STARTS_HOUR, Context, Rating, StudyStore, day_end, day_start, short_interval

NOON = datetime(2026, 12, 1, 12, 0).astimezone()


class Clock:
    def __init__(self, now=NOON):
        self.now = now.astimezone(timezone.utc)

    def __call__(self):
        return self.now

    def forward(self, **delta):
        self.now += timedelta(**delta)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    s = StudyStore(tmp_path / "user.sqlite", clock=clock, fuzz=False)
    yield s
    s.close()


def graduate(store, clock, lemma):
    """Answer Good until the card leaves the learning steps."""
    for _ in range(10):
        card = store.card(lemma)
        if card.in_review:
            return card
        store.review(lemma, Rating.Good)
        clock.forward(minutes=15)
    raise AssertionError("never graduated")


def test_marked_word_keeps_where_it_was_found(store):
    assert store.add("行く", Context("日本に行きたい。", 3, "I want to go to Japan.", b"jpeg"))
    card = store.card("行く")
    assert (card.sentence, card.start, card.translation) == ("日本に行きたい。", 3, "I want to go to Japan.")
    assert store.image("行く") == b"jpeg"


def test_marking_twice_keeps_the_progress(store, clock):
    store.add("行く")
    store.review("行く", Rating.Good)
    assert not store.add("行く", Context("別の文", 0))
    assert store.card("行く").reviewed and store.card("行く").sentence == ""


def test_empty_word_is_rejected(store):
    with pytest.raises(ValueError):
        store.add("  ")


def test_new_cards_stop_at_the_daily_limit_and_come_back_tomorrow(store, clock):
    for word in "一二三四五":
        store.add(word)
    seen = []
    while (card := store.next_card(new_per_day=2)) is not None:
        seen.append(card.lemma)
        store.review(card.lemma, Rating.Easy)
    assert seen == ["一", "二"]
    clock.forward(days=1)
    assert store.counts(new_per_day=2).new == 2


def test_the_day_changes_in_the_small_hours():
    late = datetime(2026, 12, 2, DAY_STARTS_HOUR - 1, 30).astimezone()
    assert day_start(late).astimezone().day == 1
    assert day_start(late + timedelta(hours=2)).astimezone().day == 2
    assert day_end(late) == day_start(late + timedelta(hours=2))


def test_every_day_of_the_year_starts_at_the_same_local_hour():
    moment = datetime(2026, 1, 1, 12).astimezone()
    for _ in range(366):  # whatever clock changes this computer's time zone has
        assert day_start(moment).astimezone().hour == day_end(moment).astimezone().hour == DAY_STARTS_HOUR
        assert day_start(moment) <= moment < day_end(moment)
        moment += timedelta(days=1)


def test_failed_card_comes_back_in_the_same_session(store, clock):
    store.add("行く")
    store.review("行く", Rating.Again)
    assert store.next_card().lemma == "行く"  # nothing else to do: shown ahead of its minute


def test_waiting_cards_do_not_jump_ahead_of_new_ones(store, clock):
    store.add("行く")
    store.add("見る")
    store.review("行く", Rating.Again)
    assert store.next_card().lemma == "見る"


def test_reviews_come_before_new_cards(store, clock):
    store.add("行く")
    due = graduate(store, clock, "行く").due
    store.add("見る")
    clock.now = due + timedelta(minutes=1)
    assert store.next_card().lemma == "行く"


def test_good_intervals_grow_and_again_shrinks_them(store, clock):
    store.add("行く")
    previous = timedelta(0)
    graduate(store, clock, "行く")
    for _ in range(4):
        clock.now = store.card("行く").due
        store.review("行く", Rating.Good)
        interval = store.card("行く").due - clock.now
        assert interval > previous
        previous = interval
    clock.now = store.card("行く").due
    store.review("行く", Rating.Again)
    assert store.card("行く").due - clock.now < timedelta(hours=1)


def test_preview_matches_what_the_answer_does(store, clock):
    store.add("行く")
    previews = store.preview("行く")
    assert previews[Rating.Again] < previews[Rating.Good] < previews[Rating.Easy]
    store.review("行く", Rating.Good)
    assert store.card("行く").due - clock.now == previews[Rating.Good]


def test_higher_retention_means_shorter_intervals(tmp_path, clock):
    intervals = []
    for retention in (0.8, 0.95):
        s = StudyStore(tmp_path / f"{retention}.sqlite", clock=clock, fuzz=False, retention=retention)
        s.add("行く")
        intervals.append(s.preview("行く")[Rating.Easy])
        s.close()
    assert intervals[0] > intervals[1]


def test_known_words_are_left_out_unless_asked_for(store):
    store.add("行く")
    known = frozenset({"行く", "猫"})
    assert store.next_card(known) is None
    assert store.next_card(known, include_known=True).lemma == "行く"
    assert store.counts(known, include_known=True).new == 2


def test_known_words_come_after_marked_ones_within_the_same_limit(store):
    store.add("見る")
    known = frozenset({"犬", "猫"})
    seen = []
    while (card := store.next_card(known, include_known=True, new_per_day=2)) is not None:
        seen.append(card.lemma)
        store.review(card.lemma, Rating.Easy)
    assert seen[0] == "見る" and len(seen) == 2 and seen[1] in known


def test_looking_at_the_queue_creates_nothing(store):
    store.next_card(frozenset({"猫"}), include_known=True)
    assert store.card("猫") is None
    store.review("猫", Rating.Good)
    assert store.card("猫").reviewed


def test_a_known_word_that_stops_being_known_leaves_the_queue(store, clock):
    store.review("猫", Rating.Again)  # came in as a known word
    clock.forward(hours=1)
    assert store.next_card(frozenset({"猫"}), include_known=True).lemma == "猫"
    assert store.next_card(frozenset(), include_known=True) is None
    store.add("猫")  # now asked for explicitly
    assert store.next_card(frozenset()).lemma == "猫" and store.card("猫").reviewed


def test_undo_restores_the_card_and_the_daily_count(store):
    store.add("行く")
    before = store.card("行く")
    store.review("行く", Rating.Easy)
    assert store.counts().new == 0
    assert store.undo(store.last_review()) == "行く"
    assert store.card("行く") == before and store.counts().new == 1
    assert store.last_review() is None and store.undo(1) is None


def test_undo_of_a_known_word_removes_its_card(store):
    store.review("猫", Rating.Good)
    store.undo(store.last_review())
    assert store.card("猫") is None


def test_removed_word_is_forgotten(store):
    store.add("行く")
    store.review("行く", Rating.Good)
    assert not store.remove("行く")
    assert store.card("行く") is None and store.next_card() is None and store.last_review() is None


def test_late_translation_goes_to_the_cards_of_its_sentence_without_one(store):
    store.add("行く", Context("日本に行きたい。", 3))
    store.add("日本", Context("日本に行きたい。", 0, "Mine."))
    store.add("猫", Context("猫がいる。", 0))
    assert store.fill_translation("日本に行きたい。", "I want to go to Japan.")
    assert [store.card(w).translation for w in ("行く", "日本", "猫")] == ["I want to go to Japan.", "Mine.", ""]
    assert not store.fill_translation("日本に行きたい。", "Again.")


def test_empty_translation_or_sentence_fills_nothing(store):
    store.add("行く")
    assert not store.fill_translation("", "x") and not store.fill_translation("文。", "")


def test_review_ids_are_never_reused(store):
    store.review("行く", Rating.Good)
    old = store.last_review()
    store.remove("行く")
    store.review("見る", Rating.Good)
    assert store.undo(old) is None and store.card("見る").reviewed


def test_remembers_that_the_word_was_known(store):
    store.add("行く", was_known=True)
    assert store.remove("行く")
    store.review("猫", Rating.Good)
    store.add("猫", was_known=True)
    assert store.remove("猫")


def test_learned_after_three_weeks_of_stability(store, clock):
    store.add("行く")
    graduate(store, clock, "行く")
    assert not store.card("行く").learned
    while not store.card("行く").learned:
        clock.now = store.card("行く").due
        store.review("行く", Rating.Good)
    assert store.card("行く").stability >= 21


def test_everything_survives_a_restart(tmp_path, clock):
    path = tmp_path / "user.sqlite"
    first = StudyStore(path, clock=clock, fuzz=False)
    first.add("行く", Context("日本に行きたい。", 3))
    first.review("行く", Rating.Good)
    saved = first.card("行く")
    first.close()
    second = StudyStore(path, clock=clock, fuzz=False)
    assert second.card("行く") == saved
    second.close()


@pytest.mark.parametrize("delta, text", [
    (timedelta(seconds=20), "1 min"), (timedelta(minutes=10), "10 min"), (timedelta(hours=3), "3 h"),
    (timedelta(days=4), "4 d"), (timedelta(days=75), "2.5 mo"), (timedelta(days=730), "2.0 y"),
])
def test_intervals_for_people(delta, text):
    assert short_interval(delta) == text


def test_removing_a_word_started_today_does_not_give_its_place_back(store, clock):
    for lemma in ("猫", "犬", "鳥"):
        store.add(lemma)
    store.review(store.next_card(new_per_day=2).lemma, Rating.Good)
    store.remove("猫")
    assert store.counts(new_per_day=2).new == 1  # 猫 still counts for today: only one more new word
    clock.forward(days=1)
    assert store.counts(new_per_day=2).new == 2


def test_a_marked_word_that_is_also_known_comes_after_the_other_marked_ones(store):
    store.add("猫")  # marked, and later marked as known too
    store.add("犬")
    store.add("鳥")
    order = [c.lemma for c in store._new(store._active(frozenset({"猫"}), True), frozenset({"猫"}), True, 10)]
    assert order[:3] == ["犬", "鳥", "猫"]
