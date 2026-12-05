"""A character the detector leaves out at the start of a line (今 in 「今 スミス…」, GitHub issue #11)."""
import pytest
from PIL import Image, ImageDraw

from kanjilens.scene.detect import Box
from kanjilens.scene.leading import leading_box, leading_text
from kanjilens.scene.tracker import SceneTracker

LINE = Box(200, 100, 700, 200)  # 100 high; its text is drawn from x=206
GLYPH = (110, 120, 174, 180)  # alone before a space, 32 px left of the line


def _screen(*shapes):
    """Bright text on a black dialogue box."""
    image = Image.new("RGB", (800, 300), "black")
    draw = ImageDraw.Draw(image)
    for x in range(206, 680, 80):
        draw.rectangle((x, 120, x + 60, 180), fill="white")
    for shape in shapes:
        draw.rectangle(shape, fill="white")
    return image


def _find(image, box=LINE):
    found = leading_box(image, box, threshold=128, bright_text=True)
    return found and found.box


def test_a_character_alone_before_the_line_is_taken_in():
    found = _find(_screen(GLYPH))
    assert (found.y0, found.x1, found.y1) == (100, 700, 200)
    assert 90 <= found.x0 <= 110


def test_a_character_of_two_strokes_is_taken_in_whole():
    found = _find(_screen((100, 125, 115, 175), (140, 130, 172, 170)))  # like い
    assert found.x0 <= 100


def test_nothing_to_the_left_leaves_the_line_alone():
    assert _find(_screen()) is None


def test_the_frame_of_the_dialogue_box_is_no_character():
    frame = (60, 0, 85, 299)
    assert _find(_screen(frame)) is None
    found = _find(_screen(frame, GLYPH))
    assert 86 <= found.x0 <= 110  # the character, without the frame


@pytest.mark.parametrize("shape", [
    (20, 120, 80, 180),    # too far: not the same line
    (20, 110, 180, 190),   # too wide for a character: a picture
    (150, 175, 165, 185),  # too low for one: a dot
])
def test_what_is_not_a_character_of_this_line_is_left_out(shape):
    assert _find(_screen(shape)) is None


def test_columns_and_lines_at_the_edge_are_left_alone():
    assert _find(_screen(GLYPH), Box(200, 0, 260, 290)) is None  # vertical
    assert _find(_screen(), Box(0, 100, 700, 200)) is None


@pytest.mark.parametrize("old, new, added", [
    ("スミスおじさまにも", "今スミスおじさまにも", "今"),
    ("スミスおけさまにもおゆるし", "今、スミスおじさまにもおゆるし！", "今"),  # read a little differently too
    ("はいそうです", "▶はいそうです", ""),  # a cursor, not text
    ("はいそうです", "・はいそうです", ""),  # nor a bullet, a dash or a small kana
    ("はいそうです", "ーはいそうです", ""),
    ("はいそうです", "っはいそうです", ""),
    ("はいそうです", "はいそうです", ""),
    ("はいそうです", "はいそうですね", ""),  # nothing new in front
    ("はいそうです", "まったく別の文章", ""),
    ("はいそうです", "", ""),
    ("はい", "口はい", ""),  # too short to tell it is the same line
])
def test_only_the_same_line_with_japanese_in_front_counts(old, new, added):
    assert leading_text(old, new) == added


def test_a_blank_after_the_character_is_noticed():
    assert leading_box(_screen(GLYPH), LINE, 128, True).spaced
    assert not leading_box(_screen((135, 120, 198, 180)), LINE, 128, True).spaced


class _Detector:
    def detect(self, image):
        return [LINE]


def _tracker(whole, reads):
    def read(crop, vertical):
        reads.append(crop.width)
        return whole if crop.width > 550 else "スミスおじさま"

    return SceneTracker(_Detector(), read, stable_ticks=0)


def test_the_scene_has_the_whole_line_and_reads_it_once():
    reads = []
    tracker = _tracker("今スミスおじさま", reads)
    scene = tracker.update(_screen(GLYPH))
    assert [line.text for line in scene.lines] == ["今　スミスおじさま"]
    assert scene.lines[0].box.x0 <= 110
    assert scene.hit(140, 150).offset == 0  # the mouse on the added character
    assert scene.paragraphs[0].text[scene.hit(250, 150).offset] == "ス"
    assert tracker.update(_screen(GLYPH)) is None
    assert len(reads) == 2  # the line, and the line with what is before it


def test_the_line_itself_keeps_its_own_reading():
    """Only what is in front is taken from the second reading, which may cut the rest another way."""
    scene = _tracker("今スミスおじきま！", []).update(_screen(GLYPH))
    assert [line.text for line in scene.lines] == ["今　スミスおじさま"]


def test_another_character_in_front_of_the_same_line_is_read():
    fronts = iter(["今", "私"])

    def read(crop, vertical):
        return next(fronts) + "スミスおじさま" if crop.width > 550 else "スミスおじさま"

    tracker = SceneTracker(_Detector(), read, stable_ticks=0)
    tracker.update(_screen(GLYPH))
    other = (110, 120, 174, 140), (110, 160, 174, 180)
    assert [line.text for line in tracker.update(_screen(*other)).lines] == ["私　スミスおじさま"]


def test_what_moves_further_left_does_not_have_the_line_read_again():
    reads = []
    tracker = _tracker("今スミスおじさま", reads)
    tracker.update(_screen(GLYPH))
    tracker.update(_screen(GLYPH, (0, 0, 20, 299)))
    assert len(reads) == 2


def test_a_character_that_belongs_to_another_detected_line_is_not_added_again():
    class Two:
        def detect(self, image):
            return [Box(100, 100, 180, 200), LINE]

    tracker = SceneTracker(Two(), lambda crop, v: "今スミスおじさま" if crop.width > 550 else
                           "スミスおじさま" if crop.width > 300 else "今", stable_ticks=0)
    assert sorted(line.text for line in tracker.update(_screen(GLYPH)).lines) == ["スミスおじさま", "今"]


def test_a_longer_reading_that_is_not_the_same_line_is_not_taken():
    scene = _tracker("まったく別の話だよ", []).update(_screen(GLYPH))
    assert [line.text for line in scene.lines] == ["スミスおじさま"]
    assert scene.lines[0].box == LINE


def test_a_line_that_gains_its_first_character_later_is_seen_again():
    reads = []
    tracker = _tracker("今スミスおじさま", reads)
    assert [line.text for line in tracker.update(_screen()).lines] == ["スミスおじさま"]
    assert [line.text for line in tracker.update(_screen(GLYPH)).lines] == ["今　スミスおじさま"]


def _strokes(*shapes):
    """A line written in strokes 10 px thick."""
    image = Image.new("RGB", (800, 300), "black")
    draw = ImageDraw.Draw(image)
    for x in range(206, 680, 80):
        draw.rectangle((x, 120, x + 9, 180), fill="white")
        draw.rectangle((x, 145, x + 60, 154), fill="white")
    for shape in shapes:
        draw.rectangle(shape, fill="white")
    return image


def test_a_solid_icon_before_a_line_of_thin_strokes_is_no_character():
    assert _find(_strokes((120, 130, 164, 174))) is None  # a square cursor
    assert _find(_strokes((110, 120, 119, 180), (110, 145, 172, 154), (163, 120, 172, 180))) is not None  # strokes


def test_the_widened_line_is_read_the_way_lines_are():
    """So that whatever read_lines does for a line (batching, a second look) the widened one gets too."""
    def read_lines(crops):
        return ["今スミスおじさま" if crop.width > 550 else "スミスおじさま" for crop, _ in crops]

    def read_line(crop, vertical):
        raise AssertionError("not through read_line")

    tracker = SceneTracker(_Detector(), read_line, stable_ticks=0, read_lines=read_lines)
    assert [line.text for line in tracker.update(_screen(GLYPH)).lines] == ["今　スミスおじさま"]
