"""What a report holds, gathered from the hover or from a card of the game panel."""

from __future__ import annotations

import io
import logging
from typing import TYPE_CHECKING

from PIL import Image, UnidentifiedImageError

from ..game_cards import LineCard
from ..report import Report
from ..scene.layout import Paragraph, Scene, sentence_span
from ..text.chars import to_hiragana
from .device_status import describe

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)


def _devices(window: MainWindow) -> str:
    return describe(*window.devices())[0]


def _game(window: MainWindow) -> str:
    target = window.hover.target
    return target.label if target is not None else ""


def _boxes(paragraph: Paragraph) -> tuple[tuple[int, int, int, int], ...]:
    return tuple((line.box.x0, line.box.y0, line.box.x1, line.box.y1) for line in paragraph.lines)


def _word(window: MainWindow, paragraph: Paragraph, start: int) -> str:
    """The word that starts there, with its reading and its dictionary form."""
    for aw in window.ctx.reader.annotate(paragraph.text):
        if paragraph.text.startswith(aw.word.surface, start):
            word = aw.word
            reading = to_hiragana(word.reading)
            source = ", as the game reads it" if word.from_game else ""
            form = f" · dictionary form {word.lemma}" if word.lemma != word.surface else ""
            return f"{word.surface} ({reading}{source}){form}"
    return ""


def from_hover(window: MainWindow) -> tuple[Report, Image.Image | None] | None:
    """The word on the hover card, the line it is in and the game it was read from; None if nothing was read."""
    shown, scene, picture = window.hover.shown_word(), window.hover.frame_scene(), window.hover.frame_image()
    if shown is None and (scene is None or not scene.lines):
        return None
    if shown is not None:
        paragraph, start, shown_on = shown
        picture = shown_on or picture  # the picture the word was read from: its boxes are in it
        s0, s1 = sentence_span(paragraph.text, start)
        translation = window.translations.translation(paragraph.text[s0:s1])
        text, word, boxes = paragraph.text, _word(window, paragraph, start), _boxes(paragraph)
    else:  # nothing under the mouse: everything on the screen
        text, word, translation = "\n".join(p.text for p in scene.paragraphs), "", ""
        boxes = tuple(b for p in scene.paragraphs for b in _boxes(p))
    size = picture.size if picture is not None else None
    return Report("read", "", text, translation, word, boxes, size, _game(window), _devices(window)), picture


def _on_screen(scene: Scene | None, text: str) -> Paragraph | None:
    return next((p for p in scene.paragraphs if p.text == text), None) if scene is not None else None


def _picture(jpeg: bytes) -> Image.Image | None:
    try:
        picture = Image.open(io.BytesIO(jpeg))
        picture.load()
    except (OSError, UnidentifiedImageError):
        log.warning("the picture kept with a card could not be opened", exc_info=True)
        return None
    return picture


def from_card(window: MainWindow, card: LineCard) -> tuple[Report, Image.Image | None]:
    """A line of the game panel: with the game as it is now if the line is still there, else its small picture."""
    paragraph = _on_screen(window.hover.frame_scene(), card.text)
    picture = window.hover.frame_image() if paragraph is not None else None
    if picture is None and card.picture:
        picture = _picture(card.picture)
    report = Report("read", "", card.text, window.translations.translation(card.text), "",
                    _boxes(paragraph) if paragraph is not None else (),
                    picture.size if picture is not None else None, _game(window), _devices(window))
    return report, picture
