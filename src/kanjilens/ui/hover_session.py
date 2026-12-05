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
from ..text.align import find_meaning, glosses_of, highlighted_html
from . import detail_html, theme
from .hover_popup import HoverCard, WordHighlight
from .loading_overlay import LoadingOverlay
from .targets import Target
from .translations import (
    NO_TRANSLATION,
    TRANSLATING,
    TRANSLATION_FAILED,
    TRANSLATION_NOT_INSTALLED,
)

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

CAPTURE_EXCLUSION = sys.platform == "win32"
SCAN_INTERVAL_MS = 500
CURSOR_INTERVAL_MS = 30
HIDE_GRACE_MS = 350
FLASH_SECONDS = 1.8
RECENT_HOVER_SECONDS = 3.0
BOUNCE_SECONDS = 0.4  # two presses on one word closer than this are one press
FOOTER_HINT = "Ctrl+Alt+S study · Ctrl+Alt+K known / not known · Ctrl+Alt+U furigana back · Ctrl+Alt+H hover off"
LOADING_MODEL = "Loading the text reader…"
DOWNLOADING_MODEL = "Downloading the text reader (440 MB, only once)…"
READING_SCREEN = "Reading the screen…"
NO_TEXT_YET = "No Japanese text found yet — it will be read when it appears"
SCANS_WITHOUT_TEXT = 8  # after this many finished scans (~4 s), stop saying "reading"
LOADING_NOTICE_MS = 3500  # how long the last message stays
MAX_NOTICE_CHARS = 90
NOTES = frozenset({NO_TRANSLATION, TRANSLATING, TRANSLATION_FAILED, TRANSLATION_NOT_INSTALLED})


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
    wordShown = Signal(str, int, int)  # paragraph text, index of the word under the mouse, where it starts
    scanned = Signal(tuple)  # after every finished scan: the paragraphs on screen, changed or not

    def __init__(self, window: "MainWindow", detector: TextDetector | None = None) -> None:
        super().__init__(window)
        self.window = window
        self.detector = detector or TextDetector(use_gpu=window.ctx.settings.use_gpu)
        self.translations = window.translations
        self.translations.translated.connect(self._on_translated)
        self.translations.failed.connect(self._show_translation)
        self.tracker = SceneTracker(self.detector, window.ctx.ocr.read_line, read_lines=window.ctx.ocr.read_lines,
                                    read_rubies=window.ctx.ocr.read_lines_once)
        self.target: Target | None = None
        self.card = HoverCard()
        self.highlight = WordHighlight()
        self.loading = LoadingOverlay()
        self._starting = False  # between start() and the first text
        self._downloading = False  # the text reader isn't on disk yet
        self._preloading = False  # the reader is being loaded ahead (see preload)
        self._closing = False  # the app is quitting: load nothing more
        self._model_ready = False
        self._empty_scans = 0
        self._session = 0  # results of an earlier start() are ignored
        self._frame: _Frame | None = None
        self._busy = False
        self._again = False  # read_now() during a scan: one more right after it
        self._hovered: _Hovered | None = None
        self._placed_on: _Frame | None = None  # the frame the card and underline were placed from
        self._glosses: tuple[str, ...] = ()  # the meanings of the word on the card, to mark in the translation
        self._failed: _Hovered | None = None  # word whose card couldn't be drawn: don't retry every tick
        self._hovered_lemma: str | None = None
        self._annotated: dict[str, list[AnnotatedWord]] = {}
        self._flash = ""
        self._flash_lemma = ""
        self._flash_until = 0.0
        self._hovered_at = 0.0
        self._last_shown = None
        self._shown_image: Image.Image | None = None  # the game when the card came up
        self._last_press: tuple[str | None, float] = (None, 0.0)
        self._last_study: tuple[str | None, float] = (None, 0.0)
        self._redraws = 0  # refresh_known calls: to redraw the card once, not twice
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
        self._again = False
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
        self._downloading = not self._model_ready and not self.window.ctx.ocr.is_cached()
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
        waiting = DOWNLOADING_MODEL if self._downloading else LOADING_MODEL
        self.loading.show_message(READING_SCREEN if self._model_ready else waiting, rect)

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

    def read_now(self) -> None:
        """Scan now, or right after the scan under way: its picture may be from before the text changed."""
        if self._busy:
            self._again = True
        else:
            self.scan()

    def frame_image(self) -> Image.Image | None:
        """The game as it was last read."""
        return self._frame.image if self._frame is not None else None

    def frame_scene(self) -> Scene | None:
        """The text as it was last read."""
        return self._frame.scene if self._frame is not None else None

    def shown_word(self) -> tuple[Paragraph, int, Image.Image | None] | None:
        """The paragraph of the word on the card, where the word starts in it and the game it was read from."""
        if self._last_shown is None:
            return None
        return self._last_shown[0], self._last_shown[1], self._shown_image

    def _scan_finished(self) -> None:
        self.scanned.emit(self._frame.scene.text_signature if self._frame is not None else ())
        if self._again:
            self._again = False
            QTimer.singleShot(0, self.scan)

    def _on_scene(self, scene: Scene | None, rect: QRect, scale: float, image: Image.Image | None = None) -> None:
        self._take_scene(scene, rect, scale, image)
        self._scan_finished()

    def _take_scene(self, scene: Scene | None, rect: QRect, scale: float, image: Image.Image | None) -> None:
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
        self._failed = None  # the word under the mouse is found again; the card is drawn again only for another
        if scene.readings and self.window.ctx.reader.learn_readings(scene.readings):
            self._annotated.clear()  # the game's furigana: its words are read so from now on
            log.info("readings from the game's furigana: %s", scene.readings)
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
        self._scan_finished()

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
        if index is None or not words[index].word.explained:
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
            self.wordShown.emit(hit.paragraph.text, index, start)
        elif frame is not self._placed_on:  # the same word, read again or moved with the window
            self._place(frame, hit.paragraph, spans[index])

    def _show(self, frame: _Frame, paragraph: Paragraph, words, spans, index: int, pos: QPoint) -> None:
        word = words[index].word
        self._hovered_lemma = word.lemma if word.is_content else None  # a particle is never studied nor known
        self._hovered_at = time.monotonic()
        self._last_shown = (paragraph, spans[index][0], pos)
        detail = self.window.ctx.reader.detail(word)
        known = self.window.ctx.known.is_word_known(word.lemma)
        s0, s1 = sentence_span(paragraph.text, spans[index][0])
        sentence_idx = [i for i, (a, b) in enumerate(spans) if a >= s0 and b <= s1]
        sentence_words = [words[i] for i in sentence_idx]
        highlight = sentence_idx.index(index) if index in sentence_idx else None
        sentence = paragraph.text[s0:s1]
        self._glosses = glosses_of(detail.entries)
        self.card.show_word(
            self._banner(word.lemma) + detail_html.hover_html(detail, known),
            sentence_words,
            highlight,
            self._translation_html(self._translation_text(sentence)),
            FOOTER_HINT,
        )
        boxes = self._place(frame, paragraph, spans[index])
        # With the user's report this tells a wrong lookup from a card that wasn't repainted.
        log.info(
            "hover show: lemma=%s known=%s span=%s cursor=%s window=%s scale=%.3f boxes=%s",
            word.lemma, known, spans[index], pos.toTuple(), frame.rect.getRect(), frame.scale,
            [(b.x0, b.y0, b.x1, b.y1) for b in boxes],
        )

    def _place(self, frame: _Frame, paragraph: Paragraph, span: tuple[int, int]) -> list:
        """Underline the word and put the card by it: it stays there while the mouse is on the word."""
        boxes = paragraph.span_boxes(*span)
        rects = [self._to_global(frame, b) for b in boxes]
        self.highlight.show_rects(rects)
        if rects:
            self.card.show_by(rects)
        else:
            self.card.show_near(QCursor.pos())
        self._placed_on = frame
        return boxes

    @staticmethod
    def _to_global(frame: _Frame, box) -> QRect:
        s = frame.scale
        return QRect(
            frame.rect.x() + round(box.x0 / s), frame.rect.y() + round(box.y0 / s),
            round(box.width / s), round(box.height / s),
        )

    @property
    def showing_word(self) -> bool:
        """A word's card is up, and the mouse hasn't left it."""
        return self._hovered is not None and self.card.isVisible() and not self._hide.isActive()

    def _schedule_hide(self) -> None:
        if self.card.isVisible() and not self._hide.isActive():
            self._hide.start()

    def _hide_card(self) -> None:
        self._hovered = None
        self._placed_on = None
        self.card.hide()
        self.highlight.hide()

    # --- translation & known words ---------------------------------------------------
    def _translation_text(self, sentence: str) -> str:
        """Cached translation, or a status line while one is computed in the background."""
        self.translations.current = sentence
        return self.translations.text(sentence)

    def _on_translated(self, sentence: str, _text: str) -> None:
        self._show_translation(sentence, self.translations.text(sentence))

    def _show_translation(self, sentence: str, text: str) -> None:
        # Only touch the card if it still shows this sentence (the mouse may have moved on).
        if self.translations.current == sentence and self.card.isVisible():
            self.card.set_translation(self._translation_html(text))

    def _translation_html(self, text: str) -> str:
        """The English word the hovered word became, marked when it can be told."""
        if text in NOTES:  # "translating…" is not the translation
            return highlighted_html(text, None, theme.SEAL)
        return highlighted_html(text, find_meaning(text, self._glosses), theme.SEAL)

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
        now = time.monotonic()
        if self._last_study[0] == lemma and now - self._last_study[1] < BOUNCE_SECONDS:
            return  # a key bounce: once is enough
        self._last_study = (lemma, now)
        paragraph, start, _ = last
        s0, s1 = sentence_span(paragraph.text, start)
        sentence = paragraph.text[s0:s1]
        picture = snapshot(self._shown_image) if self._shown_image is not None else None
        self._show_flash(lemma, "added to Study")  # a known word redraws the card while it is added: with this
        redrawn = self._redraws
        try:
            added = self.window.start_studying(lemma, Context(sentence, start - s0, self.translations.translation(sentence), picture))
        except Exception:
            self._flash = ""  # it wasn't added
            raise
        if not added:
            self._show_flash(lemma, "already in Study")
        if not added or self._redraws == redrawn:
            self.refresh_known()

    def _show_flash(self, lemma: str, message: str) -> None:
        self._flash = f'<span style="color:{theme.RUBY};">★ {message}</span>'
        self._flash_lemma = lemma
        self._flash_until = time.monotonic() + FLASH_SECONDS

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
        self._redraws += 1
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
