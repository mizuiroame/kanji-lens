"""0.8: what was read and looked up, day by day; words looked up often; JLPT coverage (no widgets)."""

from datetime import timedelta

import pytest

from kanjilens.progress import LOOKUP_GAP_S, ProgressStore, coverage
from kanjilens.study import Context, Rating, StudyStore

from .test_study import Clock


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def stores(tmp_path, clock):
    study = StudyStore(tmp_path / "user.sqlite", clock=clock, fuzz=False)
    progress = ProgressStore(tmp_path / "user.sqlite", clock=clock)
    yield progress, study
    progress.close()
    study.close()


def test_a_line_counts_once_however_often_it_is_read(stores):
    progress, _ = stores
    assert progress.read("おはよう。", words=2, understood=1)
    assert not progress.read("おはよう。", words=2, understood=1)
    today = progress.days(1)[-1]
    assert today.lines == 1 and today.words == 2 and today.understood == pytest.approx(0.5)


def test_a_word_looked_up_again_at_once_counts_once(stores, clock):
    progress, _ = stores
    assert progress.looked_up("行く", "日本に行く。", 3)
    clock.forward(seconds=LOOKUP_GAP_S - 1)
    assert not progress.looked_up("行く", "日本に行く。", 3)
    clock.forward(seconds=2)
    assert progress.looked_up("行く", "学校に行く。", 3)
    assert progress.days(1)[-1].lookups == 2


def test_days_go_back_with_empty_ones_and_count_study_too(stores, clock):
    progress, study = stores
    progress.read("一。", words=1, understood=1)
    clock.forward(days=2)
    study.add("行く", Context("行く。", 0))
    study.review("行く", Rating.Good)
    days = progress.days(3)
    assert [d.lines for d in days] == [1, 0, 0]
    assert days[-1].added == 1 and days[-1].reviews == 1
    assert days[-1].date - days[0].date == timedelta(days=2)
    assert days[1].understood is None  # nothing read: no share


def test_often_looked_up_words_come_with_their_last_sentence(stores, clock):
    progress, _ = stores
    for sentence in ("日本に行く。", "学校に行く。", "家に行く。"):
        progress.looked_up("行く", sentence, sentence.index("行"))
        clock.forward(seconds=LOOKUP_GAP_S + 1)
    progress.looked_up("見る", "見る。", 0)
    often = progress.often_looked_up(min_times=3)
    assert [(o.lemma, o.times, o.sentence, o.start) for o in often] == [("行く", 3, "家に行く。", 2)]
    assert progress.often_looked_up(min_times=3, leave_out={"行く"}) == []


def test_old_lookups_are_not_often(stores, clock):
    progress, _ = stores
    for _ in range(3):
        progress.looked_up("行く", "行く。", 0)
        clock.forward(seconds=LOOKUP_GAP_S + 1)
    clock.forward(days=40)
    assert progress.often_looked_up(min_times=3) == []


def test_jlpt_coverage_counts_the_words_you_have():
    lists = {5: {"行く", "見る", "食べる", "日本"}, 4: {"届く"}}
    result = coverage(lists, have={"行く", "日本", "届く", "猫"})
    assert result[5] == (2, 4) and result[4] == (1, 1)


def test_history_older_than_a_year_and_a_month_goes(tmp_path, clock):
    from kanjilens.progress import KEEP_DAYS

    progress = ProgressStore(tmp_path / "user.sqlite", clock=clock)
    progress.read("古い行です。", words=1, understood=0)
    progress.looked_up("古い", "古い行です。", 0)
    progress.close()
    clock.forward(days=KEEP_DAYS + 1)
    progress = ProgressStore(tmp_path / "user.sqlite", clock=clock)
    assert progress._conn.execute("SELECT COUNT(*) FROM progress_lines").fetchone()[0] == 0
    assert progress._conn.execute("SELECT COUNT(*) FROM progress_lookups").fetchone()[0] == 0
    progress.close()


def test_learned_words_follow_the_answers(stores, clock):
    _, study = stores
    study.add("行く")
    assert study.learned_lemmas() == set()
    for _ in range(12):
        study.review("行く", Rating.Easy)
        clock.now = study.card("行く").due
    assert study.learned_lemmas() == {"行く"}
    study.remove("行く")
    assert study.learned_lemmas() == set()
