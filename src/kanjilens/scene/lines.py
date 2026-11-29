"""Prepare one detected text line for manga-ocr.

manga-ocr squeezes every input to 224x224, so a 1000x60 line loses its
characters. Measured on a real game frame (busy city background): reading the
whole line got 3/8 lines right; cutting it into ~6:1 chunks at gaps between
characters got 7/8 (the 8th differed only by a full-width space).
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageOps

CHUNK_ASPECT = 6  # chunk length ≈ this * character size
CHUNK_SLACK = 1.3  # don't cut unless the rest is this much longer than a chunk
MIN_CHAR_PX = 32  # upscale smaller text before recognition
PAD_PX = 8
INK_LEVEL = 128  # after normalising (dark text on light), darker than this is ink


def normalized_gray(crop: Image.Image) -> Image.Image:
    gray = ImageOps.grayscale(crop)
    return ImageOps.invert(gray) if np.median(np.asarray(gray)) < 128 else gray


def chunk_spans(occupied: np.ndarray, thickness: int) -> list[tuple[int, int]]:
    """Cut positions along a line, preferring columns with no ink near each target."""
    length = len(occupied)
    target = max(1, thickness * CHUNK_ASPECT)
    cuts = [0]
    while length - cuts[-1] > target * CHUNK_SLACK:
        ideal = cuts[-1] + target
        lo, hi = max(cuts[-1] + thickness, ideal - thickness), min(length, ideal + thickness)
        gaps = [x for x in range(lo, hi) if not occupied[x]]
        cuts.append(min(gaps, key=lambda x: abs(x - ideal)) if gaps else ideal)
    cuts.append(length)
    return [(a, b) for a, b in zip(cuts, cuts[1:], strict=False) if b > a]


def line_pieces(crop: Image.Image, vertical: bool) -> list[Image.Image]:
    """Normalised, upscaled, chunked pieces of one line, in reading order."""
    gray = normalized_gray(crop)
    if vertical:
        gray = gray.transpose(Image.Transpose.ROTATE_90)  # columns become rows (top -> left)
    thickness = gray.height
    if thickness < MIN_CHAR_PX:
        factor = MIN_CHAR_PX / max(thickness, 1)
        gray = gray.resize((round(gray.width * factor), MIN_CHAR_PX), Image.Resampling.LANCZOS)
        thickness = MIN_CHAR_PX
    occupied = (np.asarray(gray) < INK_LEVEL).any(axis=0)
    pieces = []
    for a, b in chunk_spans(occupied, thickness):
        piece = gray.crop((a, 0, b, gray.height))
        if vertical:
            piece = piece.transpose(Image.Transpose.ROTATE_270)  # back to a vertical strip
        pieces.append(ImageOps.expand(piece, border=PAD_PX, fill=255))
    return pieces
