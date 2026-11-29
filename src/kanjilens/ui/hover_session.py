"""Hover mode: read text where it is on the game and explain whatever the mouse is over.

Two timers drive it:
* scan (~2/s): grab the target, detect + OCR changed lines in the background
  (SceneTracker), keep the latest Scene with its screen mapping;
* cursor (~20/s): map the mouse into the Scene, find the word under it and
  show the card + underline. Pure lookups, no OCR, so it feels instant.
"""

from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, QRect, QTimer, Signal
from PySide6.QtGui import QCursor

from .. import translate
from ..annotate import AnnotatedWord, word_at, word_spans
from ..scene.detect import TextDetector
from ..scene.layout import Paragraph, Scene, sentence_span
from ..scene.tracker import SceneTracker
from . import detail_html, theme
from .hover_popup import HoverCard, WordHighlight
from .targets import Target

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

SCAN_INTERVAL_MS = 500
CURSOR_INTERVAL_MS = 50
HIDE_GRACE_MS = 350
TRANSLATION_CACHE = 200
FLASH_SECONDS = 1.8
RECENT_HOVER_SECONDS = 3.0
FOOTER_HINT = "Ctrl+Alt+K mark known · Ctrl+Alt+U furigana back · Ctrl+Alt+H hover off"
TRANSLATING = "translating…"
TRANSLATION_NOT_INSTALLED = "Offline translation not installed — run: kanjilens setup --translation"


@dataclass(frozen=True)
class _Frame:
    scene: Scene
    rect: QRect  # global logical rect the frame was grabbed from
    scale: float  # image pixels per logical pixel


@dataclass(frozen=True)
class _Hovered:
    paragraph_text: str
    start: int
    end: int


class HoverSession(QObject):
    stateChanged = Signal(bool)

    def __init__(self, window: "MainWindow", detector: TextDetector | None = None) -> None:
        super().__init__(window)
        self.window = window
        self.detector = detector or TextDetector()
        self.tracker = SceneTracker(self.detector, window.ctx.ocr.read_line)
        self.target: Target | None = None
        self.card = HoverCard()
        self.highlight = WordHighlight()
        self._frame: _Frame | None = None
        self._busy = False
        self._hovered: _Hovered | None = None
        self._hovered_lemma: str | None = None
        self._annotated: dict[str, list[AnnotatedWord]] = {}
        self._translations: dict[str, str] = {}
        self._pending_translations: set[str] = set()
        self._current_sentence = ""
        self._flash = ""
        self._flash_lemma = ""
        self._flash_until = 0.0
        self._hovered_at = 0.0
        self._last_shown = None
        self._translation_missing = False
        self._scan = QTimer(self, interval=SCAN_INTERVAL_MS, timeout=self.scan)
        self._cursor = QTimer(self, interval=CURSOR_INTERVAL_MS, timeout=self.track_cursor)
        self._hide = QTimer(self, singleShot=True, interval=HIDE_GRACE_MS, timeout=self._hide_card)

    @property
    def active(self) -> bool:
        return self.target is not None

    # --- lifecycle -------------------------------------------------------------
    def start(self, target: Target) -> None:
        self.stop()
        self.target = target
        self.tracker.reset()
        self._scan.start()
        self._cursor.start()
        self.window.status(f"Hover mode on: {target.label[:60]} — point at Japanese text", 6000)
        self.stateChanged.emit(True)
        self.scan()

    def stop(self) -> None:
        was_active = self.target is not None
        self._scan.stop()
        self._cursor.stop()
        self.target = None
        self._frame = None
        self._last_shown = None
        self._hide_card()
        if was_active:
            self.stateChanged.emit(False)

    # --- scanning --------------------------------------------------------------
    def _can_capture_now(self) -> bool:
        # Without capture exclusion (X11) our card would end up in the frame.
        return sys.platform == "win32" or not self.card.isVisible()

    def scan(self) -> None:
        if self.target is None or self._busy or not self._can_capture_now():
            return
        rect = self.target.rect()
        if rect is None or rect.width() < 8 or rect.height() < 8:
            return  # minimised or closed; keep trying quietly
        image = self.target.grab(rect)
        if image is None:
            return
        scale = image.width / max(rect.width(), 1)
        self._busy = True
        self.window.background.run(lambda: self.tracker.update(image), lambda scene: self._on_scene(scene, rect, scale), self._on_scan_error)

    def _on_scene(self, scene: Scene | None, rect: QRect, scale: float) -> None:
        self._busy = False
        if scene is None:
            if self._frame is not None:  # same text; just follow the window if it moved
                self._frame = _Frame(self._frame.scene, rect, scale)
            return
        same_text = self._frame is not None and self._frame.scene.text_signature == scene.text_signature
        self._frame = _Frame(scene, rect, scale)
        self._hovered = None  # positions changed: re-resolve the word under the mouse
        if same_text:
            return  # only moved: keep annotations, don't announce
        self._annotated.clear()
        lines = len(scene.lines)
        self.window.status(f"Hover: {lines} text line{'s' * (lines != 1)} found", 3000)

    def _on_scan_error(self, message: str) -> None:
        self._busy = False
        self.window.status(f"Hover scan failed: {message}")

    # --- cursor ------------------------------------------------------------------
    def _words(self, paragraph: Paragraph) -> list[AnnotatedWord]:
        text = paragraph.text
        if text not in self._annotated:
            self._annotated[text] = self.window.ctx.reader.annotate(text)
        return self._annotated[text]

    def track_cursor(self) -> None:
        frame = self._frame
        pos = QCursor.pos()
        if frame is None or not frame.rect.contains(pos) or self.target is None or not self.target.under_cursor():
            self._schedule_hide()
            return
        x = (pos.x() - frame.rect.x()) * frame.scale
        y = (pos.y() - frame.rect.y()) * frame.scale
        hit = frame.scene.hit(x, y)
        if hit is None:
            self._schedule_hide()
            return
        words = self._words(hit.paragraph)
        spans = word_spans(hit.paragraph.text, words)
        index = word_at(spans, hit.offset)
        if index is None or not words[index].word.is_content:
            self._schedule_hide()
            return
        self._hide.stop()
        start, end = spans[index]
        hovered = _Hovered(hit.paragraph.text, start, end)
        if hovered != self._hovered:
            self._hovered = hovered
            self._show(frame, hit.paragraph, words, spans, index, pos)
        else:
            self.card.show_near(pos)

    def _show(self, frame: _Frame, paragraph: Paragraph, words, spans, index: int, pos: QPoint) -> None:
        word = words[index].word
        self._hovered_lemma = word.lemma
        self._hovered_at = time.monotonic()
        self._last_shown = (paragraph, spans[index][0], pos)
        detail = self.window.ctx.reader.detail(word)
        known = self.window.ctx.known.is_word_known(word.lemma)
        s0, s1 = sentence_span(paragraph.text, spans[index][0])
        sentence_idx = [i for i, (a, b) in enumerate(spans) if a >= s0 and b <= s1]
        sentence_words = [words[i] for i in sentence_idx]
        highlight = sentence_idx.index(index) if index in sentence_idx else None
        sentence = paragraph.text[s0:s1]
        self.card.show_word(
            self._banner(word.lemma) + detail_html.hover_html(detail, known),
            sentence_words,
            highlight,
            self._translation_text(sentence),
            FOOTER_HINT,
        )
        self.card.show_near(pos)
        boxes = paragraph.span_boxes(*spans[index])
        self.highlight.show_rects([self._to_global(frame, b) for b in boxes])

    @staticmethod
    def _to_global(frame: _Frame, box) -> QRect:
        s = frame.scale
        return QRect(
            frame.rect.x() + round(box.x0 / s), frame.rect.y() + round(box.y0 / s),
            round(box.width / s), round(box.height / s),
        )

    def _schedule_hide(self) -> None:
        if self.card.isVisible() and not self._hide.isActive():
            self._hide.start()

    def _hide_card(self) -> None:
        self._hovered = None
        self.card.hide()
        self.highlight.hide()

    # --- translation & known words ---------------------------------------------------
    def _translation_text(self, sentence: str) -> str:
        """Cached translation, or a status line while one is computed in the background."""
        self._current_sentence = sentence
        if sentence in self._translations:
            return self._translations[sentence]
        if self._translation_missing:
            return TRANSLATION_NOT_INSTALLED
        if sentence not in self._pending_translations:
            self._pending_translations.add(sentence)
            self.window.background.run(
                lambda: translate.translate(sentence),
                lambda text: self._on_translation(sentence, text),
                lambda message: self._on_translation_error(sentence, message),
            )
        return TRANSLATING

    def _on_translation(self, sentence: str, text: str) -> None:
        self._pending_translations.discard(sentence)
        self._translations[sentence] = text or "(no translation)"
        if len(self._translations) > TRANSLATION_CACHE:
            self._translations.pop(next(iter(self._translations)))
        # Only touch the card if it still shows this sentence (the mouse may have moved on).
        if self._current_sentence == sentence and self.card.isVisible():
            self.card.set_translation(self._translations[sentence])

    def _on_translation_error(self, sentence: str, message: str) -> None:
        self._pending_translations.discard(sentence)
        log.info("translation failed: %s", message)
        if any(hint in message for hint in ("not installed", "model missing")):
            self._translation_missing = True  # permanent: stop asking
            text = TRANSLATION_NOT_INSTALLED
        else:
            text = "(translation failed — hover again to retry)"  # transient: not cached
        if self._current_sentence == sentence and self.card.isVisible():
            self.card.set_translation(text)

    def _banner(self, lemma: str) -> str:
        """Big confirmation at the top of the card — only on the word it is about."""
        if self._flash and lemma == self._flash_lemma and time.monotonic() < self._flash_until:
            return f'<div style="font-size:13pt; font-weight:600; margin-bottom:6px;">{self._flash}</div>'
        return ""

    def mark_hovered(self, known: bool) -> None:
        """Ctrl+Alt+K = known, Ctrl+Alt+U = not known. Idempotent on purpose:
        a toggle flipped back and forth on repeated presses, which made the
        card jump between two layouts ("vibrate") and left words in a random state."""
        lemma = self._hovered_lemma
        recent = self._recently_hovered()
        log.info("mark hotkey: known=%s lemma=%s card_visible=%s recent=%s", known, lemma, self.card.isVisible(), recent)
        # Pressing the chord can briefly hide the card (focus/menu changes in the
        # game), so a word hovered a moment ago still counts.
        if lemma is None or not (self.card.isVisible() or recent):
            return
        store = self.window.ctx.known
        changed = store.is_word_known(lemma) != known
        if known:
            store.add_word(lemma)
            self._flash = f'<span style="color:{theme.JLPT_COLORS[5]};">✓ marked as known</span>'
        else:
            store.remove_word(lemma)
            self._flash = f'<span style="color:{theme.RUBY};">furigana back on</span>'
        self._flash_lemma = lemma
        self._flash_until = time.monotonic() + FLASH_SECONDS
        if changed:
            self.window.known_changed()  # main reader + this card
        else:
            self.refresh_known()  # just (re)show the confirmation, nothing else moves

    def toggle_known_hovered(self) -> None:  # kept for the reader's K key semantics / tests
        lemma = self._hovered_lemma
        self.mark_hovered(not (lemma and self.window.ctx.known.is_word_known(lemma)))

    def refresh_known(self) -> None:
        """Known words changed: redraw the card for the SAME word right away.

        Re-resolving the mouse can fail at that instant (the game reacting to
        Alt, a scan landing, the cursor a pixel off the text), which left the
        card unchanged and made Ctrl+Alt+K look like it did nothing.
        """
        self._annotated.clear()
        last = self._last_shown
        if last is None or self._frame is None or not (self.card.isVisible() or self._recently_hovered()):
            self._hovered = None
            return
        paragraph, start, pos = last
        current = QCursor.pos()
        if self._frame.rect.contains(current):
            pos = current  # don't jump back to where the card was first opened
        words = self._words(paragraph)
        spans = word_spans(paragraph.text, words)
        index = word_at(spans, start)
        if index is None:
            self._hovered = None
            return
        self._hide.stop()
        self._hovered = _Hovered(paragraph.text, *spans[index])
        self._show(self._frame, paragraph, words, spans, index, pos)

    def _recently_hovered(self) -> bool:
        return time.monotonic() - self._hovered_at < RECENT_HOVER_SECONDS
