"""Turn a stream of frames into scene updates without re-reading unchanged text.

Why the old live mode "reset" on animated games: it compared whole frames, so
a flickering background looked like new text. Here only *text lines* matter:

* line boxes must be stable for a tick before reading (typewriter effects);
  the detector's 1-3 px jitter on animated backgrounds counts as stable,
* each line is cached by position + a coarse thumbnail, so an unchanged line
  is never OCR'd twice, even if the detector jitters by a few pixels,
* a scene is only emitted when the recognised text actually changed.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Protocol

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from ..text.chars import is_japanese
from .detect import Box, reading_order
from .layout import Scene, TextLine
from .leading import leading_box, leading_text
from .ruby import kana_of, readings_over

THUMB_SIZE = (96, 16)  # along x across; fixed so any two thumbnails compare
PIXEL_DELTA = 40
SAME_LINE_CHANGE = 0.08  # thumbnails differing in fewer pixels than this = same text
SAME_BOX_IOU = 0.75
CACHE_LIMIT = 256
CROP_PAD_FRACTION = 0.12  # pad crops so glyph edges aren't clipped
SAME_RUBY_CHANGE = 0.03  # furigana is a few small kana: stricter than lines before a reading is reused
SAME_WIDENED_CHANGE = 0.02  # the character in front is a small part of the picture: stricter still

LineReader = Callable[[Image.Image, bool], str]
LinesReader = Callable[[list[tuple[Image.Image, bool]]], list[str]]


class Detector(Protocol):
    def detect(self, image: Image.Image) -> list[Box]: ...


def iou(a: Box, b: Box) -> float:
    ix = max(0, min(a.x1, b.x1) - max(a.x0, b.x0))
    iy = max(0, min(a.y1, b.y1) - max(a.y0, b.y0))
    inter = ix * iy
    union = a.width * a.height + b.width * b.height - inter
    return inter / union if union else 0.0


def crop_line(image: Image.Image, box: Box) -> Image.Image:
    pad = max(2, round(box.thickness * CROP_PAD_FRACTION))
    return image.crop((max(0, box.x0 - pad), max(0, box.y0 - pad), min(image.width, box.x1 + pad), min(image.height, box.y1 + pad)))


def line_thumbnail(crop: Image.Image, vertical: bool) -> np.ndarray:
    gray = ImageOps.grayscale(crop)
    if vertical:
        gray = gray.transpose(Image.Transpose.ROTATE_90)
    # Blur so a few pixels of detector jitter don't look like different glyphs.
    small = gray.resize(THUMB_SIZE, Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(1))
    return np.asarray(small, dtype=np.int16)


def thumb_change(a: np.ndarray, b: np.ndarray) -> float:
    return float((np.abs(a - b) > PIXEL_DELTA).mean())


ORPHAN_WIDTH_CHARS = 4  # look this many characters wide below an unfinished paragraph
ORPHAN_MIN_INK = 0.01  # share of text-coloured pixels in the probe that counts as "something written"
_SENTENCE_FINAL = "。．.！!？?」』）)…"


def _overlaps(a: Box, b: Box) -> bool:
    return a.x0 < b.x1 and b.x0 < a.x1 and a.y0 < b.y1 and b.y0 < a.y1


def orphan_probe(paragraph) -> Box | None:
    last = paragraph.lines[-1]
    if last.box.vertical or not last.text or last.text[-1] in _SENTENCE_FINAL:
        return None
    height = last.box.height
    if len(paragraph.lines) > 1:
        spacing = last.box.y0 - paragraph.lines[-2].box.y1
    else:
        spacing = round(height * 0.6)
    left = min(line.box.x0 for line in paragraph.lines)
    top = last.box.y1 + max(0, spacing)
    return Box(left, top, left + height * ORPHAN_WIDTH_CHARS, top + height)


def otsu_threshold(gray: np.ndarray) -> int:
    hist = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
    total = hist.sum()
    levels = np.arange(256)
    weight_bg = np.cumsum(hist)
    mean_bg = np.cumsum(hist * levels)
    weight_fg = total - weight_bg
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (mean_bg[-1] * weight_bg - mean_bg * total) ** 2 / (weight_bg * weight_fg)
    return int(np.nanargmax(np.nan_to_num(between)))


def text_polarity(line_crop: Image.Image) -> tuple[int, bool]:
    """Learn the text's brightness from a line we know contains text: (threshold, bright_text)."""
    gray = np.asarray(ImageOps.grayscale(line_crop))
    threshold = otsu_threshold(gray)
    bright_text = float((gray > threshold).mean()) < 0.5  # text is the minority of a line's pixels
    return threshold, bright_text


def ink_extent(crop: Image.Image, threshold: int, bright_text: bool) -> tuple[int, int] | None:
    """Horizontal [start, end) of text-coloured pixels in a probe, or None if it's background."""
    if crop.width < 4 or crop.height < 4:
        return None
    gray = np.asarray(ImageOps.grayscale(crop))
    mask = gray > threshold if bright_text else gray < threshold
    if mask.mean() < ORPHAN_MIN_INK:
        return None
    columns = np.nonzero(mask.sum(axis=0) >= max(2, crop.height // 10))[0]
    if columns.size == 0:
        return None
    pad = crop.height // 8
    return max(0, int(columns.min()) - pad), min(crop.width, int(columns.max()) + 1 + pad)


def reading_sorted(lines: list[TextLine]) -> list[TextLine]:
    order = {id(box): i for i, box in enumerate(reading_order([line.box for line in lines]))}
    return sorted(lines, key=lambda line: order.get(id(line.box), 0))


MOVE_FRACTION = 0.25  # a line moved if a corner shifted more than this * its height...
MOVE_MIN_PX = 6  # ...and at least this many pixels (detector jitter is 1-3 px)


def layout_moved(old: list[Box] | None, new: list[Box]) -> bool:
    if old is None or len(old) != len(new):
        return True
    for a, b in zip(old, new, strict=True):
        tolerance = max(MOVE_MIN_PX, MOVE_FRACTION * min(a.thickness, b.thickness))
        if max(abs(a.x0 - b.x0), abs(a.y0 - b.y0), abs(a.x1 - b.x1), abs(a.y1 - b.y1)) > tolerance:
            return True
    return False


@dataclass
class _Cached:
    box: Box
    thumb: np.ndarray
    text: str


class SceneTracker:
    def __init__(self, detector: Detector, read_line: LineReader, stable_ticks: int = 1, read_lines: LinesReader | None = None,
                 read_rubies: LinesReader | None = None) -> None:
        self._detector = detector
        self._read_line = read_line
        self._read_lines = read_lines  # optional: several lines in one call
        self._read_ruby_lines = read_rubies or read_lines  # the furigana's, if it is read another way
        self._stable_ticks = stable_ticks
        self._pending: list[Box] | None = None
        self._stable = 0
        self._cache: list[_Cached] = []
        self._last_text: tuple[str, ...] | None = None
        self._last_boxes: list[Box] | None = None
        self.ocr_calls = 0  # for diagnostics/tests
        self._ruby: list[Box] = []  # the game's furigana in the last frame
        self._ruby_cache: list[_Cached] = []  # kept apart: lines can't push them out, nor they the lines
        self._last_readings: tuple[tuple[str, str, str], ...] = ()
        self._widened: list[tuple[str, _Cached]] = []  # (the line's text, what was read in front of it)

    def reset(self) -> None:
        self._pending = None
        self._stable = 0
        self._last_text = None
        self._last_boxes = None
        self._last_readings = ()

    def _lookup(self, box: Box, thumb: np.ndarray) -> str | None:
        for entry in reversed(self._cache):
            if iou(entry.box, box) >= SAME_BOX_IOU and thumb_change(entry.thumb, thumb) < SAME_LINE_CHANGE:
                return entry.text
        return None

    def _read(self, image: Image.Image, box: Box) -> str:
        crop = crop_line(image, box)
        thumb = line_thumbnail(crop, box.vertical)
        cached = self._lookup(box, thumb)
        if cached is not None:
            return cached
        text = self._read_line(crop, box.vertical)
        self._remember(box, thumb, text)
        return text

    def _remember(self, box: Box, thumb: np.ndarray, text: str) -> None:
        self.ocr_calls += 1
        self._cache.append(_Cached(box, thumb, text))
        del self._cache[:-CACHE_LIMIT]

    def _read_all(self, image: Image.Image, boxes: list[Box]) -> list[str]:
        if self._read_lines is None:
            return [self._read(image, box) for box in boxes]
        crops = [crop_line(image, box) for box in boxes]
        thumbs = [line_thumbnail(crop, box.vertical) for crop, box in zip(crops, boxes)]
        known = [self._lookup(box, thumb) for box, thumb in zip(boxes, thumbs)]
        new = [i for i, text in enumerate(known) if text is None]
        if not new:
            return known
        read = dict(zip(new, self._read_lines([(crops[i], boxes[i].vertical) for i in new])))
        for i, text in read.items():
            self._remember(boxes[i], thumbs[i], text)
        return [read.get(i, text) for i, text in enumerate(known)]

    def _with_leading(self, image: Image.Image, line: TextLine, boxes: list[Box]) -> TextLine:
        """The line with the character the detector left out in front of it, if there is one."""
        threshold, bright = text_polarity(crop_line(image, line.box))
        found = leading_box(image, line.box, threshold, bright)
        if found is None:
            return line
        front = Box(found.box.x0, line.box.y0, line.box.x0, line.box.y1)
        if any(box != line.box and _overlaps(front, box) for box in boxes):
            return line
        # Remembered by the line's text and what is in front: the rest of the picture may move.
        thumb = line_thumbnail(image.crop((front.x0, front.y0, front.x1, front.y1)), False)
        added = next((c.text for text, c in reversed(self._widened) if text == line.text and iou(c.box, front) >= SAME_BOX_IOU
                      and thumb_change(c.thumb, thumb) < SAME_WIDENED_CHANGE), None)
        if added is None:
            crop = crop_line(image, found.box)
            read = self._read_lines([(crop, False)])[0] if self._read_lines is not None else self._read_line(crop, False)
            self.ocr_calls += 1
            added = leading_text(line.text, read)
            self._widened.append((line.text, _Cached(front, thumb, added)))
            del self._widened[:-CACHE_LIMIT]
        if not added:
            return line
        return TextLine(found.box, added + ("\u3000" if found.spaced else "") + line.text)

    def _orphans(self, image: Image.Image, lines: list[TextLine]) -> list[TextLine]:
        """Lines the detector misses: a lone character wrapped onto its own line.

        The DB detector reliably skips a single isolated glyph (e.g. the final う
        of 「…訪れたとい／う」), which also truncates the sentence for translation.
        If a paragraph stops without sentence-final punctuation, look one line
        further down for ink and read it.
        """
        found: list[TextLine] = []
        boxes = [line.box for line in lines]
        for paragraph in Scene.from_lines(lines).paragraphs:
            probe = orphan_probe(paragraph)
            if probe is None or probe.y1 > image.height or any(iou(probe, b) > 0 or _overlaps(probe, b) for b in boxes):
                continue
            threshold, bright = text_polarity(crop_line(image, paragraph.lines[-1].box))
            ink = ink_extent(image.crop((probe.x0, probe.y0, min(probe.x1, image.width), probe.y1)), threshold, bright)
            if ink is None:
                continue
            # A lone glyph is taller than wide; keep the box at least square so it
            # isn't mistaken for a vertical column and joins its paragraph.
            box = Box(probe.x0 + ink[0], probe.y0, max(probe.x0 + ink[1], probe.x0 + ink[0] + probe.height), probe.y1)
            text = self._read(image, box)
            if is_japanese(text):
                found.append(TextLine(box, text))
        return found

    def _read_rubies(self, image: Image.Image, boxes: list[Box]) -> list[str]:
        """Each furigana read as it is and twice as large, together: '' unless both agree (small kana are easy
        to misread). Kept apart from the lines' cache, and reused only for a near-identical picture."""
        crops = [crop_line(image, box) for box in boxes]
        thumbs = [line_thumbnail(crop, False) for crop in crops]
        known = [next((c.text for c in reversed(self._ruby_cache) if iou(c.box, box) >= SAME_BOX_IOU
                       and thumb_change(c.thumb, thumb) < SAME_RUBY_CHANGE), None) for box, thumb in zip(boxes, thumbs)]
        new = [i for i, text in enumerate(known) if text is None]
        if not new:
            return known
        pairs = [(c, False) for i in new for c in (crops[i], crops[i].resize((crops[i].width * 2, crops[i].height * 2),
                                                                              Image.Resampling.LANCZOS))]
        read = self._read_ruby_lines
        texts = read(pairs) if read is not None else [self._read_line(c, v) for c, v in pairs]
        self.ocr_calls += len(pairs)
        for n, i in enumerate(new):
            small, large = kana_of(texts[2 * n]), kana_of(texts[2 * n + 1])
            known[i] = small if small is not None and small == large else ""
            self._ruby_cache.append(_Cached(boxes[i], thumbs[i], known[i]))
        del self._ruby_cache[:-CACHE_LIMIT]
        return known

    def _readings(self, image: Image.Image, scene: Scene) -> Scene:
        if not self._ruby or not scene.lines:
            return scene
        read = zip(self._ruby, self._read_rubies(image, self._ruby))
        return replace(scene, readings=readings_over(scene.lines, [(b, t) for b, t in read if t]))

    def update(self, image: Image.Image) -> Scene | None:
        """Returns a new Scene when the visible text changed, otherwise None."""
        with_ruby = getattr(self._detector, "detect_with_ruby", None)
        boxes, self._ruby = with_ruby(image) if with_ruby is not None else (self._detector.detect(image), [])
        moved = layout_moved(self._pending, boxes)
        if moved:  # compare with where it settled, so slow scrolling doesn't pass as jitter
            self._pending = boxes
            self._stable = 0
            if self._stable_ticks > 0:
                return None
        else:
            self._stable += 1
        if self._stable < self._stable_ticks:
            return None
        lines = [TextLine(box, text) for box, text in zip(boxes, self._read_all(image, boxes))]
        # Menus, HUD numbers and Latin UI text aren't what we're here for.
        boxes = [line.box for line in lines]
        lines = [self._with_leading(image, line, boxes) for line in lines if is_japanese(line.text)]
        lines = lines + self._orphans(image, lines)
        scene = self._readings(image, Scene.from_lines(reading_sorted(lines)))
        # Emit when the text OR where it sits changed: an emulator hiding its menu
        # bar, a resized window or scrolling text moves lines without changing
        # them, and stale positions make the mouse map to the wrong word.
        boxes_now = [line.box for line in scene.lines]
        if (scene.text_signature == self._last_text and not layout_moved(self._last_boxes, boxes_now)
                and scene.readings == self._last_readings):  # furigana read a moment after its line is news too
            return None
        self._last_text, self._last_boxes, self._last_readings = scene.text_signature, boxes_now, scene.readings
        return scene
