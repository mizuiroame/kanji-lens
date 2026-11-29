"""Turn a stream of frames into scene updates without re-reading unchanged text.

Why the old live mode "reset" on animated games: it compared whole frames, so
a flickering background looked like new text. Here only *text lines* matter:

* line boxes must be stable for a tick before reading (typewriter effects),
* each line is cached by position + a coarse thumbnail, so an unchanged line
  is never OCR'd twice, even if the detector jitters by a few pixels,
* a scene is only emitted when the recognised text actually changed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from ..text.chars import is_japanese
from .detect import Box
from .layout import Scene, TextLine

BOX_QUANT_PX = 8
THUMB_SIZE = (96, 16)  # along x across; fixed so any two thumbnails compare
PIXEL_DELTA = 40
SAME_LINE_CHANGE = 0.08  # thumbnails differing in fewer pixels than this = same text
SAME_BOX_IOU = 0.75
CACHE_LIMIT = 256
CROP_PAD_FRACTION = 0.12  # pad crops so glyph edges aren't clipped

LineReader = Callable[[Image.Image, bool], str]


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


def _signature(boxes: list[Box]) -> tuple:
    q = BOX_QUANT_PX
    return tuple((b.x0 // q, b.y0 // q, b.x1 // q, b.y1 // q) for b in boxes)


@dataclass
class _Cached:
    box: Box
    thumb: np.ndarray
    text: str


class SceneTracker:
    def __init__(self, detector: Detector, read_line: LineReader, stable_ticks: int = 1) -> None:
        self._detector = detector
        self._read_line = read_line
        self._stable_ticks = stable_ticks
        self._pending: tuple | None = None
        self._stable = 0
        self._cache: list[_Cached] = []
        self._last_text: tuple[str, ...] | None = None
        self.ocr_calls = 0  # for diagnostics/tests

    def reset(self) -> None:
        self._pending = None
        self._stable = 0
        self._last_text = None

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
        self.ocr_calls += 1
        self._cache.append(_Cached(box, thumb, text))
        del self._cache[:-CACHE_LIMIT]
        return text

    def update(self, image: Image.Image) -> Scene | None:
        """Returns a new Scene when the visible text changed, otherwise None."""
        boxes = self._detector.detect(image)
        signature = _signature(boxes)
        if signature != self._pending:
            self._pending, self._stable = signature, 0
            if self._stable_ticks > 0:
                return None
        else:
            self._stable += 1
        if self._stable < self._stable_ticks:
            return None
        lines = [TextLine(box, self._read(image, box)) for box in boxes]
        # Menus, HUD numbers and Latin UI text aren't what we're here for.
        scene = Scene.from_lines([line for line in lines if is_japanese(line.text)])
        if scene.text_signature == self._last_text:
            return None
        self._last_text = scene.text_signature
        return scene
