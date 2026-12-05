"""The game's own furigana: read, put over the kanji it belongs to, and given with the scene."""

from PIL import Image, ImageDraw

from kanjilens.scene.detect import Box, split_ruby
from kanjilens.scene.layout import TextLine
from kanjilens.scene.ruby import kana_of, readings_over
from kanjilens.scene.tracker import SceneTracker

# 10 characters of 40 px from x=100: 記憶を失った海上の崖
LINE = TextLine(Box(100, 60, 500, 100), "記憶を失った海上の崖")


def _ruby_over(first: int, last: int) -> Box:
    return Box(100 + first * 40 + 4, 40, 100 + (last + 1) * 40 - 4, 58)


def test_the_furigana_goes_to_the_kanji_under_it():
    assert readings_over([LINE], [(_ruby_over(6, 7), "うなかみ")]) == (("海上", "うなかみ", "の崖"),)
    assert readings_over([LINE], [(_ruby_over(3, 3), "うしな")]) == (("失", "うしな", "った海上の"),)


def test_the_kana_after_the_kanji_come_with_it():
    line = TextLine(Box(100, 60, 500, 100), "記憶を失ったあなたが")
    assert readings_over([line], [(_ruby_over(3, 3), "うしな")]) == (("失", "うしな", "ったあなた"),)


def test_furigana_over_several_words_or_over_kana_is_left_alone():
    assert readings_over([LINE], [(_ruby_over(6, 9), "うなかみがけ")]) == ()  # 海上の崖: which part is whose?
    assert readings_over([LINE], [(_ruby_over(2, 2), "を")]) == ()
    far = Box(600, 40, 640, 58)
    assert readings_over([LINE], [(far, "うみ")]) == ()


def test_only_kana_is_furigana():
    assert kana_of("さい・か・い") == "さいかい"
    assert kana_of("みょうじんむら．．．」") == "みょうじんむら"  # the reader saw the bracket beside it
    assert kana_of("ウナカミ") == "うなかみ"
    assert kana_of("．．．") is None and kana_of("海") is None and kana_of("") is None


def test_the_detector_keeps_the_furigana_it_takes_out():
    line, ruby = Box(100, 100, 500, 140), Box(200, 82, 260, 98)
    lines, rubies = split_ruby([line, ruby])
    assert lines == [line] and rubies == [ruby]


class _Detector:
    def __init__(self, lines, rubies):
        self.lines, self.rubies = lines, rubies

    def detect(self, image):
        return list(self.lines)

    def detect_with_ruby(self, image):
        return list(self.lines), list(self.rubies)


def _frame():
    img = Image.new("RGB", (600, 160), (20, 20, 40))
    draw = ImageDraw.Draw(img)
    for x in range(104, 500, 40):
        draw.rectangle((x, 64, x + 30, 96), fill="white")
    draw.rectangle((350, 44, 410, 56), fill="white")
    return img


def _tracker(ruby_reads):
    """Lines read as LINE's text; the furigana as ``ruby_reads`` says, by the crop's size (small, then x2)."""
    def read(crop, vertical):
        if crop.height >= 48:  # a line (40 px and its padding)
            return LINE.text
        return ruby_reads[0] if crop.height < 30 else ruby_reads[1]

    return SceneTracker(_Detector([LINE.box], [_ruby_over(6, 7)]), read, stable_ticks=0)


def test_the_scene_brings_the_readings_both_reads_agree_on():
    scene = _tracker(("うなかみ", "うなかみ")).update(_frame())
    assert scene.readings == (("海上", "うなかみ", "の崖"),)


def test_furigana_read_after_its_line_still_reaches_the_reader():
    tracker = _tracker(("うなかみ", "うなかみ"))
    tracker._detector.rubies, rubies = [], tracker._detector.rubies  # the furigana shows a moment later
    assert tracker.update(_frame()).readings == ()
    tracker._detector.rubies = rubies
    assert tracker.update(_frame()).readings == (("海上", "うなかみ", "の崖"),)


def test_a_furigana_read_two_ways_is_not_trusted():
    scene = _tracker(("きゃあ", "おき")).update(_frame())
    assert scene.readings == ()


def test_the_furigana_has_its_own_reader_when_given():
    asked = []

    def read_rubies(crops):
        asked.append(len(crops))
        return ["うなかみ"] * len(crops)

    tracker = SceneTracker(_Detector([LINE.box], [_ruby_over(6, 7)]), lambda crop, v: LINE.text, stable_ticks=0,
                           read_lines=lambda crops: [LINE.text] * len(crops), read_rubies=read_rubies)
    assert tracker.update(_frame()).readings == (("海上", "うなかみ", "の崖"),)
    assert asked == [2]  # as it is and twice as large


def test_a_detector_without_furigana_still_works():
    tracker = SceneTracker(_Detector([LINE.box], []), lambda crop, v: LINE.text, stable_ticks=0)
    del _Detector.detect_with_ruby  # an older or fake detector
    try:
        assert tracker.update(_frame()).readings == ()
    finally:
        _Detector.detect_with_ruby = lambda self, image: (list(self.lines), list(self.rubies))
