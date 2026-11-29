"""Where every character of the OCR'd text sits on screen, and what's under the cursor.

manga-ocr returns text without positions, so characters are placed
proportionally along their detected line box. Japanese is close to monospaced
(kana, kanji and full-width punctuation share one em), so this lands on the
right character in practice.
"""

from __future__ import annotations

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

    def char_index_at(self, x: float, y: float) -> int | None:
        if not self.text or not self.box.contains(x, y):
            return None
        if self.box.vertical:
            ratio = (y - self.box.y0) / max(self.box.height, 1)
        else:
            ratio = (x - self.box.x0) / max(self.box.width, 1)
        return min(len(self.text) - 1, max(0, int(ratio * len(self.text))))

    def char_span_box(self, start: int, end: int) -> Box:
        """Screen box covering characters [start, end) of this line."""
        n = max(len(self.text), 1)
        b = self.box
        if b.vertical:
            step = b.height / n
            return Box(b.x0, round(b.y0 + start * step), b.x1, round(b.y0 + end * step))
        step = b.width / n
        return Box(round(b.x0 + start * step), b.y0, round(b.x0 + end * step), b.y1)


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


def make_paragraph(lines: list[TextLine]) -> Paragraph:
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


@dataclass(frozen=True)
class Hit:
    paragraph: Paragraph
    offset: int  # character offset in paragraph.text


@dataclass(frozen=True)
class Scene:
    paragraphs: tuple[Paragraph, ...] = ()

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
