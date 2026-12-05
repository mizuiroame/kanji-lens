"""Prepare one detected text line for manga-ocr.

manga-ocr squeezes every input to 224x224, so a 1000x60 line loses its
characters. Measured on a real game frame (busy city background): reading the
whole line got 3/8 lines right; cutting it into ~6:1 chunks at gaps between
characters got 7/8 (the 8th differed only by a full-width space).

Where the cuts fall, and the white around a piece, can still decide a character (くらい闇 read as くらい間). So a
line with a piece the model is not sure of is read again in OTHER_CUTTINGS, and the reading it is surest of is
kept. A line read in one piece may be cut in two by them. On 600 rendered long lines that left 58 % fewer wrong characters (135 lines better, 27 worse), for about
three times the reading time (up to four on a line that is read again). On 49 readings of lines of a real game
short enough to be read in one piece, this fixed 13 and spoiled 2 (only adding white, without cutting, did worse).

Where the detector takes a sprite for text the model invents some Japanese, and is far from sure of it: such a
reading (INVENTED) is dropped.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from PIL import Image, ImageOps

from ..reader_beam import Reading
from ..text.chars import is_japanese

CHUNK_ASPECT = 6  # chunk length ≈ this * character size
SURE = -0.002  # the beam score under which a piece leaves its line unsure
INVENTED = -0.1  # a line scoring under this on average is no text: sprites -0.13 to -0.32, real Japanese above -0.085
CHUNK_SLACK = 1.3  # don't cut unless the rest is this much longer than a chunk
MIN_CHAR_PX = 32  # upscale smaller text before recognition
PAD_PX = 8
INK_LEVEL = 128  # after normalising (dark text on light), darker than this is ink
OTHER_CUTTINGS = ((5, PAD_PX), (7, PAD_PX), (4, 24))  # (chunk aspect, white around) an unsure line is also read in


def normalized_gray(crop: Image.Image) -> Image.Image:
    gray = ImageOps.grayscale(crop)
    return ImageOps.invert(gray) if np.median(np.asarray(gray)) < 128 else gray


def chunk_spans(occupied: np.ndarray, thickness: int, aspect: int = CHUNK_ASPECT) -> list[tuple[int, int]]:
    """Cut positions along a line, preferring columns with no ink near each target."""
    length = len(occupied)
    target = max(1, thickness * aspect)
    cuts = [0]
    while length - cuts[-1] > target * CHUNK_SLACK:
        ideal = cuts[-1] + target
        lo, hi = max(cuts[-1] + thickness, ideal - thickness), min(length, ideal + thickness)
        gaps = [x for x in range(lo, hi) if not occupied[x]]
        cuts.append(min(gaps, key=lambda x: abs(x - ideal)) if gaps else ideal)
    cuts.append(length)
    return [(a, b) for a, b in zip(cuts, cuts[1:], strict=False) if b > a]


def line_pieces(crop: Image.Image, vertical: bool, aspect: int = CHUNK_ASPECT,
                margin: int = PAD_PX) -> list[Image.Image]:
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
    for a, b in chunk_spans(occupied, thickness, aspect):
        piece = gray.crop((a, 0, b, gray.height))
        if vertical:
            piece = piece.transpose(Image.Transpose.ROTATE_270)  # back to a vertical strip
        pieces.append(ImageOps.expand(piece, border=margin, fill=255))
    return pieces


def other_cuttings(crop: Image.Image, vertical: bool) -> list[list[Image.Image]]:
    """The line in OTHER_CUTTINGS: only those that differ from line_pieces' and from each other."""
    seen = [line_pieces(crop, vertical)]
    for aspect, margin in OTHER_CUTTINGS:
        pieces = line_pieces(crop, vertical, aspect, margin)
        if all([p.tobytes() for p in pieces] != [p.tobytes() for p in other] for other in seen):
            seen.append(pieces)
    return seen[1:]


def is_unsure(readings: Sequence[Reading]) -> bool:
    """Whether a line is worth reading cut another way. Not one without Japanese (a score, a label in English):
    the model is never sure of those, and they aren't shown."""
    return any(r.score < SURE for r in readings) and any(is_japanese(r.text) for r in readings)


def surest(first: Sequence[Reading], others: Sequence[Sequence[Reading]]) -> Sequence[Reading]:
    """Of the readings of one line, the one whose pieces score highest on average; ``first`` on a tie."""
    return max([first, *others], key=_mean_score)


def is_invented(readings: Sequence[Reading]) -> bool:
    """Whether the model is so unsure of a line that there is probably no text in it."""
    return bool(readings) and _mean_score(readings) < INVENTED


def _mean_score(readings: Sequence[Reading]) -> float:
    return sum(r.score for r in readings) / max(1, len(readings))
