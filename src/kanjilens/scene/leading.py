"""A character the detector leaves out at the start of a line: one alone before a space, like 今 in 「今 スミス…」.

leading_box looks just left of a line for ink the size of a character, and gives the line widened to take it in.
Frames, pictures and cursors can look like that too, so the widened line is only believed when it reads as the
same line with Japanese in front, and only what is in front is taken from it (leading_text)."""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import NamedTuple

import numpy as np
from PIL import Image, ImageOps

from ..text.chars import is_kana, is_kanji
from .detect import Box

# All in line heights:
REACH = 2.2  # how far left to look
MAX_GAP = 0.8  # the most blank between the character and the line
JOIN = 0.3  # blanks narrower than this are inside the character (い)
WIDTHS = (0.3, 1.2)  # how wide a character is
MIN_TALL = 0.35  # lower than this it is a dot or a dash
BEYOND = 0.2  # looked at above and below the line, to tell a frame from a stroke
FRAME_SHARE = 0.9  # a column this full of ink, above and below the line too, is a frame: nothing past it counts
MARGIN = 0.1  # kept left of the character
SOLIDER = 1.8  # times as thick as the line's own strokes: an icon or a cursor, not a character
MAX_ADDED = 3  # characters the widened line may add
SAME_LINE = 0.7  # how alike the rest must stay
MIN_LINE = 4  # a shorter line is too little to tell that the rest stayed the same
SPACE = 0.25  # a blank this wide after the character is a space of the game (0.33 measured; 0.14 between letters)
_NEVER_FIRST = set("・･ー゠ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮ")  # what icons are read as, and no line starts so


class Leading(NamedTuple):
    box: Box  # the line, widened over what is in front of it
    spaced: bool  # a blank separates the two


def leading_box(image: Image.Image, box: Box, threshold: int, bright_text: bool) -> Leading | None:
    """``box`` widened over a character just left of it, or None. ``threshold`` and ``bright_text``: what tells
    the line's text from its background."""
    height = box.height
    left = max(0, box.x0 - round(REACH * height))
    if box.vertical or box.x0 - left < WIDTHS[0] * height:
        return None
    top = max(0, box.y0 - round(BEYOND * height))
    bottom = min(image.height, box.y1 + round(BEYOND * height))
    gray = np.asarray(ImageOps.grayscale(image.crop((left, top, box.x0, bottom))))
    ink = gray > threshold if bright_text else gray < threshold
    frame = np.flatnonzero(ink.mean(axis=0) >= FRAME_SHARE)
    start = int(frame[-1]) + 1 if frame.size else 0
    rows = ink[box.y0 - top:box.y1 - top, start:]
    columns = np.flatnonzero(rows.sum(axis=0) >= 2)
    if not columns.size or rows.shape[1] - columns[-1] > MAX_GAP * height:
        return None
    blanks = np.flatnonzero(np.diff(columns) > JOIN * height)
    first = int(columns[blanks[-1] + 1] if blanks.size else columns[0])
    width = int(columns[-1]) + 1 - first
    tall = np.flatnonzero(rows[:, first:columns[-1] + 1].any(axis=1))
    cut_off = first == 0 and start == 0 and left > 0  # it goes on past where we looked
    if cut_off or not WIDTHS[0] * height <= width <= WIDTHS[1] * height or tall[-1] - tall[0] + 1 < MIN_TALL * height:
        return None
    line = np.asarray(ImageOps.grayscale(image.crop((box.x0, box.y0, box.x1, box.y1))))
    line = line > threshold if bright_text else line < threshold
    strokes = _thickness(line)
    if _thickness(rows[:, first:columns[-1] + 1]) > SOLIDER * max(1, strokes):
        return None
    inside = np.flatnonzero(line.any(axis=0))
    blank = rows.shape[1] - 1 - int(columns[-1]) + (int(inside[0]) if inside.size else 0)
    widened = Box(max(0, left + start + first - round(MARGIN * height)), box.y0, box.x1, box.y1)
    return Leading(widened, blank >= SPACE * height)


def _thickness(ink: np.ndarray) -> int:
    """The side of the largest solid square of ink."""
    side = 0
    while ink.any():
        ink = ink[1:, 1:] & ink[:-1, 1:] & ink[1:, :-1] & ink[:-1, :-1]
        side += 1
    return side


def leading_text(old: str, new: str) -> str:
    """The one to MAX_ADDED Japanese characters ``new`` has in front of the line ``old``; "" if it is not that."""
    before, after = _letters(old), _letters(new)
    if len(before) < MIN_LINE or len(after) <= len(before):
        return ""
    unshifted = _alike(before, after[:len(before)])
    for added in range(1, MAX_ADDED + 1):
        front, rest = after[:added], after[added:]
        shifted = _alike(before, rest)
        if shifted < SAME_LINE or shifted <= unshifted:
            continue
        japanese = all(is_kana(c) or is_kanji(c) for c in front) and front[0] not in _NEVER_FIRST
        return front if japanese and new.lstrip().startswith(front) else ""  # nothing dropped from before it
    return ""


def _letters(text: str) -> str:
    return "".join(c for c in text if c.isalnum() or is_kana(c) or is_kanji(c))


def _alike(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()
