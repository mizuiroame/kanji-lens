"""TextFeed: which texts on the game's screen are new, which are the same one typed further, which were seen."""

from kanjilens.scene.feed import LOG_LIMIT, Change, TextFeed, replaces

LINE = "今日はとても暑いですね。"


def test_new_texts_and_the_main_one():
    feed = TextFeed()
    result = feed.add(("メニュー", LINE, "OK"))
    assert result.changes == (Change(None, "メニュー"), Change(None, LINE))  # "OK" is too short
    assert result.main == LINE and feed.entries == ("メニュー", LINE)


def test_the_same_screen_again_is_nothing_new():
    feed = TextFeed()
    feed.add((LINE,))
    assert feed.add((LINE,)).changes == () and feed.add((LINE,)).main is None


def test_text_still_being_typed_takes_the_place_of_its_start():
    feed = TextFeed()
    feed.add(("今日はとて",))
    result = feed.add((LINE,))
    assert result.changes == (Change("今日はとて", LINE),) and feed.entries == (LINE,)


def test_a_text_seen_a_moment_ago_is_not_added_again():
    feed = TextFeed()
    feed.add((LINE,))
    feed.add(("別のセリフです。",))
    assert feed.add((LINE,)).changes == ()


def test_a_new_session_forgets_what_was_on_screen_but_keeps_the_texts():
    feed = TextFeed()
    feed.add(("今日はとて",))
    feed.new_session()
    assert feed.add((LINE,)).changes == (Change(None, LINE),)  # not a continuation any more
    assert feed.entries == ("今日はとて", LINE)


def test_the_log_is_bounded():
    feed = TextFeed()
    for n in range(LOG_LIMIT + 5):
        feed.add((f"セリフ番号{n}です",))
    assert len(feed.entries) == LOG_LIMIT and feed.entries[-1] == f"セリフ番号{LOG_LIMIT + 4}です"


def test_replaces():
    assert replaces("今日は", "今日はとても")
    assert not replaces("今日はとても暑い", "今日は")  # shorter: another line
    long = "これはとても長いセリフで、少しずつ表示されます。"
    assert replaces(long, long.replace("少し", "すこし")[: len(long)])
