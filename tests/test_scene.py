import numpy as np
from PIL import Image, ImageDraw

from kanjilens.scene.detect import Box, is_ruby, merge_fragments, postprocess, reading_order
from kanjilens.scene.layout import Scene, TextLine, paragraphs, sentence_span
from kanjilens.reader_beam import Reading
from kanjilens.scene.lines import chunk_spans, is_invented, is_unsure, line_pieces, other_cuttings, surest
from kanjilens.scene.tracker import SceneTracker, iou


# --- detection post-processing ---------------------------------------------------
def test_furigana_above_a_line_is_dropped():
    line = Box(100, 120, 900, 180)
    ruby = Box(120, 95, 200, 115)
    far_small = Box(120, 10, 200, 30)  # small text far away is real text, keep it
    assert is_ruby(ruby, [line, ruby])
    assert not is_ruby(far_small, [line, far_small])
    assert postprocess([line, ruby, far_small]) == [far_small, line]


def test_a_line_of_text_above_a_line_that_swallowed_its_furigana_is_kept():
    # Famicom Detective Club in Eden: the detector joined row 3 with its furigana (80 px tall);
    # row 2 (46 px) then looked like furigana sitting on it and the whole line was lost.
    rows = [Box(902, 155, 1804, 214), Box(911, 253, 1799, 299), Box(938, 316, 1793, 396), Box(903, 425, 1804, 483)]
    ruby = [Box(905, 138, 1100, 160), Box(1010, 230, 1350, 250), Box(1010, 407, 1100, 430)]
    assert postprocess(rows + ruby) == rows


def test_furigana_in_several_pieces_over_one_line_is_dropped():
    line = Box(100, 120, 900, 170)
    ruby = [Box(x, 97, x + 60, 117) for x in (120, 300, 480, 660)]  # one piece per word: too far apart to merge
    assert postprocess([line, *ruby]) == [line]


def test_same_row_fragments_merge():
    parts = [Box(100, 100, 500, 160), Box(520, 102, 560, 158), Box(570, 100, 900, 160)]
    assert merge_fragments(parts) == [Box(100, 100, 900, 160)]


def test_separate_rows_do_not_merge():
    rows = [Box(100, 100, 900, 160), Box(100, 200, 900, 260)]
    assert merge_fragments(rows) == rows


def test_reading_order_horizontal_then_vertical_right_to_left():
    h1, h2 = Box(0, 0, 400, 40), Box(0, 60, 400, 100)
    v_left, v_right = Box(10, 200, 40, 500), Box(60, 200, 90, 500)
    assert reading_order([v_left, h2, v_right, h1]) == [h1, h2, v_right, v_left]


# --- line chunking -------------------------------------------------------------------
def test_long_lines_are_cut_in_gaps():
    occupied = np.ones(1000, dtype=bool)
    occupied[[300, 301, 590, 610, 900]] = False  # gaps between glyphs
    spans = chunk_spans(occupied, thickness=50)
    assert spans[0] == (0, 301) or spans[0] == (0, 300)
    assert all(not occupied[b] for _, b in spans[:-1])
    assert spans[-1][1] == 1000


def _inked(width):
    """A line 50 thick, mostly light, with a gap every 10 px to cut at."""
    line = Image.new("L", (width, 50), 255)
    draw = ImageDraw.Draw(line)
    for x in range(0, width, 10):
        draw.rectangle((x, 20, x + 7, 29), fill=0)
    return line


def test_a_long_line_can_be_cut_other_ways():
    line = _inked(1200)
    first = [p.width for p in line_pieces(line, vertical=False)]
    others = other_cuttings(line, vertical=False)
    widths = [[p.width for p in pieces] for pieces in others]
    assert len(others) == 3 and first not in widths and len({tuple(w) for w in widths}) == 3
    margins = [(pieces[0].height - 50) // 2 for pieces in others]
    assert margins == [8, 8, 24]  # one of them also with more white around: it decides characters too
    assert all(sum(w) - 2 * m * len(w) == 1200 for w, m in zip(widths, margins, strict=True))  # the whole line, each time


def test_a_long_column_can_be_cut_other_ways():
    column = _inked(1200).transpose(Image.Transpose.ROTATE_270)
    others = other_cuttings(column, vertical=True)
    assert len(others) == 3
    assert all(p.height > p.width for pieces in others for p in pieces[:-1])  # strips down the column


def test_a_line_read_in_one_piece_can_also_be_cut():
    others = other_cuttings(_inked(350), vertical=False)  # 7 times its thickness: one piece at 6 and 7
    assert [len(pieces) for pieces in others] == [2, 2]  # at 5, and at 4 with more white


def test_a_cutting_like_one_already_read_is_not_offered():
    others = other_cuttings(_inked(200), vertical=False)  # one piece however it is cut
    assert [[p.size for p in pieces] for pieces in others] == [[(248, 98)]]  # only the wider white is another reading


def test_a_line_with_a_doubtful_piece_is_unsure():
    sure, doubtful = Reading("あ", -0.001), Reading("い", -0.009)
    assert is_unsure([sure, doubtful])
    assert not is_unsure([sure, sure])
    assert is_unsure([doubtful])  # a short line too: it can be read with more white around
    assert not is_unsure([sure])
    assert not is_unsure([])
    assert not is_unsure([Reading("ＨＰ９９９９", -0.02), Reading("ＳＣＯＲＥ", -0.009)])  # not shown: not worth the time


def test_a_reading_the_model_is_far_from_sure_of_is_taken_for_invented():
    """A stool and a table read as ああ and ここで、 scored -0.29 and -0.13; no real Japanese line under -0.085."""
    assert is_invented([Reading("ああ", -0.29)])
    assert is_invented([Reading("はぁぁ", -0.131)])
    assert not is_invented([Reading("る", -0.084)])
    assert not is_invented([Reading("あ", -0.15), Reading("勇者は剣を", -0.002)])  # the line as a whole counts
    assert not is_invented([])


def test_the_reading_the_model_is_surest_of_is_kept():
    first = [Reading("間", -0.009), Reading("に", -0.002)]
    better = [Reading("闇", -0.001), Reading("に", -0.001), Reading("時", -0.005)]  # mean of its pieces: higher
    worse = [Reading("閣", -0.02)]
    assert surest(first, [worse, better]) == better
    assert surest(first, [worse]) == first
    assert surest(first, [list(first)]) is first  # a tie keeps the usual cutting
    assert surest(first, []) is first


def test_short_line_is_one_piece():
    assert chunk_spans(np.ones(200, dtype=bool), thickness=50) == [(0, 200)]


def test_line_pieces_invert_upscale_and_keep_vertical_strips():
    crop = Image.new("RGB", (400, 20), (10, 10, 40))  # light text on dark, small
    ImageDraw.Draw(crop).rectangle((5, 5, 395, 15), fill="white")
    pieces = line_pieces(crop, vertical=False)
    assert pieces and pieces[0].getpixel((0, 0)) == 255  # light background after inversion + pad
    assert pieces[0].height == 32 + 16  # upscaled to 32px + padding
    vertical = line_pieces(Image.new("RGB", (40, 400), "white"), vertical=True)
    assert all(p.height >= p.width for p in vertical)


# --- layout / hit testing --------------------------------------------------------------
def _lines():
    return [
        TextLine(Box(100, 100, 1000, 160), "記憶を失ったあなたが、海上の崖で再会"),
        TextLine(Box(30, 90, 90, 300), "ワ"),  # a logo in between, in reading order
        TextLine(Box(100, 200, 1000, 260), "した空木探偵事務所の助手仲間あゆみは。"),
        TextLine(Box(100, 600, 600, 660), "ようやく思い出した。"),
    ]


def test_paragraphs_span_line_breaks_and_skip_interlopers():
    paras = paragraphs(sorted(_lines(), key=lambda l: l.box.y0))
    texts = [p.text for p in paras]
    assert "記憶を失ったあなたが、海上の崖で再会した空木探偵事務所の助手仲間あゆみは。" in texts
    assert "ようやく思い出した。" in texts and "ワ" in texts


def test_hit_maps_cursor_to_character():
    scene = Scene.from_lines(_lines())
    line = _lines()[0]
    step = line.box.width / len(line.text)
    hit = scene.hit(line.box.x0 + step * 11.5, 130)  # 12th char: 海
    assert hit.paragraph.text[hit.offset] == "海"
    assert scene.hit(5, 5) is None


def test_span_boxes_cross_line_breaks():
    para = Scene.from_lines(_lines()).paragraphs[0]
    start = para.text.index("再会")
    boxes = para.span_boxes(start, start + 4)  # 再会 + した (wraps to the next line)
    assert len(boxes) == 2 and boxes[0].y0 == 100 and boxes[1].y0 == 200


def test_vertical_line_hit():
    line = TextLine(Box(0, 0, 40, 400), "探偵倶楽部")
    assert line.char_index_at(20, 390) == 4
    assert line.char_index_at(20, 10) == 0


def test_sentence_span_keeps_closing_quotes():
    text = "彼は言った。「海上の崖で会う。」それから帰った。"
    assert text[slice(*sentence_span(text, text.index("崖")))] == "「海上の崖で会う。」"
    assert text[slice(*sentence_span(text, 0))] == "彼は言った。"
    assert text[slice(*sentence_span(text, len(text) - 2))] == "それから帰った。"


# --- tracker ---------------------------------------------------------------------------
class FakeDetector:
    def __init__(self, boxes):
        self.boxes = boxes

    def detect(self, image):
        return list(self.boxes)


def _frame(text_color=255, bg=30):
    img = Image.new("RGB", (800, 300), (bg, bg, bg + 20))
    draw = ImageDraw.Draw(img)
    for x in range(110, 700, 30):
        draw.rectangle((x, 110, x + 18, 150), fill=(text_color,) * 3)
    return img


def test_tracker_waits_for_stable_boxes_then_reads_once():
    reads = []
    tracker = SceneTracker(FakeDetector([Box(100, 100, 710, 160)]), lambda crop, v: reads.append(1) or "勇者よ")
    assert tracker.update(_frame()) is None  # first sighting: wait a tick
    scene = tracker.update(_frame())
    assert scene.text_signature == ("勇者よ",)
    assert tracker.update(_frame()) is None  # unchanged: no update, no OCR
    assert len(reads) == 1


def test_tracker_ignores_background_changes_and_box_jitter():
    det = FakeDetector([Box(100, 100, 710, 160)])
    tracker = SceneTracker(det, lambda crop, v: "勇者よ")
    tracker.update(_frame()); tracker.update(_frame())
    det.boxes = [Box(102, 99, 712, 161)]  # detector jitter
    assert tracker.update(_frame(bg=45)) is None
    assert tracker.update(_frame(bg=45)) is None
    assert tracker.ocr_calls == 1


def test_tracker_rereads_when_text_changes():
    texts = iter(["一行目", "二行目"])
    tracker = SceneTracker(FakeDetector([Box(100, 100, 710, 160)]), lambda crop, v: next(texts))
    tracker.update(_frame()); tracker.update(_frame())
    new = _frame(text_color=0)  # same box, different glyph pixels: re-read right away
    assert tracker.update(new).text_signature == ("二行目",)


def test_iou():
    assert iou(Box(0, 0, 10, 10), Box(0, 0, 10, 10)) == 1.0
    assert iou(Box(0, 0, 10, 10), Box(20, 20, 30, 30)) == 0.0


def test_lone_character_on_its_own_line_is_recovered():
    img = Image.new("RGB", (800, 400), (20, 30, 60))
    draw = ImageDraw.Draw(img)
    for y in (100, 200):  # two detected lines of "text"
        for x in range(100, 700, 30):
            draw.rectangle((x, y, x + 20, y + 50), fill="white")
    draw.rectangle((104, 300, 124, 350), fill="white")  # lone glyph the detector missed
    draw.rectangle((400, 300, 700, 380), fill=(30, 45, 80))  # some background shape: not text-coloured
    boxes = [Box(95, 95, 705, 155), Box(95, 195, 705, 255)]
    texts = {0: "訪れたと", 1: "訪れたとい"}
    calls = []

    def read(crop, vertical):
        calls.append(crop.size)
        return "う" if crop.width < 120 else texts[len(calls) - 1]

    tracker = SceneTracker(FakeDetector(boxes), read)
    tracker.update(img)
    scene = tracker.update(img)
    assert scene.text_signature == ("訪れたと訪れたという",)


def test_no_probe_after_sentence_final_punctuation():
    from kanjilens.scene.layout import make_paragraph
    from kanjilens.scene.tracker import orphan_probe

    done = make_paragraph([TextLine(Box(0, 0, 400, 40), "終わった。")])
    open_ = make_paragraph([TextLine(Box(0, 0, 400, 40), "続きがあり")])
    assert orphan_probe(done) is None
    assert orphan_probe(open_) is not None


def test_tracker_emits_new_geometry_when_same_text_moves():
    det = FakeDetector([Box(100, 100, 710, 160)])
    tracker = SceneTracker(det, lambda crop, v: "電話を手掛かりに")
    tracker.update(_frame()); first = tracker.update(_frame())
    det.boxes = [Box(100, 140, 710, 200)]  # e.g. the emulator hid its menu bar: content shifted 40px
    tracker.update(_frame())
    moved = tracker.update(_frame())
    assert moved is not None, "same text at a new position must still update the hit-test geometry"
    assert moved.lines[0].box.y0 == 140 and first.lines[0].box.y0 == 100
    assert tracker.ocr_calls == 1 or tracker.ocr_calls == 2  # cached or re-read, never more


def test_bracket_line_snaps_to_paragraph_grid():
    # Two full lines at pitch 50 from x=100; the third starts with 「 whose thin
    # stroke the detector cut, so its box starts 30px late (x=130, not 100).
    lines = [
        TextLine(Box(100, 0, 1000, 50), "あ" * 18),
        TextLine(Box(100, 100, 1000, 150), "い" * 18),
        TextLine(Box(130, 200, 1000, 250), "「海上の崖で人と会う」というあなたか"),
    ]
    para = Scene.from_lines(lines).paragraphs[0]
    third = para.lines[2]
    # cursor in the middle of the 2nd cell (海) on the true grid: x = 100 + 1.5 * 50
    assert third.text[third.char_index_at(175, 225)] == "海"
    assert third.text[third.char_index_at(225, 225)] == "上"
    assert third.char_span_box(1, 3).x0 == 150  # 海上 underline starts on the grid


def test_single_line_paragraph_uses_its_own_box():
    line = TextLine(Box(0, 0, 400, 40), "探偵倶楽部")
    para = Scene.from_lines([line]).paragraphs[0]
    assert para.lines[0].char_index_at(390, 20) == 4


def test_indented_line_starts_one_cell_in():
    lines = [
        TextLine(Box(100, 0, 1000, 50), "あ" * 18),
        TextLine(Box(152, 100, 1000, 150), "い" * 17),  # indented by one cell (+ glyph side bearing)
    ]
    second = Scene.from_lines(lines).paragraphs[0].lines[1]
    assert second.origin == 150


def test_line_in_another_character_size_keeps_its_own_box():
    # A vertical logo: big 5-character column, small 6-character one beside it.
    lines = [
        TextLine(Box(365, 408, 545, 1187), "探偵倶楽部"),
        TextLine(Box(289, 737, 363, 1086), "消えた後継者"),
    ]
    small = Scene.from_lines(lines).paragraphs[0].lines[1]
    assert [small.text[small.char_index_at(320, y)] for y in (760, 880, 1060)] == ["消", "た", "者"]


def test_one_pixel_jitter_across_a_rounding_edge_still_counts_as_stable():
    # Animated backgrounds move box edges 1-2 px on every scan; the text is still there.
    det = FakeDetector([Box(100, 103, 710, 160)])
    tracker = SceneTracker(det, lambda crop, v: "勇者よ")
    assert tracker.update(_frame()) is None
    det.boxes = [Box(101, 104, 712, 161)]
    assert tracker.update(_frame()) is not None


def test_growing_line_is_not_read_until_it_stops():
    det = FakeDetector([Box(100, 100, 300, 160)])
    tracker = SceneTracker(det, lambda crop, v: "勇者よ")
    for x1 in (300, 360, 420, 480):  # typewriter effect, one character per scan
        det.boxes = [Box(100, 100, x1, 160)]
        assert tracker.update(_frame()) is None
    assert tracker.update(_frame()) is not None


def test_slow_scroll_does_not_pass_as_jitter_forever():
    det = FakeDetector([Box(100, 100, 710, 160)])
    tracker = SceneTracker(det, lambda crop, v: "勇者よ")
    resets = 0
    for step in range(1, 13):
        tracker.update(_frame())
        resets += tracker._stable == 0
        det.boxes = [Box(100, 100 - 5 * step, 710, 160 - 5 * step)]
    assert resets >= 3  # first frame + every time it drifted past the tolerance


def test_long_title_does_not_take_the_grid_from_the_body():
    lines = [
        TextLine(Box(100, 0, 2500, 120), "題" * 20),
        TextLine(Box(100, 150, 1000, 200), "あ" * 18),
        TextLine(Box(130, 230, 1000, 280), "「" + "い" * 17),
    ]
    assert Scene.from_lines(lines).paragraphs[0].lines[2].origin == 100
