"""Hover mode: read text where it is on the game and explain whatever the mouse is over.

Two timers drive it:
* scan (~2/s): grab the target, detect + OCR changed lines in the background
  (SceneTracker), keep the latest Scene with its screen mapping;
* cursor (~20/s): map the mouse into the Scene, find the word under it and
  show the card + underline. Pure lookups, no OCR, so it feels instant.
"""

from __future__ import annotations

import io
import logging
import sys
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PIL import Image
from PySide6.QtCore import QObject, QPoint, QRect, QTimer, Signal
from PySide6.QtGui import QCursor

from .. import translate
from ..annotate import AnnotatedWord, word_at, word_spans
from ..scene.detect import TextDetector
from ..scene.layout import Paragraph, Scene, sentence_span
from ..scene.tracker import SceneTracker
from ..study import Context
from . import detail_html, theme
from .hover_popup import HoverCard, WordHighlight
from .loading_overlay import LoadingOverlay
from .targets import Target

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

CAPTURE_EXCLUSION = sys.platform == "win32"
SCAN_INTERVAL_MS = 500
CURSOR_INTERVAL_MS = 50
HIDE_GRACE_MS = 350
TRANSLATION_CACHE = 2000  # more than the sentences of any text pasted in the reader
FLASH_SECONDS = 1.8
RECENT_HOVER_SECONDS = 3.0
BOUNCE_SECONDS = 0.4  # two presses on one word closer than this are one press
FOOTER_HINT = "Ctrl+Alt+S study · Ctrl+Alt+K known / not known · Ctrl+Alt+U furigana back · Ctrl+Alt+H hover off"
NO_TRANSLATION = "(no translation)"
TRANSLATING = "translating…"
LOADING_MODEL = "Loading the text reader…"
READING_SCREEN = "Reading the screen…"
NO_TEXT_YET = "No Japanese text found yet — it will be read when it appears"
SCANS_WITHOUT_TEXT = 8  # after this many finished scans (~4 s), stop saying "reading"
LOADING_NOTICE_MS = 3500  # how long the last message stays
MAX_NOTICE_CHARS = 90
TRANSLATION_NOT_INSTALLED = "Offline translation not installed — run: kanjilens setup --translation"


SNAPSHOT_PX = 1280  # long side of the picture kept with a word to study
SNAPSHOT_QUALITY = 80


def snapshot(image: Image.Image) -> bytes:
    small = image.convert("RGB")  # a copy
    small.thumbnail((SNAPSHOT_PX, SNAPSHOT_PX))
    buffer = io.BytesIO()
    small.save(buffer, "JPEG", quality=SNAPSHOT_QUALITY)
    return buffer.getvalue()


@dataclass(frozen=True)
class _Frame:
    scene: Scene
    rect: QRect  # global logical rect the frame was grabbed from
    scale: float  # image pixels per logical pixel
    image: Image.Image | None = None


@dataclass(frozen=True)
class _Hovered:
    paragraph_text: str
    start: int
    end: int


class HoverSession(QObject):
    stateChanged = Signal(bool)
    textRead = Signal(tuple)  # every paragraph on screen, when the text changes
    wordShown = Signal(str, int)  # paragraph text, index of the word under the mouse

    def __init__(self, window: "MainWindow", detector: TextDetector | None = None) -> None:
        super().__init__(window)
        self.window = window
        self.detector = detector or TextDetector()
        self.tracker = SceneTracker(self.detector, window.ctx.ocr.read_line, read_lines=window.ctx.ocr.read_lines)
        self.target: Target | None = None
        self.card = HoverCard()
        self.highlight = WordHighlight()
        self.loading = LoadingOverlay()
        self._starting = False  # between start() and the first text
        self._preloading = False  # the reader is being loaded ahead (see preload)
        self._closing = False  # the app is quitting: load nothing more
        self._model_ready = False
        self._empty_scans = 0
        self._session = 0  # results of an earlier start() are ignored
        self._frame: _Frame | None = None
        self._busy = False
        self._hovered: _Hovered | None = None
        self._failed: _Hovered | None = None  # word whose card couldn't be drawn: don't retry every tick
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
        self._shown_image: Image.Image | None = None  # the game when the card came up
        self._last_press: tuple[str | None, float] = (None, 0.0)
        self._translation_missing = False
        self._translator = 0  # changes when another one is installed
        self._scan = QTimer(self, interval=SCAN_INTERVAL_MS, timeout=self.scan)
        self._cursor = QTimer(self, interval=CURSOR_INTERVAL_MS, timeout=self.track_cursor)
        self._hide_notice = QTimer(self, singleShot=True, interval=LOADING_NOTICE_MS, timeout=self.loading.hide)
        self._hide = QTimer(self, singleShot=True, interval=HIDE_GRACE_MS, timeout=self._hide_card)

    @property
    def active(self) -> bool:
        return self.target is not None

    # --- lifecycle -------------------------------------------------------------
    def preload(self) -> None:
        """When the app opens: load the text reader while the game starts, not when Hover is pressed."""
        ocr = self.window.ctx.ocr
        if self._closing or not self.window.ctx.settings.preload_reader or ocr.loaded or not ocr.is_cached():
            return  # not downloaded yet: the first start downloads it
        self._preloading = True
        self.window.background.run(self._load_readers, lambda _: self._on_preloaded(None), self._on_preloaded)

    def _load_readers(self) -> None:
        if not self._closing:
            self.window.ctx.ocr.warm_up(download=False)
        if not self._closing:
            self.detector.warm_up()

    def _on_preloaded(self, error: str | None) -> None:
        """Hover may have started meanwhile, waiting for this load."""
        self._preloading = False
        if error is not None:
            log.warning("text reader not loaded ahead: %s", error)
        if not self._starting or self._model_ready:
            return
        if self.window.ctx.ocr.loaded:
            self._on_model_ready(self._session)
        else:
            self._load_model(self._session)  # this one may download it, and says why it fails

    def close(self) -> None:
        """The app is quitting."""
        self._closing = True
        self.stop()

    def _warm_up_translator(self) -> None:
        if not self._closing:
            translate.warm_up()

    def start(self, target: Target) -> None:
        self.stop()
        self.target = target
        self.tracker.reset()
        self._scan.start()
        self._cursor.start()
        self.window.status(f"Hover mode on: {target.label[:60]} — point at Japanese text", 6000)
        self.stateChanged.emit(True)
        self._begin_loading()
        self.window.background.run(self._warm_up_translator, lambda _: None, lambda _: None)  # errors are logged
        self.scan()

    def stop(self) -> None:
        was_active = self.target is not None
        self._end_loading()
        self._scan.stop()
        self._cursor.stop()
        self.target = None
        self._frame = None
        self._last_shown = None
        self._shown_image = None
        self._hide_card()
        if was_active:
            self.stateChanged.emit(False)

    # --- loading notice ----------------------------------------------------------
    def _begin_loading(self) -> None:
        self._session += 1
        session = self._session
        self._starting, self._empty_scans = True, 0
        self._model_ready = self.window.ctx.ocr.loaded
        self._update_loading()
        if not self._model_ready and not self._preloading:  # else _on_preloaded goes on
            self._load_model(session)

    def _load_model(self, session: int) -> None:
        self.window.background.run(
            self.window.ctx.ocr.warm_up,
            lambda _: self._on_model_ready(session),
            lambda message: self._on_model_failed(session, message),
        )

    def _on_model_ready(self, session: int) -> None:
        if session == self._session and self._starting:
            self._model_ready = True
            self.window.status(f"Text reader running on {self.window.ctx.ocr.device}", 6000)
            self._update_loading()

    def _on_model_failed(self, session: int, message: str) -> None:
        if session == self._session and self._starting:
            self._finish_loading(f"Could not load the text reader: {message}")

    def _update_loading(self) -> None:
        """Show the current step over the game; follows it and hides while it's minimised."""
        if not self._starting or self.target is None:
            return
        rect = self.target.rect()
        if rect is None or (self._model_ready and not CAPTURE_EXCLUSION):  # the latter: make way for the scan
            self.loading.hide()
            return
        self.loading.show_message(READING_SCREEN if self._model_ready else LOADING_MODEL, rect)

    def _finish_loading(self, last_message: str) -> None:
        self._starting = False
        rect = self.target.rect() if self.target is not None else None
        if rect is None:
            self.loading.hide()
            return
        self.loading.show_message(last_message[:MAX_NOTICE_CHARS], rect, busy=False)
        self._hide_notice.start()

    def _end_loading(self) -> None:
        self._starting = False
        self._hide_notice.stop()
        self.loading.hide()

    def _count_empty_scan(self) -> None:
        if not (self._starting and self._model_ready):
            return
        self._empty_scans += 1
        if self._empty_scans >= SCANS_WITHOUT_TEXT:
            self._finish_loading(NO_TEXT_YET)

    # --- scanning --------------------------------------------------------------
    def _can_capture_now(self) -> bool:
        # Without capture exclusion (X11) our own overlays would end up in the frame.
        return CAPTURE_EXCLUSION or not (self.card.isVisible() or self.loading.isVisible())

    def scan(self) -> None:
        self._update_loading()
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
        session = self._session
        self.window.background.run(
            lambda: self.tracker.update(image),
            lambda scene: self._on_scene(scene, rect, scale, image) if self._is_current(session) else None,
            lambda message: self._on_scan_error(message) if self._is_current(session) else None,
        )

    def _is_current(self, session: int) -> bool:
        """False for a scan of a window chosen earlier; its text must not reach this session."""
        if session == self._session:
            return True
        self._busy = False
        self.tracker.reset()  # it remembered the old text as already announced
        return False

    def _on_scene(self, scene: Scene | None, rect: QRect, scale: float, image: Image.Image | None = None) -> None:
        self._busy = False
        if scene is None:
            self._count_empty_scan()
            if self._frame is not None:  # same text; just follow the window if it moved
                self._frame = _Frame(self._frame.scene, rect, scale, self._frame.image)
            return
        same_text = self._frame is not None and self._frame.scene.text_signature == scene.text_signature
        self._frame = _Frame(scene, rect, scale, image)
        if scene.lines:
            self._end_loading()
        else:
            self._count_empty_scan()
        self._hovered = None  # positions changed: re-resolve the word under the mouse
        self._failed = None
        if same_text:
            return  # only moved: keep annotations, don't announce
        self._annotated.clear()
        lines = len(scene.lines)
        self.window.status(f"Hover: {lines} text line{'s' * (lines != 1)} found", 3000)
        self.textRead.emit(scene.text_signature)

    def _on_scan_error(self, message: str) -> None:
        self._busy = False
        if self._starting:
            self._finish_loading(f"Could not read the screen: {message}")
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
        if hovered == self._failed:
            return
        if hovered != self._hovered:
            try:
                self._show(frame, hit.paragraph, words, spans, index, pos)
                self._shown_image = frame.image
            except Exception:  # never leave the previous word's card up as if it were this one
                log.exception("could not show %r", words[index].word.surface)
                self._hide_card()
                self._hovered_lemma = None
                self._failed = hovered
                return
            self._hovered = hovered
            self._failed = None
            self.wordShown.emit(hit.paragraph.text, index)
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
        # With the user's report this tells a wrong lookup from a card that wasn't repainted.
        log.info(
            "hover show: lemma=%s known=%s span=%s cursor=%s window=%s scale=%.3f boxes=%s",
            word.lemma, known, spans[index], pos.toTuple(), frame.rect.getRect(), frame.scale,
            [(b.x0, b.y0, b.x1, b.y1) for b in boxes],
        )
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
        self.request_translation(sentence)
        return TRANSLATING

    def forget_translations(self) -> None:
        """There is a new translator."""
        self._translator += 1
        self._translations.clear()
        self._pending_translations.clear()
        self._translation_missing = False

    def translation_state(self, sentence: str) -> tuple[str | None, str]:
        """(translation, or None if there is none yet; what to say meanwhile)."""
        if sentence in self._translations:
            return self._translations[sentence], ""
        if sentence in self._pending_translations:
            return None, TRANSLATING
        return None, TRANSLATION_NOT_INSTALLED if self._translation_missing else ""

    def request_translation(self, sentence: str) -> None:
        """Compute it in the background, unless that is done, under way or impossible."""
        if self._translation_missing or sentence in self._translations or sentence in self._pending_translations:
            return
        self._pending_translations.add(sentence)
        translator = self._translator
        spelled_out = self.window.ctx.reader.names_spelled_out(sentence)
        self.window.background.run(
            lambda: translate.translate(sentence, spelled_out),
            lambda text: self._on_translation(sentence, text, translator),
            lambda message: self._on_translation_error(sentence, message, translator),
        )

    def _is_outdated(self, sentence: str, translator: int) -> bool:
        """The answer is from the translator there was before (or from before a name was marked)."""
        if translator == self._translator:
            return False
        if self._current_sentence == sentence:
            self.request_translation(sentence)
        return True

    def _on_translation(self, sentence: str, text: str, translator: int) -> None:
        if self._is_outdated(sentence, translator):
            return
        self._pending_translations.discard(sentence)
        self._translations[sentence] = text or NO_TRANSLATION
        self.window.on_translated(sentence, text)
        if len(self._translations) > TRANSLATION_CACHE:
            self._translations.pop(next(iter(self._translations)))
        # Only touch the card if it still shows this sentence (the mouse may have moved on).
        if self._current_sentence == sentence and self.card.isVisible():
            self.card.set_translation(self._translations[sentence])

    def _on_translation_error(self, sentence: str, message: str, translator: int) -> None:
        if self._is_outdated(sentence, translator):
            return
        self._pending_translations.discard(sentence)
        log.info("translation failed: %s", message)
        if any(hint in message for hint in ("not installed", "model missing")):
            self._translation_missing = True  # permanent: stop asking
            text = TRANSLATION_NOT_INSTALLED
        else:
            text = "(translation failed — hover again to retry)"  # transient: not cached
        if self._current_sentence == sentence and self.card.isVisible():
            self.card.set_translation(text)
        self.window.on_translation_failed(sentence, text)

    def _banner(self, lemma: str) -> str:
        """Big confirmation at the top of the card — only on the word it is about."""
        if self._flash and lemma == self._flash_lemma and time.monotonic() < self._flash_until:
            return f'<div style="font-size:13pt; font-weight:600; margin-bottom:6px;">{self._flash}</div>'
        return ""

    def mark_hovered(self, known: bool) -> None:
        """Set the hovered word's state (Ctrl+Alt+U = not known); repeating it changes nothing."""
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

    def translation(self, sentence: str) -> str:
        """What is already known of it; empty if nothing."""
        text = self._translations.get(sentence, "")
        return "" if text == NO_TRANSLATION else text

    def picture(self, text: str) -> bytes | None:
        """The game as it was last read, if that text is on it."""
        frame = self._frame
        if frame is None or frame.image is None or text not in frame.scene.text_signature:
            return None
        return snapshot(frame.image)

    def study_hovered(self) -> None:
        """Ctrl+Alt+S: study the word under the mouse, with the sentence and the picture it is in."""
        lemma, last = self._hovered_lemma, self._last_shown
        if lemma is None or last is None or not (self.card.isVisible() or self._recently_hovered()):
            return
        paragraph, start, _ = last
        s0, s1 = sentence_span(paragraph.text, start)
        sentence = paragraph.text[s0:s1]
        picture = snapshot(self._shown_image) if self._shown_image is not None else None
        added = self.window.start_studying(lemma, Context(sentence, start - s0, self.translation(sentence), picture))
        message = "added to Study" if added else "already in Study"
        self._flash = f'<span style="color:{theme.RUBY};">★ {message}</span>'
        self._flash_lemma = lemma
        self._flash_until = time.monotonic() + FLASH_SECONDS
        self.refresh_known()

    def known_hotkey(self) -> None:
        """Ctrl+Alt+K: mark, or unmark if already known. A key bounce must not undo it."""
        now = time.monotonic()
        lemma, pressed_at = self._last_press
        if lemma == self._hovered_lemma and now - pressed_at < BOUNCE_SECONDS:
            return
        self._last_press = (self._hovered_lemma, now)
        self.toggle_known_hovered()

    def toggle_known_hovered(self) -> None:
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
        self._show(self._frame, paragraph, words, spans, index, pos)
        self._hovered = _Hovered(paragraph.text, *spans[index])

    def _recently_hovered(self) -> bool:
        return time.monotonic() - self._hovered_at < RECENT_HOVER_SECONDS
