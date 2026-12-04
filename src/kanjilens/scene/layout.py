"""Where every character of the OCR'd text sits on screen, and what's under the cursor.

manga-ocr returns text without positions, so characters are placed
proportionally along their detected line box. Japanese is close to monospaced
(kana, kanji and full-width punctuation share one em), so this lands on the
right character in practice.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .detect import Box

PARAGRAPH_GAP = 1.8  # lines closer than this * line height belong to one paragraph
PARAGRAPH_INDENT = 2.5  # ...and start within this * line height of each other
SENTENCE_END = re.compile(r"[。！？!?…]+[」』）)]*")


@dataclass(frozen=True)
class TextLine:
    box: Box
    text: str
    # Character grid along the line (x for horizontal, y for vertical text).
    # Set from the whole paragraph by make_paragraph; None = spread over the box.
    origin: float | None = None
    pitch: float | None = None

    def _grid(self) -> tuple[float, float]:
        if self.origin is not None and self.pitch:
            return self.origin, self.pitch
        n = max(len(self.text), 1)
        if self.box.vertical:
            return float(self.box.y0), self.box.height / n
        return float(self.box.x0), self.box.width / n

    def char_index_at(self, x: float, y: float) -> int | None:
        if not self.text or not self.box.contains(x, y):
            return None
        origin, pitch = self._grid()
        along = y if self.box.vertical else x
        return min(len(self.text) - 1, max(0, int((along - origin) // pitch)))

    def char_span_box(self, start: int, end: int) -> Box:
        """Screen box covering characters [start, end) of this line."""
        origin, pitch = self._grid()
        b = self.box
        a, z = round(origin + start * pitch), round(origin + end * pitch)
        if b.vertical:
            return Box(b.x0, a, b.x1, z)
        return Box(a, b.y0, z, b.y1)


@dataclass(frozen=True)
class Paragraph:
    lines: tuple[TextLine, ...]
    offsets: tuple[int, ...] = field(default=())  # start of each line within ``text``

    @property
    def text(self) -> str:
        return "".join(line.text for line in self.lines)

    def locate(self, offset: int) -> tuple[TextLine, int]:
        """Line and in-line index for a paragraph character offset."""
        for line, start in zip(self.lines, self.offsets, strict=True):
            if start <= offset < start + len(line.text):
                return line, offset - start
        return self.lines[-1], max(0, len(self.lines[-1].text) - 1)

    def span_boxes(self, start: int, end: int) -> list[Box]:
        """Screen boxes for characters [start, end) — one per line they cross."""
        boxes = []
        for line, line_start in zip(self.lines, self.offsets, strict=True):
            a, b = max(start, line_start), min(end, line_start + len(line.text))
            if a < b:
                boxes.append(line.char_span_box(a - line_start, b - line_start))
        return boxes


GRID_MIN_CHARS = 4  # lines this long define the paragraph's character pitch
SAME_SIZE_RATIO = 0.6  # lines thinner/thicker than this vs. the paragraph's are another font size
SNAP_BIAS = 0.2  # edge within the last 20% of a cell = the line starts at the next cell


def _same_size(line: TextLine, thickness: int) -> bool:
    if len(line.text) < GRID_MIN_CHARS:
        return True  # 「 or … alone has a thin box; its thickness says nothing about the font size
    return SAME_SIZE_RATIO <= line.box.thickness / max(thickness, 1) <= 1 / SAME_SIZE_RATIO


def _with_grid(lines: list[TextLine]) -> list[TextLine]:
    """Snap every line of a paragraph to one monospaced character grid.

    Japanese is set on a fixed pitch and lines share a left margin, but the
    detector's box edges are unreliable: it cuts the thin stroke of a leading
    「 or 『, which shifted every character on that line by half a cell and
    sent the mouse to the neighbouring word. Pitch comes from the paragraph's
    long lines (their median width per character); each line's start is its
    box edge snapped to the paragraph's grid. Lines set in another character
    size (a logo's small second column) keep their own box.
    """
    if not lines:
        return lines
    vertical = lines[0].box.vertical
    long_lines = [l for l in lines if len(l.text) >= GRID_MIN_CHARS]
    if not long_lines:
        return lines
    reference = sorted(l.box.thickness for l in long_lines)[len(long_lines) // 2]
    long_lines = [l for l in long_lines if _same_size(l, reference)]
    sizes = sorted((l.box.height if vertical else l.box.width) / len(l.text) for l in long_lines)
    pitch = sizes[len(sizes) // 2]
    margin = min((l.box.y0 if vertical else l.box.x0) for l in lines if _same_size(l, reference))
    snapped = []
    for line in lines:
        if not _same_size(line, reference):
            snapped.append(line)
            continue
        edge = line.box.y0 if vertical else line.box.x0
        # A lost bracket stroke only makes the box start LATE (by up to ~3/4 of a
        # cell); a real indent moves it by at least a whole cell. So take the
        # cell the edge falls in, unless it is almost at the next one.
        origin = margin + math.floor((edge - margin) / pitch + SNAP_BIAS) * pitch
        snapped.append(TextLine(line.box, line.text, origin, pitch))
    return snapped


def make_paragraph(lines: list[TextLine]) -> Paragraph:
    lines = _with_grid(lines)
    offsets, pos = [], 0
    for line in lines:
        offsets.append(pos)
        pos += len(line.text)
    return Paragraph(tuple(lines), tuple(offsets))


def _continues(prev: TextLine, line: TextLine) -> bool:
    a, b = prev.box, line.box
    if a.vertical != b.vertical:
        return False
    size = max(a.thickness, b.thickness)
    if a.vertical:  # next column to the left, starting near the same top
        return 0 <= a.x0 - b.x1 <= size * PARAGRAPH_GAP and abs(a.y0 - b.y0) <= size * PARAGRAPH_INDENT
    return 0 <= b.y0 - a.y1 <= size * PARAGRAPH_GAP and abs(a.x0 - b.x0) <= size * PARAGRAPH_INDENT


def paragraphs(lines: list[TextLine]) -> list[Paragraph]:
    """Group lines (already in reading order) into paragraphs so sentences span line breaks."""
    groups: list[list[TextLine]] = []
    for line in lines:
        if not line.text:
            continue
        # Any open paragraph may continue: unrelated text (a logo, a button) can sit
        # between two lines of the same paragraph in reading order.
        target = next((g for g in reversed(groups) if _continues(g[-1], line)), None)
        if target is not None:
            target.append(line)
        else:
            groups.append([line])
    return [make_paragraph(g) for g in groups]


def sentence_span(text: str, offset: int) -> tuple[int, int]:
    """[start, end) of the sentence containing ``offset`` (ends kept with their closing quotes)."""
    start = 0
    for match in SENTENCE_END.finditer(text):
        if match.end() > offset:
            return start, match.end()
        start = match.end()
    return start, len(text)


def sentences(text: str) -> list[str]:
    """The sentences of a text, as ``sentence_span`` gives them."""
    found, start = [], 0
    while start < len(text):
        start, end = sentence_span(text, start)
        if text[start:end].strip():
            found.append(text[start:end])
        start = end
    return found


@dataclass(frozen=True)
class Hit:
    paragraph: Paragraph
    offset: int  # character offset in paragraph.text


@dataclass(frozen=True)
class Scene:
    paragraphs: tuple[Paragraph, ...] = ()
    readings: tuple[tuple[str, str, str], ...] = ()  # (kanji, reading, what follows) from the game's furigana

    @staticmethod
    def from_lines(lines: list[TextLine]) -> "Scene":
        return Scene(tuple(paragraphs(lines)))

    @property
    def lines(self) -> tuple[TextLine, ...]:
        return tuple(line for p in self.paragraphs for line in p.lines)

    @property
    def text_signature(self) -> tuple[str, ...]:
        return tuple(p.text for p in self.paragraphs)

    def hit(self, x: float, y: float) -> Hit | None:
        for paragraph in self.paragraphs:
            for line, start in zip(paragraph.lines, paragraph.offsets, strict=True):
                index = line.char_index_at(x, y)
                if index is not None:
                    return Hit(paragraph, start + index)
        return None
