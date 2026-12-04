"""Prepare one detected text line for manga-ocr.

manga-ocr squeezes every input to 224x224, so a 1000x60 line loses its
characters. Measured on a real game frame (busy city background): reading the
whole line got 3/8 lines right; cutting it into ~6:1 chunks at gaps between
characters got 7/8 (the 8th differed only by a full-width space).

Many games put spaces between words: in a horizontal line a cut there is preferred, even further from the
target. On 480 rendered lines it left 25 % fewer wrong characters (53 % fewer in those with spaces, about the
same without). Not in vertical text, where the blank between the strokes of 二 is as wide as a space.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageOps

CHUNK_ASPECT = 6  # chunk length ≈ this * character size
CHUNK_SLACK = 1.3  # don't cut unless the rest is this much longer than a chunk
WORD_SPACE = 0.4  # a blank this wide, in character sizes, is between words: narrower ones are inside い or 川
SPACE_BEFORE = 3  # a word space is taken this many character sizes before the target, or up to CHUNK_SLACK past it
MIN_CHAR_PX = 32  # upscale smaller text before recognition
PAD_PX = 8
INK_LEVEL = 128  # after normalising (dark text on light), darker than this is ink


def normalized_gray(crop: Image.Image) -> Image.Image:
    gray = ImageOps.grayscale(crop)
    return ImageOps.invert(gray) if np.median(np.asarray(gray)) < 128 else gray


def word_spaces(occupied: np.ndarray, thickness: int) -> list[int]:
    """The middle of each blank inside the line that is wide enough to part two words."""
    edges = np.diff(occupied.astype(np.int8))
    starts, ends = np.flatnonzero(edges == -1) + 1, np.flatnonzero(edges == 1) + 1
    if starts.size:
        ends = ends[ends > starts[0]]  # a blank before the first ink is a margin, as is one after the last
    return [int(a + b) // 2 for a, b in zip(starts, ends, strict=False) if b - a >= thickness * WORD_SPACE]


def chunk_spans(occupied: np.ndarray, thickness: int, at_spaces: bool = True) -> list[tuple[int, int]]:
    """Cut positions along a line: at a word space near each target (``at_spaces``), or else a column with no ink."""
    length = len(occupied)
    target = max(1, thickness * CHUNK_ASPECT)
    spaces = word_spaces(occupied, thickness) if at_spaces else []
    cuts = [0]
    while length - cuts[-1] > target * CHUNK_SLACK:
        ideal = cuts[-1] + target
        first = cuts[-1] + max(thickness, target - SPACE_BEFORE * thickness)
        last = min(length - thickness, cuts[-1] + int(target * CHUNK_SLACK))
        near = [x for x in spaces if first <= x <= last]
        if near:
            cuts.append(min(near, key=lambda x: abs(x - ideal)))
            continue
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
    for a, b in chunk_spans(occupied, thickness, at_spaces=not vertical):
        piece = gray.crop((a, 0, b, gray.height))
        if vertical:
            piece = piece.transpose(Image.Transpose.ROTATE_270)  # back to a vertical strip
        pieces.append(ImageOps.expand(piece, border=PAD_PX, fill=255))
    return pieces
