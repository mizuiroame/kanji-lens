"""Find text lines anywhere in a game frame (busy backgrounds, the game's own furigana).

Uses the PP-OCRv3 DB text detector shipped with ``rapidocr-onnxruntime``
(Apache-2.0, ~2.4 MB ONNX, language-agnostic) for *where* text is; manga-ocr
then reads *what* it says. Geometry post-processing is pure and unit-tested.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from statistics import median

import numpy as np
from PIL import Image

DETECT_LONG_SIDE = 1280  # downscale big frames: 0.1-0.2 s per frame on CPU
DET_THRESH = 0.2
DET_BOX_THRESH = 0.3
RUBY_RATIO = 0.62  # a box this much shorter than the line just below it is furigana
RUBY_MAX_GAP = 0.6  # ...and sits within this * line height above it
LINE_LIKE = 0.75  # ...but a box this tall next to the screen's usual line is a line, not furigana
MERGE_GAP = 1.2  # same-row fragments closer than this * height are one line (moon, sparkles…)
MERGE_OVERLAP = 0.6  # required vertical overlap ratio to be "same row"
VERTICAL_RATIO = 1.5  # box taller than wide by this much = vertical writing
MIN_SIDE_PX = 8


class DetectorUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Box:
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def height(self) -> int:
        return self.y1 - self.y0

    @property
    def vertical(self) -> bool:
        return self.height > self.width * VERTICAL_RATIO

    @property
    def thickness(self) -> int:
        """Character size: height for horizontal lines, width for vertical ones."""
        return self.width if self.vertical else self.height

    def contains(self, x: float, y: float) -> bool:
        return self.x0 <= x < self.x1 and self.y0 <= y < self.y1

    def union(self, other: "Box") -> "Box":
        return Box(min(self.x0, other.x0), min(self.y0, other.y0), max(self.x1, other.x1), max(self.y1, other.y1))

    def scaled(self, factor: float) -> "Box":
        return Box(round(self.x0 * factor), round(self.y0 * factor), round(self.x1 * factor), round(self.y1 * factor))


def _overlap(a0: int, a1: int, b0: int, b1: int) -> int:
    return max(0, min(a1, b1) - max(a0, b0))


def _sits_on_taller(candidate: Box, others: list[Box]) -> bool:
    """Shaped like furigana: a small horizontal box right above a taller line it overlaps."""
    if candidate.vertical:
        return False
    for line in others:
        if line is candidate or line.vertical or line.height <= candidate.height:
            continue
        if candidate.height > line.height * RUBY_RATIO:
            continue
        gap = line.y0 - candidate.y1
        if -candidate.height <= gap <= line.height * RUBY_MAX_GAP and _overlap(candidate.x0, candidate.x1, line.x0, line.x1) > 0:
            return True
    return False


def usual_line_height(boxes: list[Box]) -> float:
    """The height of the screen's ordinary lines: the median of the horizontal boxes not shaped like furigana.

    Furigana often comes in several pieces per line, so it is left out rather than outvoted."""
    heights = [b.height for b in boxes if not b.vertical and not _sits_on_taller(b, boxes)]
    return float(median(heights)) if heights else 0.0


def is_ruby(candidate: Box, others: list[Box], usual: float | None = None) -> bool:
    """Furigana: shaped like it, and not about as tall as the screen's usual line.

    The detector sometimes joins a line with its own furigana, and the line above it then looks small
    next to it. ``usual``: usual_line_height(others), when already known."""
    if not _sits_on_taller(candidate, others):
        return False
    usual = usual_line_height(others) if usual is None else usual
    return candidate.height < LINE_LIKE * usual


def _same_row(a: Box, b: Box) -> bool:
    if a.vertical or b.vertical:
        return False
    overlap = _overlap(a.y0, a.y1, b.y0, b.y1)
    if overlap < MERGE_OVERLAP * min(a.height, b.height):
        return False
    gap = max(b.x0 - a.x1, a.x0 - b.x1)
    return gap <= MERGE_GAP * max(a.height, b.height)


def merge_fragments(boxes: list[Box]) -> list[Box]:
    merged: list[Box] = []
    for box in sorted(boxes, key=lambda b: (b.y0, b.x0)):
        for i, existing in enumerate(merged):
            if _same_row(existing, box):
                merged[i] = existing.union(box)
                break
        else:
            merged.append(box)
    # a union can make two earlier rows touch; repeat until stable
    return merged if len(merged) == len(boxes) else merge_fragments(merged)


def reading_order(boxes: list[Box]) -> list[Box]:
    """Horizontal lines top-to-bottom; vertical columns right-to-left, after them."""
    horizontal = sorted((b for b in boxes if not b.vertical), key=lambda b: (b.y0, b.x0))
    vertical = sorted((b for b in boxes if b.vertical), key=lambda b: (-b.x1, b.y0))
    return horizontal + vertical


def postprocess(raw: list[Box]) -> list[Box]:
    boxes = [b for b in raw if b.width >= MIN_SIDE_PX and b.height >= MIN_SIDE_PX]
    boxes = merge_fragments(boxes)
    usual = usual_line_height(boxes)
    boxes = [b for b in boxes if not is_ruby(b, boxes, usual)]
    return reading_order(boxes)


class TextDetector:
    """Thread-safe lazy wrapper around the ONNX DB detector."""

    def __init__(self) -> None:
        self._model = None
        self._lock = threading.Lock()

    def _ensure(self):
        with self._lock:
            if self._model is None:
                try:
                    import rapidocr_onnxruntime as rapid
                    from rapidocr_onnxruntime.ch_ppocr_v3_det.text_detect import TextDetector as DB
                except ImportError as exc:
                    raise DetectorUnavailable("Text detection is not installed. Run: pip install 'kanjilens[ocr]'") from exc
                model = os.path.join(os.path.dirname(rapid.__file__), "models", "ch_PP-OCRv3_det_infer.onnx")
                self._model = DB(
                    dict(model_path=model, use_cuda=False, limit_side_len=DETECT_LONG_SIDE, limit_type="max",
                         thresh=DET_THRESH, box_thresh=DET_BOX_THRESH)
                )
            return self._model

    def warm_up(self) -> None:
        self._ensure()

    def detect(self, image: Image.Image) -> list[Box]:
        model = self._ensure()
        bgr = np.ascontiguousarray(np.asarray(image.convert("RGB"))[:, :, ::-1])
        with self._lock:
            polygons, _ = model(bgr)
        raw = []
        for poly in polygons if polygons is not None else []:
            xs, ys = poly[:, 0], poly[:, 1]
            raw.append(Box(int(xs.min()), int(ys.min()), int(np.ceil(xs.max())), int(np.ceil(ys.max()))))
        return postprocess(raw)
