"""Decide *when* to OCR a continuously watched screen region.

Games reveal text character by character, animate cursors and fade boxes in
and out. OCR'ing every frame would be slow and flicker, so we only fire once
the region has changed *and then stayed still* for a few frames.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps

from ..ocr_prep import ink_mask, normalize

THUMB_WIDTH = 320  # downscale before comparing: fast, still sees thin strokes
PIXEL_DELTA = 40  # grey-level change that counts a pixel as "changed" (ignores compression noise)
# Share of changed pixels that counts as new content. A blinking "next" arrow
# (~<1% of a dialogue box) stays below it; a new line of text is far above.
CHANGE_THRESHOLD = 0.01
STABLE_FRAMES = 2  # consecutive still frames required before reading
MIN_INK_FRACTION = 0.002  # share of text-like pixels below this = empty box / fade / black screen


def thumbnail(image: Image.Image) -> np.ndarray:
    gray = ImageOps.grayscale(image)
    height = max(1, round(gray.height * THUMB_WIDTH / max(gray.width, 1)))
    return np.asarray(gray.resize((THUMB_WIDTH, height), Image.Resampling.BILINEAR), dtype=np.float32)


def difference(a: np.ndarray, b: np.ndarray) -> float:
    """Fraction of pixels that changed noticeably between two thumbnails."""
    if a.shape != b.shape:
        return float("inf")
    return float((np.abs(a - b) > PIXEL_DELTA).mean())


def has_text(image: Image.Image, min_ink: float = MIN_INK_FRACTION) -> bool:
    """Cheap pre-OCR check: are there enough glyph-like pixels (frames excluded)?"""
    return float(ink_mask(normalize(image)).mean()) >= min_ink


@dataclass
class ChangeDetector:
    """Feed frames with :meth:`feed`; it returns True when a new, settled frame should be read."""

    threshold: float = CHANGE_THRESHOLD
    stable_frames: int = STABLE_FRAMES
    min_ink: float = MIN_INK_FRACTION

    def __post_init__(self) -> None:
        self._previous: np.ndarray | None = None
        self._last_read: np.ndarray | None = None
        self._still = 0

    def reset(self) -> None:
        self.__post_init__()

    def feed(self, image: Image.Image) -> bool:
        thumb = thumbnail(image)
        moving = self._previous is None or difference(thumb, self._previous) > self.threshold
        self._previous = thumb
        self._still = 0 if moving else self._still + 1
        if self._still < self.stable_frames:
            return False
        if self._last_read is not None and difference(thumb, self._last_read) <= self.threshold:
            return False  # settled, but it's what we already read
        if not has_text(image, self.min_ink):
            return False  # nothing that looks like text
        self._last_read = thumb
        return True
