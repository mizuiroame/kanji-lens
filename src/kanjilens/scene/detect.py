"""Find text lines anywhere in a game frame (busy backgrounds, the game's own furigana).

Uses the PP-OCRv3 DB text detector shipped with ``rapidocr-onnxruntime``
(Apache-2.0, ~2.4 MB ONNX, language-agnostic) for *where* text is; manga-ocr
then reads *what* it says. Geometry post-processing is pure and unit-tested.
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from statistics import median

import numpy as np
from PIL import Image

from .. import gpu
from ..reader_onnx import CPU, DML, make_session

log = logging.getLogger(__name__)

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
WARM_UP_SIDE = 64  # the picture detected once ahead of the game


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


def split_ruby(raw: list[Box]) -> tuple[list[Box], list[Box]]:
    """(lines in reading order, the game's furigana over them)."""
    boxes = [b for b in raw if b.width >= MIN_SIDE_PX and b.height >= MIN_SIDE_PX]
    boxes = merge_fragments(boxes)
    usual = usual_line_height(boxes)
    ruby = [b for b in boxes if is_ruby(b, boxes, usual)]
    return reading_order([b for b in boxes if b not in ruby]), ruby


def postprocess(raw: list[Box]) -> list[Box]:
    return split_ruby(raw)[0]


class TextDetector:
    """Thread-safe lazy wrapper around the ONNX DB detector.

    On the graphics card (DirectML) when it can be: about 2.5x faster than the CPU (48 ms against 123 ms a
    frame, measured on a 2000x1150 game), the same boxes. If the card fails while playing, the CPU goes on."""

    def __init__(self, use_gpu: bool = False, runtime=None, make_db=None) -> None:
        """``runtime``: onnxruntime, ``make_db()``: (rapidocr's detector, its model file); stand-ins in tests."""
        self._use_gpu = use_gpu
        self._runtime = runtime
        self._make_db = make_db or _rapidocr_db
        self._model = None
        self._path = ""
        self.on_gpu = False
        self._ready = False  # loaded and on its device: until then the device it says could still change
        self._lock = threading.Lock()

    def _ensure(self):
        with self._lock:
            if self._model is None:
                self._model, self._path = self._make_db()
                if self._use_gpu:
                    self.on_gpu = self._to_directml()
                self._ready = True
                log.info("text detector running on %s", self.device)
            return self._model

    def _ort(self):
        if self._runtime is None:
            import onnxruntime
            self._runtime = onnxruntime
        return self._runtime

    @property
    def loaded(self) -> bool:
        return self._ready

    @property
    def device(self) -> str:
        """What it runs on, for people."""
        return f"{gpu.card_name()} (DirectML)" if self.on_gpu else "CPU"

    def _to_directml(self) -> bool:
        ort = self._ort()
        if DML not in ort.get_available_providers():
            return False  # rapidocr's own CPU session stays
        try:
            session = make_session(ort, self._path, [DML, CPU])
        except Exception:  # the CPU session it has works
            log.exception("the text detector could not use the graphics card")
            return False
        if DML not in session.get_providers():
            return False
        self._model.infer.session = session
        return True

    def warm_up(self) -> None:
        """Loaded, and tried once: a graphics card that fails is known before the game's first frame."""
        self._ensure()
        self.detect(Image.new("RGB", (WARM_UP_SIDE, WARM_UP_SIDE)))

    def detect(self, image: Image.Image) -> list[Box]:
        return self.detect_with_ruby(image)[0]

    def detect_with_ruby(self, image: Image.Image) -> tuple[list[Box], list[Box]]:
        """The lines, and the furigana the game writes over them."""
        model = self._ensure()
        bgr = np.ascontiguousarray(np.asarray(image.convert("RGB"))[:, :, ::-1])
        with self._lock:
            try:
                polygons, _ = model(bgr)
            except Exception as exc:
                if not self.on_gpu:
                    raise
                polygons = self._on_cpu(model, bgr, exc)
        raw = []
        for poly in polygons if polygons is not None else []:
            xs, ys = poly[:, 0], poly[:, 1]
            raw.append(Box(int(xs.min()), int(ys.min()), int(np.ceil(xs.max())), int(np.ceil(ys.max()))))
        return split_ruby(raw)


    def _on_cpu(self, model, bgr: np.ndarray, gpu_error: Exception):
        """The frame the graphics card failed, tried on the CPU, which stays if it works.

        If the CPU fails too, the card wasn't the trouble: it is kept, and the error raised."""
        gpu_session = model.infer.session
        try:
            model.infer.session = make_session(self._ort(), self._path, [CPU])
            polygons, _ = model(bgr)
        except Exception:
            model.infer.session = gpu_session
            raise
        log.warning("the graphics card failed detecting text: going on with the CPU", exc_info=gpu_error)
        self.on_gpu = False
        return polygons


def _rapidocr_db():
    try:
        import rapidocr_onnxruntime as rapid
        from rapidocr_onnxruntime.ch_ppocr_v3_det.text_detect import TextDetector as DB
    except ImportError as exc:
        raise DetectorUnavailable("Text detection is not installed. Run: pip install 'kanjilens[ocr]'") from exc
    model = os.path.join(os.path.dirname(rapid.__file__), "models", "ch_PP-OCRv3_det_infer.onnx")
    db = DB(dict(model_path=model, use_cuda=False, limit_side_len=DETECT_LONG_SIDE, limit_type="max",
                 thresh=DET_THRESH, box_thresh=DET_BOX_THRESH))
    return db, model
