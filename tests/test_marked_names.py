"""Names marked by hand, with their own reading."""

import sqlite3

import pytest

from kanjilens.annotate import to_bracket_text
from kanjilens.names import MAX_NAME_CHARS, NameStore, candidates, to_reading
from kanjilens.reader import Reader
from kanjilens.text.tokenizer import Token
from kanjilens.translate import Translated
from kanjilens.ui import learning, word_menu
from kanjilens.ui.name_dialog import NOT_IN_TEXT, NameDialog

from .test_hover import TEXT, FakeTarget, point_at, qapp, settle, window  # noqa: F401 (fixtures)
from .test_sentence_translation import jobs, open_tab, shown  # noqa: F401 (fixtures)


@pytest.fixture
def reader(tokenizer, known, dictionary):
    return Reader(tokenizer, known, dictionary)


def word(reader, text, surface):
    return next(aw.word for aw in reader.annotate(text) if aw.word.surface.startswith(surface))


@pytest.mark.parametrize("typed, kana", [
    ("うつぎ", "うつぎ"), ("ウツギ", "うつぎ"), (" Utsugi ", "うつぎ"), ("shinji", "しんじ"), ("ken'ichi", "けんいち"), ("Anna", "あんな"),
    ("junnosuke", "じゅんのすけ"), ("konno", "こんの"), ("hattori", "はっとり"), ("Jirō", "じろう"), ("スーザン", "すーざん"),
    ("", ""), ("  ", ""), ("xyz", ""), ("空木", ""), ("うつ木", ""), ("a b", ""), ("12", ""), ("っ", ""), ("ー", ""), ("あ" * 41, ""), ("<b>", "")])
def test_reading_typed_in_kana_or_in_our_alphabet(typed, kana):
    assert to_reading(typed) == kana


def test_names_are_kept(tmp_path):
    path = tmp_path / "user.sqlite"
    store = NameStore(path)
    store.add(" 空木 ", "utsugi")
    store.add("海上", "かいじょう")
    store.add("海上", "unakami")
    store.add("森", "もり")
    store.remove("森")
    store.close()
    again = NameStore(path)
    assert dict(again.all()) == {"空木": "うつぎ", "海上": "うなかみ"} and again.reading("森") is None
    again.close()


@pytest.mark.parametrize("surface, reading", [("", "もり"), ("abc", "もり"), ("空 木", "もり"), ("森" * (MAX_NAME_CHARS + 1), "もり"), ("森", ""), ("森", "xyz")])
def test_what_is_not_a_name_is_rejected(surface, reading):
    store = NameStore()
    with pytest.raises(ValueError):
        store.add(surface, reading)
    assert not store.all()


def test_marked_name_everywhere(reader):
    assert reader.detail(word(reader, "空木さんが来た。", "空木")).name == ""
    reader.names.add("空木", "うつぎ")
    found = reader.detail(word(reader, "空木さんが来た。", "空木"))
    assert (found.name, found.name_kind, found.word.lemma_reading) == ("Utsugi", "name", "うつぎ")
    assert to_bracket_text(reader.annotate("空木さん")).startswith("空木[うつぎ]")
    assert reader.names_spelled_out("空木さんが来た。") == "Utsugiさんが来た。"
    reader.names.remove("空木")
    assert reader.names_spelled_out("空木さんが来た。") == "空木さんが来た。"


def test_everyday_word_can_be_a_name(reader):
    reader.names.add("日本", "ひのもと")
    assert reader.names_spelled_out("日本は言った。") == "Hinomotoは言った。"


def test_name_in_kana(reader):
    reader.names.add("ひかり", "ひかり")
    assert reader.names_spelled_out("ひかりは言った。") == "Hikariは言った。"


def test_reading_of_the_story_wins(reader):
    reader.names.add("海上", "うなかみ")
    assert reader.names_spelled_out("海上さんは来た。海上家の人") == "Unakamiさんは来た。Unakami家の人"


@pytest.mark.parametrize("name, text", [("光", "光って見える。"), ("海上", "東海上空を飛ぶ。"), ("大和", "大和田さんが来た。")])
def test_only_whole_words(reader, name, text):
    before = reader.names_spelled_out(text)
    reader.names.add(name, "てすと")
    assert reader.names_spelled_out(text) == before
    assert all(aw.word.head.surface != name for aw in reader.annotate(text))


def test_name_the_tokenizer_cuts_up(reader):
    assert len(reader.annotate("映画友達が来た。")) == len(reader.annotate("友達が来た。")) + 1
    reader.names.add("映画友達", "えがとも")
    words = reader.annotate("映画友達が来た。")
    assert words[0].word.surface == "映画友達" and len(words) == len(reader.annotate("友達が来た。"))


def test_longest_name_wins_and_the_rest_of_the_text_stays(reader):
    reader.names.add("映画", "えが")
    reader.names.add("映画友達", "えがとも")
    assert reader.names_spelled_out("映画友達　と　映画\nを見た。") == "Egatomo　と　Ega\nを見た。"


def token(surface, pos="名詞"):
    return Token(surface, surface, surface, surface, pos)


def test_candidates():
    tokens = [token("そら"), token("き"), token("は", "助詞"), token("ひと")]
    assert candidates("そらきは　ひと", tokens, 2) == [("き", "き"), ("そらき", "そらき")]
    assert [n for n, _ in candidates("そらきは　ひと", tokens, 0)] == ["そら", "そらき"]
    assert [n for n, _ in candidates("そらきは　ひと", tokens, 5)] == ["ひと"]
    assert candidates("そらき", tokens[:2], 9) == []
    assert candidates("abc", [token("abc")], 0) == [("abc", "")]


# --- dialog ---------------------------------------------------------------
def ok(dialog):
    return dialog.buttons.button(dialog.buttons.StandardButton.Ok).isEnabled()


def test_dialog_checks_what_is_typed(qapp):  # noqa: F811
    dialog = NameDialog("空木が来た。", [("空", "そら"), ("空木", "そらき")])
    assert (dialog.name, dialog.reading) == ("空", "そら") and ok(dialog)
    dialog.name_box.setCurrentIndex(1)
    assert dialog.reading == "そらき"
    dialog.reading_edit.setText("utsugi")
    assert "うつぎ — Utsugi" in dialog.note.text() and ok(dialog)
    dialog.reading_edit.setText("xyz")
    assert not ok(dialog)
    dialog.reading_edit.setText("utsugi")
    dialog.name_box.setEditText("山田")
    assert dialog.note.text() == NOT_IN_TEXT and not ok(dialog)


# --- in the window ----------------------------------------------------------
def labels(window, index):  # noqa: F811
    return [a.text() for a in word_menu.build(window, index, window).actions()]


def answer(monkeypatch, name, reading, accept=True):
    class Answered(NameDialog):
        def exec(self):
            self.name_box.setEditText(name)
            self.reading_edit.setText(reading)
            return self.DialogCode.Accepted if accept else self.DialogCode.Rejected

    monkeypatch.setattr(learning, "NameDialog", Answered)


def choose(window, index, start):  # noqa: F811
    next(a for a in word_menu.build(window, index, window).actions() if a.text().startswith(start)).trigger()


def test_marking_and_forgetting_from_the_menu(window, jobs, monkeypatch):  # noqa: F811
    open_tab(window)
    window.show_text(TEXT)
    jobs[0][0](Translated("I want to go to Japan.", "", ""))
    answer(monkeypatch, "日本", "hinomoto")
    choose(window, 0, "It's a name")
    assert "日本[ひのもと]" in to_bracket_text(list(window.current_analysis().words))
    assert "Hinomoto" in window.word_view.toPlainText()
    assert "translating…" in shown(window) and len(jobs) == 2  # with the name this time
    assert any("Change how 日本 is read" in t for t in labels(window, 0)) and "It's a name…" not in labels(window, 0)
    choose(window, 0, "日本 isn't a name")
    assert "日本[にほん]" in to_bracket_text(list(window.current_analysis().words)) and "It's a name…" in labels(window, 0)


def test_cancelling_changes_nothing(window, monkeypatch):  # noqa: F811
    window.show_text(TEXT)
    answer(monkeypatch, "日本", "hinomoto", accept=False)
    choose(window, 0, "It's a name")
    assert not window.ctx.reader.names.all()


def test_menu_only_for_words(window):  # noqa: F811
    assert word_menu.build(window, 0, window) is None
    window.show_text(TEXT)
    assert word_menu.build(window, 1, window) is None and word_menu.build(window, 99, window) is None


def test_selected_word_stays_selected_when_a_name_joins_others(window, monkeypatch):  # noqa: F811
    window.show_text("映画友達が日本に来た。")
    last = next(i for i, aw in enumerate(window.current_analysis().words) if aw.word.surface == "日本")
    window.ruby.select(last)
    answer(monkeypatch, "映画友達", "えがとも")
    window.ask_name(window.current_analysis().text, 0)
    assert window.current_analysis().words[window.ruby.selected_index()].word.surface == "日本"


def test_card_over_the_game_shows_the_new_name(window, monkeypatch):  # noqa: F811
    window.hover.start(FakeTarget())
    settle(window)
    point_at(monkeypatch, window, 0)
    answer(monkeypatch, "日本", "hinomoto")
    window.ask_name(TEXT, 0)
    assert "Hinomoto" in window.hover.card.header.text()


def test_menu_is_about_the_word_it_was_opened_on(window, monkeypatch):  # noqa: F811
    window.show_text(TEXT)
    menu = word_menu.build(window, 0, window)
    window.show_text("映画を見た。")  # the mouse moved over the game
    answer(monkeypatch, "日本", "hinomoto")
    for action in menu.actions():
        if action.text().startswith(("I know 日本", "Study", "It's a name")):
            action.trigger()
    assert dict(window.ctx.reader.names.all()) == {"日本": "ひのもと"}
    assert not window.ctx.known.words() and not window.ctx.study.is_marked("映画")


def test_database_that_cannot_be_written(window, monkeypatch):  # noqa: F811
    window.show_text(TEXT)

    def locked(*args):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(window.ctx.reader.names, "add", locked)
    answer(monkeypatch, "日本", "hinomoto")
    window.ask_name(TEXT, 0)
    assert "database is locked" in window.statusBar().currentMessage()


def test_failure_from_before_marking_a_name_is_ignored(window, jobs, monkeypatch):  # noqa: F811
    open_tab(window)
    window.show_text(TEXT)
    answer(monkeypatch, "日本", "hinomoto")
    window.ask_name(TEXT, 0)
    jobs[0][1]("ja->en model missing")
    assert "translating…" in shown(window) and len(jobs) == 2
    jobs[1][0](Translated("I want to go to Hinomoto.", "", ""))
    assert "I want to go to Hinomoto." in shown(window)
