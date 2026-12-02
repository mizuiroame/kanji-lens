"""The English word a Japanese word became, found in the machine translation from its dictionary meanings."""

from kanjilens.capture.windows import Rect, game_area
from kanjilens.text.align import find_meaning, highlighted_html, meaning_span_in


def _span_text(text, span):
    return text[span[0]:span[1]] if span else None


def test_a_plain_meaning_is_found():
    text = "What's your name?"
    assert _span_text(text, find_meaning(text, ["name", "given name"])) == "name"


def test_the_case_and_a_plural_do_not_matter():
    text = "Names are important."
    assert _span_text(text, find_meaning(text, ["name"])) == "Names"


def test_a_verb_is_found_without_to_and_in_its_forms():
    assert _span_text("I'm losing it.", find_meaning("I'm losing it.", ["to lose", "to miss"])) == "losing"
    assert _span_text("You lost your memory.", find_meaning("You lost your memory.", ["to lose"])) == "lost"
    assert _span_text("We met again.", find_meaning("We met again.", ["to meet"])) == "met"


def test_the_first_sense_that_is_there_wins():
    text = "He is my assistant and friend."
    assert _span_text(text, find_meaning(text, ["helper", "assistant", "aide"])) == "assistant"


def test_what_is_in_brackets_is_not_looked_for():
    text = "A detective came."
    assert _span_text(text, find_meaning(text, ["detective (esp. private)"])) == "detective"


def test_a_longer_meaning_is_found_whole():
    text = "On the sea there was a cliff."
    assert _span_text(text, find_meaning(text, ["on the sea", "maritime"])) == "On the sea"


def test_a_word_of_a_longer_meaning_is_a_last_resort_but_not_a_small_word():
    text = "It is a clue."
    assert _span_text(text, find_meaning(text, ["clue to a mystery"])) == "clue"
    assert find_meaning("It is to a place.", ["to a"]) is None


def test_part_of_a_word_is_not_a_match():
    assert find_meaning("The cartoon was fun.", ["car"]) is None


def test_nothing_to_find():
    assert find_meaning("", ["name"]) is None
    assert find_meaning("Hello.", []) is None
    assert find_meaning("Hello.", ["(only a note)"]) is None


def test_the_meaning_found_is_marked_and_the_rest_escaped():
    html = highlighted_html("a < b name", (6, 10), "#f00")
    assert html.startswith("a &lt; b ") and "name</span>" in html and "#f00" in html
    assert highlighted_html("a & b", None, "#f00") == "a &amp; b"


def test_only_the_sentence_of_the_word_is_searched():
    parts = ["My name is Ken.", "What's your name?"]
    span = meaning_span_in(parts, 1, ["name"])
    joined = " ".join(parts)
    assert span == (joined.rindex("name"), joined.rindex("name") + 4)
    assert meaning_span_in(parts, 5, ["name"]) is None


# --- the game inside an emulator's window ----------------------------------------------------
CLIENT = Rect(0, 23, 2560, 1369)
MENU, STATUS, GAME = Rect(0, 23, 2560, 22), Rect(0, 1369, 2560, 23), Rect(0, 45, 2560, 1324)


def test_the_game_is_the_big_child_window_not_the_menus():
    assert game_area(CLIENT, [MENU, STATUS, GAME]) == GAME


def test_without_a_big_child_window_the_whole_window_is_the_game():
    assert game_area(CLIENT, [MENU, STATUS]) == CLIENT
    assert game_area(CLIENT, []) == CLIENT


def test_a_child_reaching_out_of_the_window_is_cut_to_it():
    assert game_area(CLIENT, [Rect(-10, 45, 2600, 1400)]) == Rect(0, 45, 2560, 1347)


def test_a_common_verb_that_is_the_whole_meaning_is_found():
    text = "I want to go to Japan."
    assert _span_text(text, find_meaning(text, ["to go", "to move"])) == "go"


def test_a_capture_that_does_not_fit_the_game_area_is_skipped(monkeypatch):
    from PIL import Image

    from kanjilens.capture import windows

    monkeypatch.setattr(windows, "capture_window", lambda handle: Image.new("RGB", (100, 100)))
    monkeypatch.setattr(windows, "window_rect", lambda handle: Rect(0, 0, 100, 100))
    assert windows.capture_game(1, Rect(0, 10, 100, 80)).size == (100, 80)
    assert windows.capture_game(1, Rect(0, 10, 100, 200)) is None
    assert windows.capture_game(1, None).size == (100, 100)
