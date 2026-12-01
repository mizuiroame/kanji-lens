"""Main reader window: screenshot, furigana text, dictionary panel."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTextBrowser,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import config, ocr, translate
from ..capture import screen
from ..capture.steam import screenshot_dirs
from ..capture.watcher import ScreenshotWatcher
from ..annotate import word_at, word_spans
from ..config import Region, Settings
from ..known import KnownStore
from ..reader import Reader, SentenceAnalysis
from ..study import Context, StudyStore
from ..scene.layout import sentence_span, sentences
from ..text.chars import is_japanese
from . import detail_html, theme, word_menu
from .cat_installer import CatInstaller
from .image_canvas import ImageCanvas, crop
from .hover_session import TRANSLATING, HoverSession
from .known_panel import KnownPanel
from .live_session import LiveSession
from .name_dialog import NameDialog
from .targets import RegionTarget, Target, WindowTarget
from .window_picker import AREA_CHOICE, WindowPicker
from .region_overlay import RegionOverlay
from .ruby_view import RubyView
from .study_panel import StudyPanel
from .text_log import TextLog
from .text_size import DEFAULT_PERCENT, SizeButtons, TitledBlock, WheelZoom, bounded, next_percent, scaled_html
from .workers import Background

log = logging.getLogger(__name__)

WATCH_INTERVAL_MS = 1000
HIDE_BEFORE_CAPTURE_MS = 250
DEFAULT_SIZE = (1280, 900)  # wide enough for the whole toolbar
LEFT_SIZES = [300, 420, 180]  # log or screenshot, reader, source text
SCREEN_MARGIN = 8
MAX_SENTENCES = 20  # translated without being asked
TITLE_BAR_PX = 40  # room for the frame Windows adds around the window
READER_HINT = "Capture the screen or paste Japanese text to start"
GAME_READER_HINT = "The text under the mouse appears here: click a word for its meaning"
LOG_TITLE, PICTURE_TITLE = "Read from the game", "Screenshot"
BLOCKS = ("log", "reader", "source", "word", "sentence", "known", "study", "card")  # keys of Settings.text_percent


@dataclass
class AppContext:
    reader: Reader
    known: KnownStore
    ocr: ocr.OcrEngine
    settings: Settings
    study: StudyStore = field(default_factory=lambda: StudyStore(":memory:"))


class MainWindow(QMainWindow):
    hotkeyPressed = Signal()  # emitted from the hotkey thread; queued onto the UI thread
    liveHotkeyPressed = Signal()
    hoverHotkeyPressed = Signal()
    knownHotkeyPressed = Signal()
    unknownHotkeyPressed = Signal()
    studyHotkeyPressed = Signal()
    analysisChanged = Signal()

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self._bg = Background()
        self._analysis: SentenceAnalysis | None = None
        self._overlay: RegionOverlay | None = None
        self._watcher: ScreenshotWatcher | None = None
        self._html = {"word": "", "sentence": ""}  # as generated, before the text size is applied
        self._ocr_generation = 0
        self._region_callback = None
        self.setWindowTitle("KanjiLens")
        self.resize(*DEFAULT_SIZE)
        self._build_ui()
        self._apply_settings()
        self.hotkeyPressed.connect(self.start_capture, Qt.ConnectionType.QueuedConnection)
        self.live = LiveSession(self)
        self.liveHotkeyPressed.connect(self.live.toggle, Qt.ConnectionType.QueuedConnection)
        self.hover = HoverSession(self)
        self._apply_text_size("card")
        self.hover.card.set_show_ruby(ctx.settings.show_furigana)
        self.hover.card.set_show_jlpt(ctx.settings.show_jlpt_colors)
        self.hover.stateChanged.connect(self._on_hover_state)
        self.hover.textRead.connect(self._on_game_text)
        self.hover.wordShown.connect(self._on_game_word)
        self.hoverHotkeyPressed.connect(self.toggle_hover, Qt.ConnectionType.QueuedConnection)
        self.knownHotkeyPressed.connect(self.hover.known_hotkey, Qt.ConnectionType.QueuedConnection)
        self.unknownHotkeyPressed.connect(lambda: self.hover.mark_hovered(False), Qt.ConnectionType.QueuedConnection)
        self.studyHotkeyPressed.connect(self.hover.study_hovered, Qt.ConnectionType.QueuedConnection)
        self._watch_timer = QTimer(self, interval=WATCH_INTERVAL_MS, timeout=self._poll_screenshots)
        self._set_watching(ctx.settings.watch_screenshots)
        if not ctx.reader.has_dictionary:
            self.status("Dictionary not installed — run `kanjilens setup` for definitions and JLPT levels.")

    def place_on_screen(self) -> None:
        """Centre on the primary screen. Left to the system, with monitors at different
        scales the window could open with its title bar above the screen."""
        area = QGuiApplication.primaryScreen().availableGeometry().adjusted(
            SCREEN_MARGIN, SCREEN_MARGIN + TITLE_BAR_PX, -SCREEN_MARGIN, -SCREEN_MARGIN)
        size = self.size().boundedTo(area.size()).expandedTo(self.minimumSizeHint())
        frame = QRect(QPoint(0, 0), size)
        frame.moveCenter(area.center())
        frame.moveTo(max(frame.x(), area.x()), max(frame.y(), area.y()))
        self.setGeometry(frame)

    @property
    def background(self) -> Background:
        return self._bg

    # --- construction ----------------------------------------------------
    def _build_ui(self) -> None:
        bar = QToolBar("Main", movable=False)
        self.addToolBar(bar)
        self.hover_action = self._action(bar, "Hover", self.toggle_hover, "Ctrl+H",
                                         "Pick the game window, then point at Japanese text for readings, meanings and translation (Ctrl+Alt+H anywhere)")
        bar.widgetForAction(self.hover_action).setObjectName("primary")
        self._action(bar, "Live panel", lambda: self.live.toggle(), "Ctrl+L",
                     "Watch a text box continuously and show it with furigana in a floating panel (Ctrl+Alt+L anywhere)")
        self._action(bar, "Capture", self.start_capture, "Ctrl+Shift+C", "Grab the screen once and select text (hides this window first)")
        self._action(bar, "Open image", self.open_image, "Ctrl+O")
        self._action(bar, "Paste", self.paste, "Ctrl+V", "Paste an image or Japanese text")
        bar.addSeparator()
        self.watch_action = self._action(bar, "Watch screenshots", self._set_watching, checkable=True, tip="Load new Steam screenshots automatically (F12 / Steam+R1 on Deck)")
        self.fixed_action = self._action(bar, "Fixed region", self._set_fixed, checkable=True, tip="Re-use the last box on every new screenshot — ideal for game text boxes")
        bar.addSeparator()
        self.ruby_action = self._action(bar, "Furigana", self._toggle_ruby, "F", checkable=True)
        self.jlpt_action = self._action(bar, "JLPT colors", self._toggle_jlpt, "J", checkable=True)
        bar.addSeparator()
        self.top_action = self._action(bar, "Pin on top", self._set_on_top, checkable=True)

        self.canvas = ImageCanvas()
        self.canvas.regionSelected.connect(self._on_canvas_region)
        self.game_log = TextLog()
        self.game_log.chosen.connect(self._show_game_text)
        self.top = QStackedWidget()  # the screenshot or, in hover mode, what was read from the game
        self.top.addWidget(self.canvas)
        self.top.addWidget(self.game_log)
        self.ruby = RubyView()
        self.ruby.set_placeholder(READER_HINT)
        self.ruby.wordActivated.connect(self.show_word)
        self.ruby.wordContextRequested.connect(self.word_menu)
        self.ruby.toggleKnownRequested.connect(self.toggle_known)
        self.ruby.studyRequested.connect(self.study_word)
        self.reader_scroll = QScrollArea(widgetResizable=True)
        self.reader_scroll.setWidget(self.ruby)
        self.source = QPlainTextEdit(placeholderText="OCR text appears here — edit it and press Ctrl+Enter to re-read")
        QShortcut(QKeySequence("Ctrl+Return"), self.source, activated=lambda: self.analyze(self.source.toPlainText()))

        left = QSplitter(Qt.Orientation.Vertical)
        self.top_block = TitledBlock(PICTURE_TITLE, self.top, self._stepper("log"))
        self.reader_block = TitledBlock("Reader", self.reader_scroll, self._stepper("reader"))
        self.source_block = TitledBlock("Text (editable)", self.source, self._stepper("source"))
        for block in (self.top_block, self.reader_block, self.source_block):
            left.addWidget(block)
        self.top.currentChanged.connect(lambda _: self._update_top_title())
        self._update_top_title()
        left.setSizes(LEFT_SIZES)

        self.word_view = QTextBrowser(openExternalLinks=False)
        self.sentence_view = QTextBrowser()
        self.translate_button = QPushButton("Translate sentence (offline)")
        self.translate_button.clicked.connect(self.translate_sentence)
        self.sentence_tab = QWidget()
        sentence_layout = QVBoxLayout(self.sentence_tab)
        sentence_layout.setContentsMargins(0, 8, 0, 0)
        sentence_layout.addWidget(self.translate_button)
        self.cat_installer = CatInstaller(self._bg, self.ctx.settings.use_gpu)
        self.cat_installer.installed.connect(self._on_translator_installed)
        sentence_layout.addWidget(self.cat_installer)
        sentence_layout.addWidget(self.sentence_view, 1)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.word_view, "Word")
        self.tabs.addTab(self.sentence_tab, "Sentence")
        self.known_panel = KnownPanel(self.ctx.known, self.ctx.reader.level)
        self.known_panel.changed.connect(self.known_changed)
        self.tabs.addTab(self.known_panel, "Known words")
        self._update_known_count()
        s = self.ctx.settings
        self.study_panel = StudyPanel(self.ctx.study, self.ctx.known, self.ctx.reader, s.study_include_known, s.study_new_per_day)
        self.study_panel.changed.connect(self._update_study_count)
        self.study_panel.optionsChanged.connect(lambda known, new: self.update_settings(study_include_known=known, study_new_per_day=new))
        self.study_panel.knowRequested.connect(self._know_word)
        self.study_panel.removeRequested.connect(self.stop_studying)
        self.tabs.addTab(self.study_panel, "Study")
        self.tabs.currentChanged.connect(self._on_tab)
        self._update_study_count()
        self._tab_blocks = ("word", "sentence", "known", "study")
        self.tabs.setCornerWidget(SizeButtons("this tab", lambda d: self._step_text(self._tab_blocks[self.tabs.currentIndex()], d)))
        self._watch_wheel()
        for keys, direction in (("Ctrl+-", -1), ("Ctrl+=", +1), ("Ctrl++", +1)):
            QShortcut(QKeySequence(keys), self, activated=lambda d=direction: self._step_text(self._current_block(), d))
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.open_known)
        legend = QLabel("  ".join(f'<span style="color:{c}">●</span> N{n}' for n, c in sorted(detail_html.theme.JLPT_COLORS.items(), reverse=True))
                        + f'  <span style="color:{detail_html.theme.UNLEVELED}">●</span> not in the JLPT lists')
        legend.setObjectName("caption")
        legend.setWordWrap(True)  # its full length must not set the width of the window
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.addWidget(self.tabs, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(legend, 1)
        self.card_buttons = SizeButtons("the card over the game", self._stepper("card"), title="Hover card")
        bottom.addWidget(self.card_buttons)
        right_layout.addLayout(bottom)

        main = QSplitter(Qt.Orientation.Horizontal)
        main.addWidget(left)
        main.addWidget(right)
        main.setSizes([760, 420])
        self.setCentralWidget(main)

    def _action(self, bar: QToolBar, text: str, slot, shortcut: str | None = None, tip: str | None = None, checkable: bool = False) -> QAction:
        action = QAction(text, self, checkable=checkable)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        action.setToolTip(f"{tip or text}" + (f"  ({shortcut})" if shortcut else ""))
        (action.toggled if checkable else action.triggered).connect(slot)
        bar.addAction(action)
        button = bar.widgetForAction(action)
        if isinstance(button, QToolButton):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        return action

    def _apply_settings(self) -> None:
        s = self.ctx.settings
        for block in BLOCKS[:-1]:  # the card is created with hover mode
            self._apply_text_size(block)
        for action, value in ((self.ruby_action, s.show_furigana), (self.jlpt_action, s.show_jlpt_colors),
                              (self.watch_action, s.watch_screenshots), (self.fixed_action, s.use_fixed_region),
                              (self.top_action, s.always_on_top)):
            action.blockSignals(True)
            action.setChecked(value)
            action.blockSignals(False)
        self.ruby.set_show_jlpt(s.show_jlpt_colors)
        self.ruby.set_show_ruby(s.show_furigana)
        self.study_panel.set_show_ruby(s.show_furigana)
        self.known_panel.set_show_levels(s.show_jlpt_colors)
        self.canvas.show_region(s.fixed_region if s.use_fixed_region else None)
        if s.always_on_top:
            self._set_on_top(True)

    def update_settings(self, **changes) -> None:
        self.ctx.settings = self.ctx.settings.with_changes(**changes)
        try:
            config.save(self.ctx.settings)
        except OSError as exc:
            self.status(f"Could not save settings: {exc}")

    def status(self, message: str, timeout_ms: int = 0) -> None:
        self.statusBar().showMessage(message, timeout_ms)

    # --- getting text in -------------------------------------------------
    def start_capture(self) -> None:
        self.select_screen_region(None)

    # --- hover mode --------------------------------------------------------------
    def toggle_hover(self) -> None:
        if self.hover.active:
            self.hover.stop()
            return
        picker = WindowPicker(self.ctx.settings.hover_window_title, self)
        if picker.exec() != WindowPicker.DialogCode.Accepted or picker.choice is None:
            return
        if picker.choice == AREA_CHOICE:
            self.select_screen_region(self._on_hover_area)
            return
        info = picker.choice
        self.update_settings(hover_window_title=info.title)
        self._start_hover(WindowTarget(info.handle, info.title))

    def _on_hover_area(self, image, region: Region, target_screen) -> None:
        logical = screen.image_region_to_logical(region, image.width, target_screen.geometry().width())
        self._start_hover(RegionTarget(target_screen.name(), logical))

    def _start_hover(self, target: Target) -> None:
        self.hover.start(target)
        rect = target.rect()
        if rect is None or rect.intersects(self.frameGeometry()):
            self.showMinimized()  # in the way; on another monitor it stays, as a companion

    def _on_hover_state(self, active: bool) -> None:
        self.hover_action.setText("Hover ■" if active else "Hover")
        self.ruby.set_placeholder(GAME_READER_HINT if active else READER_HINT)
        if active:
            self.game_log.new_session()
            self.top.setCurrentWidget(self.game_log)
        elif not self.game_log.count():
            self.top.setCurrentWidget(self.canvas)

    def _on_game_text(self, texts: tuple[str, ...]) -> None:
        newest = self.game_log.add_scene(texts)
        if newest is not None and not self.hover.card.isVisible():  # else the reader is on the word under the mouse
            self._show_game_text(newest)

    def _show_game_text(self, text: str) -> None:
        if not self.live.active and not self.source.hasFocus():  # the live panel shows its own; don't undo an edit
            self.show_text(text)

    def _on_game_word(self, text: str, index: int) -> None:
        """The reader and the Word tab follow the mouse over the game."""
        if self._analysis is None or self._analysis.text != text:
            self._show_game_text(text)
            self.game_log.show_current(text)
        if self._analysis is None or self._analysis.text != text:
            return
        self.ruby.select(index)
        self._render_word(index)
        rect = self.ruby.word_rect(index)
        if rect is not None:
            center = rect.center().toPoint()
            self.reader_scroll.ensureVisible(center.x(), center.y(), 0, round(rect.height()))

    def show_picture(self, image: Image.Image) -> None:
        self.canvas.set_image(image)
        self.top.setCurrentWidget(self.canvas)

    def select_screen_region(self, callback) -> None:
        """Freeze the screen and let the user drag a box.

        ``callback(image, region, screen)`` receives it; None means "OCR it once".
        """
        self._region_callback = callback
        self.hide()
        QTimer.singleShot(HIDE_BEFORE_CAPTURE_MS, self._grab_and_select)

    def _grab_and_select(self) -> None:
        target = self.screen() or QGuiApplication.primaryScreen()
        if screen.is_wayland():
            # External tools can take seconds (or hang); keep the UI responsive.
            self._bg.run(screen.grab_with_tool, lambda image: self._show_overlay(image, target), self._capture_failed)
            return
        try:
            image = screen.grab_with_qt(target)
        except screen.CaptureError as exc:
            self._capture_failed(str(exc))
            return
        self._show_overlay(image, target)

    def _capture_failed(self, message: str) -> None:
        self._restore_after_capture()
        self.status(message)

    def _show_overlay(self, image: Image.Image, target) -> None:
        self._overlay = RegionOverlay(image, target)
        callback = self._region_callback
        if callback is None:
            self._overlay.regionSelected.connect(self._on_overlay_region)
        else:
            self._overlay.regionSelected.connect(lambda img, region: callback(img, region, target))
        self._overlay.destroyed.connect(self._restore_after_capture)
        self._overlay.show_and_focus()

    def _restore_after_capture(self) -> None:
        self._overlay = None
        self.show()
        self.raise_()
        self.activateWindow()

    def _on_overlay_region(self, image: Image.Image, region: Region) -> None:
        self.show_picture(image)
        self._on_canvas_region(region)

    def open_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open screenshot", str(Path.home()), "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            self.load_image(Path(path))

    def load_image(self, path: Path) -> bool:
        try:
            with Image.open(path) as img:
                image = img.copy()
        except OSError as exc:
            self.status(f"Could not open {path.name}: {exc}")
            return False
        self.show_picture(image)
        s = self.ctx.settings
        if s.use_fixed_region and s.fixed_region:
            self.canvas.show_region(s.fixed_region)
            self.run_ocr(crop(image, s.fixed_region))
        else:
            self.status(f"Loaded {path.name} — drag a box around the text")
        return True

    def paste(self) -> None:
        clip = QGuiApplication.clipboard()
        qimage = clip.image()
        if not qimage.isNull():
            from PySide6.QtCore import QBuffer, QIODevice
            from io import BytesIO

            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            qimage.save(buffer, "PNG")
            with Image.open(BytesIO(bytes(buffer.data()))) as img:
                self.show_picture(img.copy())
            self.status("Image pasted — drag a box around the text")
            return
        text = clip.text().strip()
        if text:
            self.source.setPlainText(text)
            self.analyze(text)

    def _on_canvas_region(self, region: Region) -> None:
        image = self.canvas.image()
        if image is None:
            return
        self.update_settings(fixed_region=region)  # remembered for 'Fixed region' mode
        self.run_ocr(crop(image, region))

    def run_ocr(self, image: Image.Image, on_text=None, on_error=None) -> None:
        """OCR in the background. Default handlers show the text in this window."""
        self._ocr_generation += 1
        generation = self._ocr_generation

        def done(text: str) -> None:
            if generation != self._ocr_generation:
                # Superseded by a newer capture: drop the stale text, but still
                # tell a custom caller the job is over (live mode waits on it).
                if on_text is not None:
                    on_text("")
                return
            (on_text or self._on_ocr_text)(text)

        def failed(message: str) -> None:
            self.status(f"OCR failed: {message}")
            if on_error is not None:
                on_error(message)

        self.status("Reading text… (the first OCR loads the model, ~10 s)")
        self._bg.run(lambda: self.ctx.ocr.read(image), done, failed)

    def show_text(self, text: str) -> None:
        self.source.setPlainText(text)
        self.analyze(text, focus=False)

    def _on_ocr_text(self, text: str) -> None:
        if not text:
            self.status("No text found in that box — try a tighter selection")
            return
        self.source.setPlainText(text)
        self.analyze(text)

    # --- screenshot watching ----------------------------------------------
    def _set_watching(self, enabled: bool) -> None:
        if enabled:
            folders = [Path(d) for d in self.ctx.settings.screenshot_dirs] or screenshot_dirs()
            if not folders:
                self.status("No Steam screenshot folder found — set one in settings.json (screenshot_dirs)")
            self._watcher = ScreenshotWatcher(folders)
            self._watch_timer.start()
        else:
            self._watch_timer.stop()
            self._watcher = None
        if enabled != self.ctx.settings.watch_screenshots:
            self.update_settings(watch_screenshots=enabled)

    def _poll_screenshots(self) -> None:
        if self._watcher is None:
            return
        fresh = self._watcher.poll()
        if fresh and self.load_image(fresh[-1]):
            self.raise_()

    def _set_fixed(self, enabled: bool) -> None:
        self.update_settings(use_fixed_region=enabled)
        self.canvas.show_region(self.ctx.settings.fixed_region if enabled else None)
        if enabled and self.ctx.settings.fixed_region is None:
            self.status("Drag a box once; it will be reused for every new screenshot")

    # --- reading -----------------------------------------------------------
    def current_analysis(self) -> SentenceAnalysis | None:
        return self._analysis

    def word_detail(self, index: int):
        if self._analysis is None or not 0 <= index < len(self._analysis.words):
            return None
        word = self._analysis.words[index].word
        return self.ctx.reader.detail(word) if word.is_content else None

    def analyze(self, text: str, focus: bool = True) -> None:
        text = text.strip()
        if not text:
            return
        if not is_japanese(text):
            self.status("That text doesn't look like Japanese")
        self._analysis = self.ctx.reader.analyze(text)
        self.ruby.set_words(list(self._analysis.words))
        self._update_translation()
        self._auto_translate()
        selected = self.ruby.selected_index()
        if selected is not None:
            (self.show_word if focus else self._render_word)(selected)  # the live panel never switches tabs
        if focus:
            self.ruby.setFocus()
        self.analysisChanged.emit()
        self.status(f"{len(self._analysis.content_words)} words", 4000)

    def _render_sentence(self) -> None:
        if self._analysis is None:
            return
        details = [self.ctx.reader.detail(aw.word) for aw in self._analysis.content_words]
        note = "" if self._analysis.translation is not None else self._translation_note()
        self._set_html("sentence", detail_html.sentence_html(self._analysis, details, note))
        # Only for what doesn't come on its own: the live panel, a long text, or a failure.
        self.translate_button.setVisible(self._analysis.translation is None and note != TRANSLATING)

    def known_changed(self) -> None:
        """Known words/kanji changed (from any view): refresh the reader AND the hover card."""
        self._reannotate()
        self.hover.refresh_known()
        self._update_known_count()
        self.known_panel.refresh()
        self._refresh_study()

    def _update_known_count(self) -> None:
        known = self.ctx.known
        count = len(known.words()) + len(known.kanji())
        self.tabs.setTabText(self.tabs.indexOf(self.known_panel), f"Known words ({count})")

    # --- study -----------------------------------------------------------------
    def start_studying(self, lemma: str, context: Context) -> bool:
        """Add a word to Study (False if it already was). A word to learn is not a known word."""
        known = self.ctx.known.is_word_known(lemma)
        added = self.ctx.study.add(lemma, context, was_known=known)
        if context.translation:
            self.ctx.study.fill_translation(context.sentence, context.translation)
        elif context.sentence:
            self.hover.request_translation(context.sentence)  # it is added when it comes
        self.status(f"{lemma}: {'added to Study' if added else 'already in Study'}", 3000)
        if known:
            self.ctx.known.remove_word(lemma)
            self.known_changed()
        else:
            self._refresh_study()
        return added

    def on_translated(self, sentence: str, translation: str) -> None:
        if self.ctx.study.fill_translation(sentence, translation):
            self.study_panel.refresh()
        self._update_translation(sentence)

    def on_translation_failed(self, sentence: str, message: str) -> None:
        if self._analysis is not None and sentence in self._analysis.text:
            self.status(message)
            self._render_sentence()

    def study_word(self, index: int) -> None:
        if self._analysis is None or not 0 <= index < len(self._analysis.words):
            return
        word = self._analysis.words[index].word
        if not word.is_content:
            return
        text = self._analysis.text
        start = word_spans(text, list(self._analysis.words))[index][0]
        s0, s1 = sentence_span(text, start)
        sentence = text[s0:s1]
        context = Context(sentence, start - s0, self.hover.translation(sentence), self.hover.picture(text))
        self.start_studying(word.lemma, context)

    def stop_studying(self, lemma: str) -> None:
        if self.ctx.study.remove(lemma):
            self._know_word(lemma)  # as it was before it was marked
        else:
            self._refresh_study()

    def _know_word(self, lemma: str) -> None:
        self.ctx.known.add_word(lemma)
        self.known_changed()

    def _refresh_study(self) -> None:
        self.study_panel.refresh()
        self._update_study_count()

    def _update_study_count(self) -> None:
        total = self.study_panel.total()
        self.tabs.setTabText(self.tabs.indexOf(self.study_panel), f"Study ({total})" if total else "Study")

    def _on_tab(self, index: int) -> None:
        if self.tabs.widget(index) is self.study_panel:
            self.study_panel.refresh()
            self.study_panel.setFocus()  # the answer keys
        self._auto_translate()

    def _reannotate(self) -> None:
        if self._analysis is not None:
            text, selected = self._analysis.text, self.ruby.selected_index()
            start = word_spans(text, list(self._analysis.words))[selected][0] if selected is not None else None
            self._analysis = self.ctx.reader.analyze(text, self._analysis.translation)
            if start is not None:  # a name may have joined some words
                selected = word_at(word_spans(text, list(self._analysis.words)), start)
            self.ruby.set_words(list(self._analysis.words))
            self.ruby.select(selected)
            self._render_sentence()
            self.analysisChanged.emit()
            if selected is not None:
                self._render_word(selected)

    def show_word(self, index: int) -> None:
        if self._render_word(index):
            self.tabs.setCurrentWidget(self.word_view)

    def _render_word(self, index: int) -> bool:
        """Fill the Word tab without bringing it to the front."""
        if self._analysis is None or not 0 <= index < len(self._analysis.words):
            return False
        word = self._analysis.words[index].word
        if not word.is_content:
            return False
        detail = self.ctx.reader.detail(word)
        known = self.ctx.known
        self._set_html("word", detail_html.word_html(detail, known.is_word_known(word.lemma), set(known.kanji())))
        return True

    def toggle_known(self, index: int) -> None:
        if self._analysis is None:
            return
        word = self._analysis.words[index].word
        if not word.is_content:
            return
        if self.ctx.known.is_word_known(word.lemma):
            self.ctx.known.remove_word(word.lemma)
            self.status(f"{word.lemma}: furigana on", 3000)
        else:
            self.ctx.known.add_word(word.lemma)
            self.status(f"{word.lemma}: marked known", 3000)
        self.known_changed()

    def toggle_kanji(self, kanji: str) -> None:
        if self.ctx.known.is_kanji_known(kanji):
            self.ctx.known.remove_kanji(kanji)
        else:
            self.ctx.known.add_kanji(kanji)
        self.known_changed()

    def word_menu(self, index: int, pos: QPoint) -> None:
        menu = word_menu.build(self, index)
        if menu is not None:
            menu.exec(pos)

    # --- names -------------------------------------------------------------
    def ask_name(self, text: str, start: int) -> None:
        """The user says that the word there is a name, and how it is read."""
        names = self.ctx.reader.names
        dialog = NameDialog(text, self.ctx.reader.name_candidates(text, start), self)
        if dialog.exec() == NameDialog.DialogCode.Accepted:
            self._change_names(lambda: names.add(dialog.name, dialog.reading), f"{dialog.name}: a name, read {dialog.reading}")

    def forget_name(self, name: str) -> None:
        self._change_names(lambda: self.ctx.reader.names.remove(name), f"{name}: not marked as a name")

    def _change_names(self, change: Callable[[], None], message: str) -> None:
        try:
            change()
        except (sqlite3.Error, ValueError) as exc:
            log.warning("names not changed: %s", exc)
            self.status(f"Could not save the name: {exc}")
            return
        self._reannotate()
        self._translate_again()
        self.hover.refresh_known()
        self._refresh_study()
        self.status(message, 4000)

    # --- translation of the reader's text ----------------------------------
    def translate_sentence(self) -> None:
        """Translate the text of the reader, one sentence at a time as the hover card does."""
        if self._analysis is None or self._analysis.translation is not None:
            return
        for sentence in sentences(self._analysis.text):
            self.hover.request_translation(sentence)
        self._update_translation()

    def _auto_translate(self) -> None:
        """Without being asked while the Sentence tab is in view; the live panel's text is still being written."""
        if self._analysis is None or self.tabs.currentWidget() is not self.sentence_tab or self.live.active:
            return
        if len(sentences(self._analysis.text)) <= MAX_SENTENCES:
            self.translate_sentence()

    def _update_translation(self, sentence: str | None = None) -> None:
        """Show the translation once all its sentences have theirs; ``sentence`` is the one that has just come."""
        analysis = self._analysis
        if analysis is None or (sentence is not None and sentence not in analysis.text):
            return
        parts = [self.hover.translation_state(s)[0] for s in sentences(analysis.text)]
        if parts and all(part is not None for part in parts):
            self._analysis = replace(analysis, translation=" ".join(parts))
        self._render_sentence()

    def _translation_note(self) -> str:
        notes = [self.hover.translation_state(s)[1] for s in sentences(self._analysis.text)]
        return TRANSLATING if TRANSLATING in notes else next((n for n in notes if n), "")

    def _on_translator_installed(self) -> None:
        self._bg.run(translate.reset, lambda _: self._translate_again(), self.status)  # it may wait for a translation

    def _translate_again(self) -> None:
        self.hover.forget_translations()
        if self._analysis is not None:
            self._analysis = replace(self._analysis, translation=None)
            self._render_sentence()
            self._auto_translate()

    # --- view options ------------------------------------------------------
    def open_known(self) -> None:
        self.tabs.setCurrentWidget(self.known_panel)
        self.known_panel.words_tab.entry.setFocus()

    def _toggle_ruby(self, enabled: bool) -> None:
        self.ruby.set_show_ruby(enabled)
        self.hover.card.set_show_ruby(enabled)
        self.study_panel.set_show_ruby(enabled)
        if self.live.overlay is not None:
            self.live.overlay.ruby.set_show_ruby(enabled)
        self.update_settings(show_furigana=enabled)

    def _toggle_jlpt(self, enabled: bool) -> None:
        self.ruby.set_show_jlpt(enabled)
        self.hover.card.set_show_jlpt(enabled)
        self.known_panel.set_show_levels(enabled)
        if self.live.overlay is not None:
            self.live.overlay.ruby.set_show_jlpt(enabled)
        self.update_settings(show_jlpt_colors=enabled)

    def _percent(self, block: str) -> int:
        return bounded(self.ctx.settings.text_percent.get(block, DEFAULT_PERCENT))

    def _stepper(self, block: str):
        return lambda direction: self._step_text(block, direction)

    def _step_text(self, block: str, direction: int) -> None:
        percent = next_percent(self._percent(block), direction)
        self.update_settings(text_percent={**self.ctx.settings.text_percent, block: percent})
        self._apply_text_size(block)
        self.status(f"Text size: {percent}%", 2000)

    def _apply_text_size(self, block: str) -> None:
        percent, base = self._percent(block), self.ctx.settings.font_size
        if block == "reader":
            self.ruby.set_font_size(max(8, round(base * percent / 100)))
        elif block == "log":
            self.game_log.setStyleSheet(theme.japanese_css(base, percent))
        elif block == "source":
            self.source.setStyleSheet(theme.japanese_css(base, percent))
        elif block == "known":
            self.known_panel.set_text_style(theme.japanese_css(base, percent))
        elif block == "study":
            self.study_panel.set_text_percent(percent)
        elif block == "card":
            self.hover.card.set_text_percent(percent)
        else:
            view = self._html_view(block)
            view.setStyleSheet(f"font-size: {theme.BASE_PT * percent / 100:.1f}pt;")
            self._set_html(block, self._html[block])

    def _html_view(self, block: str) -> QTextBrowser:
        return self.word_view if block == "word" else self.sentence_view

    def _set_html(self, block: str, html: str) -> None:
        self._html[block] = html
        self._html_view(block).setHtml(scaled_html(html, self._percent(block)))

    def _block_widgets(self) -> dict[str, tuple[QWidget, ...]]:
        known = [w for tab in (self.known_panel.words_tab, self.known_panel.kanji_tab)
                 for w in (tab.list.viewport(), tab.entry, tab.filter)]
        return {
            "log": (self.game_log.viewport(),),
            "reader": (self.ruby, self.reader_scroll.viewport()),
            "source": (self.source.viewport(),),
            "word": (self.word_view.viewport(),),
            "sentence": (self.sentence_view.viewport(),),
            "known": tuple(known),
            "study": (self.study_panel, self.study_panel.scroll.viewport(), self.study_panel.view.viewport()),
        }

    def _watch_wheel(self) -> None:
        for block, widgets in self._block_widgets().items():
            WheelZoom(self._stepper(block), *widgets)

    def _current_block(self) -> str:
        """For the keyboard: the block under the mouse, or else the one being typed in."""
        blocks = self._block_widgets().items()
        return (next((b for b, widgets in blocks if any(w.underMouse() for w in widgets)), None)
                or next((b for b, widgets in blocks if any(w.hasFocus() or w.parent() is self.focusWidget() for w in widgets)), None)
                or "reader")

    def _update_top_title(self) -> None:
        showing_log = self.top.currentWidget() is self.game_log
        self.top_block.title.setText(LOG_TITLE if showing_log else PICTURE_TITLE)
        self.top_block.buttons.setVisible(showing_log)

    def _set_on_top(self, enabled: bool) -> None:
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        self.show()
        if enabled != self.ctx.settings.always_on_top:
            self.update_settings(always_on_top=enabled)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._watch_timer.stop()
        self.live.stop()
        self.hover.stop()
        super().closeEvent(event)
