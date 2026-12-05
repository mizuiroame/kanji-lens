import numpy as np
from PIL import Image, ImageDraw

from kanjilens.ocr import OcrEngine
from kanjilens.ocr_prep import normalize, split_lines
from kanjilens.reader_beam import Reading


GLYPH, GAP = 18, 6


def draw_glyphs(draw, rect, fg):
    """Fill a line/column area with glyph-sized blocks separated by gaps, like real text."""
    x0, y0, x1, y1 = rect
    horizontal = (x1 - x0) >= (y1 - y0)
    pos = x0 if horizontal else y0
    end = x1 if horizontal else y1
    while pos + GLYPH <= end:
        box = (pos, y0, pos + GLYPH, y1) if horizontal else (x0, pos, x1, pos + GLYPH)
        draw.rectangle(box, fill=fg)
        pos += GLYPH + GAP


def blocks(size, rects, bg, fg):
    img = Image.new("L", size, bg)
    draw = ImageDraw.Draw(img)
    for rect in rects:
        draw_glyphs(draw, rect, fg)
    return img


def test_dark_background_is_inverted():
    img = blocks((100, 40), [(10, 10, 60, 25)], bg=20, fg=240)
    gray = normalize(img)
    assert gray[0, 0] > 200 and gray[15, 20] < 50


def test_splits_horizontal_lines_top_to_bottom():
    img = blocks((400, 160), [(20, 20, 300, 50), (20, 90, 200, 120)], bg=255, fg=0)
    pieces = split_lines(img)
    assert len(pieces) == 2
    assert pieces[0].width > pieces[1].width  # first line is the longer one


def test_frame_lines_and_corner_specks_are_ignored():
    img = Image.new("L", (500, 200), 10)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((5, 5, 495, 195), 20, outline=230, width=3)  # frame
    draw_glyphs(draw, (40, 60, 400, 90), fg=230)  # one line of "text"
    assert len(split_lines(img)) == 1


def test_vertical_columns_read_right_to_left():
    img = blocks((120, 400), [(80, 20, 105, 380), (20, 20, 45, 200)], bg=255, fg=0)
    pieces = split_lines(img)
    assert len(pieces) == 2
    assert pieces[0].height > pieces[1].height  # right (long) column first


def test_blank_image_has_no_pieces():
    assert split_lines(Image.new("RGB", (50, 50), "white")) == []


class _FakeModel:
    on_gpu = False

    def __init__(self, sizes):
        self.sizes = sizes

    def encode(self, pieces):
        self.sizes += [piece.size for piece in pieces]
        return list(pieces)

    def decode_scored(self, hidden):
        return [Reading(f"行{i}", 0.0) for i, _ in enumerate(hidden, 1)]


class _FakeEngine(OcrEngine):
    def __init__(self):
        super().__init__()
        self.sizes = []
        self._model = _FakeModel(self.sizes)


def test_engine_reads_each_line_in_order():
    engine = _FakeEngine()
    img = blocks((400, 160), [(20, 20, 300, 50), (20, 90, 200, 120)], bg=255, fg=0)
    assert engine.read(img.convert("RGB")) == "行1行2"
    assert engine.read(Image.new("RGB", (2, 2))) == ""


def test_engine_falls_back_to_whole_image_when_no_lines_found():
    engine = _FakeEngine()
    assert engine.read(Image.new("RGB", (50, 50), "white")) == "行1"
    assert engine.sizes == [(50, 50)]
    assert np.asarray(Image.new("L", (1, 1))).shape == (1, 1)


def test_small_text_is_upscaled_large_text_is_not():
    small = split_lines(blocks((600, 40), [(10, 12, 500, 26)], bg=255, fg=0))[0]  # 15px line
    assert small.height - 2 * 8 >= 32
    large = split_lines(blocks((600, 80), [(10, 20, 500, 60)], bg=255, fg=0))[0]  # 41px line
    assert large.height - 2 * 8 == 41
