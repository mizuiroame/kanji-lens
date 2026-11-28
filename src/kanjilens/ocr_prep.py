"""Make game screenshots look like what manga-ocr was trained on.

manga-ocr expects one tight block of dark text on a light background. Game
text boxes are often light-on-dark, framed by decorative borders and span
several lines; each of those hurts accuracy a lot. So we:

1. convert to grayscale and invert when the background is dark,
2. blank out long straight frame lines,
3. split into text lines (horizontal) or columns (vertical text, right->left),
4. hand each piece, padded, to the recogniser.
"""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageOps

INK_DELTA = 60  # grey levels away from background that count as ink
FRAME_FRACTION = 0.6  # a row/col this full of ink is a border, not text
MIN_BAND_PX = 6
GAP_MERGE_FRACTION = 0.25  # merge bands separated by less than this * median band size
PAD_PX = 8
VERTICAL_ASPECT = 1.5  # taller than wide by this much => vertical writing
SPARSE_INK_FRACTION = 0.15  # bands with less ink than this * the inkiest band are noise
SPARSE_SIZE_FRACTION = 0.4  # ...or thinner than this * the thickest band
MIN_LINE_PX = 32  # lines thinner than this are upscaled before OCR


def normalize(image: Image.Image) -> np.ndarray:
    """Grayscale array with dark text on a light background."""
    gray = np.asarray(ImageOps.grayscale(image), dtype=np.uint8)
    if np.median(gray) < 128:
        gray = 255 - gray
    return gray


def _longest_runs(mask: np.ndarray) -> np.ndarray:
    """Length of the longest run of True in each row."""
    padded = np.pad(mask.astype(np.int8), ((0, 0), (1, 1)))
    edges = np.diff(padded, axis=1)
    longest = np.zeros(mask.shape[0], dtype=int)
    for row in range(mask.shape[0]):
        starts = np.flatnonzero(edges[row] == 1)
        if starts.size:
            ends = np.flatnonzero(edges[row] == -1)
            longest[row] = int((ends - starts).max())
    return longest


def ink_mask(gray: np.ndarray) -> np.ndarray:
    background = np.median(gray)
    mask = (background.astype(int) - gray.astype(int)) > INK_DELTA
    # Erase frame lines: long unbroken runs. Text always has gaps between strokes.
    frame_rows = _longest_runs(mask) > mask.shape[1] * FRAME_FRACTION
    frame_cols = _longest_runs(mask.T) > mask.shape[0] * FRAME_FRACTION
    mask[frame_rows, :] = False
    mask[:, frame_cols] = False
    return mask


def _bands(profile: np.ndarray) -> list[tuple[int, int]]:
    """Runs of non-empty entries in a projection profile, small gaps merged."""
    filled = profile > 0
    bands: list[tuple[int, int]] = []
    start = None
    for i, on in enumerate(filled):
        if on and start is None:
            start = i
        elif not on and start is not None:
            bands.append((start, i))
            start = None
    if start is not None:
        bands.append((start, len(filled)))
    bands = [b for b in bands if b[1] - b[0] >= 2]
    if not bands:
        return []
    median = float(np.median([b - a for a, b in bands]))
    merged = [bands[0]]
    for a, b in bands[1:]:
        if a - merged[-1][1] < median * GAP_MERGE_FRACTION:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return [b for b in merged if b[1] - b[0] >= MIN_BAND_PX]


def _drop_sparse(mask: np.ndarray, bands: list[tuple[int, int]], vertical: bool) -> list[tuple[int, int]]:
    """Discard bands that are leftovers (frame corners, specks), not text.

    The recogniser hallucinates whole phrases from near-empty crops, so it is
    better to skip a band than to OCR it.
    """
    if not bands:
        return []
    ink = [int((mask[:, a:b] if vertical else mask[a:b, :]).sum()) for a, b in bands]
    sizes = [b - a for a, b in bands]
    max_ink, max_size = max(ink), max(sizes)
    return [
        band
        for band, count, size in zip(bands, ink, sizes, strict=True)
        if count >= max_ink * SPARSE_INK_FRACTION and size >= max_size * SPARSE_SIZE_FRACTION
    ]


def is_vertical(mask: np.ndarray) -> bool:
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return False
    height, width = ys.max() - ys.min() + 1, xs.max() - xs.min() + 1
    return height > width * VERTICAL_ASPECT


def split_lines(image: Image.Image) -> list[Image.Image]:
    """Pieces in reading order; returns [] when there is no visible text."""
    gray = normalize(image)
    mask = ink_mask(gray)
    if not mask.any():
        return []
    vertical = is_vertical(mask)
    bands = _drop_sparse(mask, _bands(mask.sum(axis=0 if vertical else 1)), vertical)
    if vertical:
        bands = bands[::-1]  # vertical Japanese reads right to left
    page = Image.fromarray(gray)
    pieces: list[Image.Image] = []
    for a, b in bands:
        sub = mask[:, a:b] if vertical else mask[a:b, :]
        filled = np.nonzero(sub.any(axis=1 if vertical else 0))[0]
        c0, c1 = int(filled.min()), int(filled.max()) + 1
        box = (a, c0, b, c1) if vertical else (c0, a, c1, b)
        piece = _upscale_small(page.crop(box), thickness=b - a)
        pieces.append(ImageOps.expand(piece, border=PAD_PX, fill=255))
    return pieces


def _upscale_small(piece: Image.Image, thickness: int) -> Image.Image:
    """Enlarge tiny text (small game fonts, high resolutions) before recognition.

    Measured on sample captures: 14px-high lines were misread, upscaled to 32px
    they read correctly; larger targets didn't help further.
    """
    if thickness >= MIN_LINE_PX:
        return piece
    factor = MIN_LINE_PX / max(thickness, 1)
    return piece.resize((round(piece.width * factor), round(piece.height * factor)), Image.Resampling.LANCZOS)
