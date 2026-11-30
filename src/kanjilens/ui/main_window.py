"""Main reader window: screenshot, furigana text, dictionary panel."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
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
from ..config import Region, Settings
from ..known import KnownStore
from ..reader import Reader, SentenceAnalysis
from ..text.chars import is_japanese, kanji_in
from . import detail_html
from .image_canvas import ImageCanvas, crop
from .hover_session import HoverSession
from .known_panel import KnownPanel
from .live_session import LiveSession
from .targets import RegionTarget, WindowTarget
from .window_picker import AREA_CHOICE, WindowPicker
from .region_overlay import RegionOverlay
from .ruby_view import RubyView
from .workers import Background

log = logging.getLogger(__name__)

WATCH_INTERVAL_MS = 1000
HIDE_BEFORE_CAPTURE_MS = 250
DEFAULT_SIZE = (1280, 720)  # wide enough for the whole toolbar
SCREEN_MARGIN = 8
TITLE_BAR_PX = 40  # room for the frame Windows adds around the window
FONT_STEP, FONT_MIN, FONT_MAX = 2, 14, 64


@dataclass
class AppContext:
    reader: Reader
    known: KnownStore
    ocr: ocr.OcrEngine
    settings: Settings


class MainWindow(QMainWindow):
    hotkeyPressed = Signal()  # emitted from the hotkey thread; queued onto the UI thread
    liveHotkeyPressed = Signal()
    hoverHotkeyPressed = Signal()
    knownHotkeyPressed = Signal()
    unknownHotkeyPressed = Signal()
    analysisChanged = Signal()

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self._bg = Background()
        self._analysis: SentenceAnalysis | None = None
        self._overlay: RegionOverlay | None = None
        self._watcher: ScreenshotWatcher | None = None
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
        self.hover.stateChanged.connect(self._on_hover_state)
        self.hoverHotkeyPressed.connect(self.toggle_hover, Qt.ConnectionType.QueuedConnection)
        self.knownHotkeyPressed.connect(self.hover.known_hotkey, Qt.ConnectionType.QueuedConnection)
        self.unknownHotkeyPressed.connect(lambda: self.hover.mark_hovered(False), Qt.ConnectionType.QueuedConnection)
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
        self._action(bar, "A−", lambda: self._font_delta(-FONT_STEP), "Ctrl+-")
        self._action(bar, "A+", lambda: self._font_delta(FONT_STEP), "Ctrl+=")
        bar.addSeparator()
        self.top_action = self._action(bar, "Pin on top", self._set_on_top, checkable=True)

        self.canvas = ImageCanvas()
        self.canvas.regionSelected.connect(self._on_canvas_region)
        self.ruby = RubyView()
        self.ruby.wordActivated.connect(self.show_word)
        self.ruby.wordContextRequested.connect(self.word_menu)
        self.ruby.toggleKnownRequested.connect(self.toggle_known)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(self.ruby)
        self.source = QPlainTextEdit(placeholderText="OCR text appears here — edit it and press Ctrl+Enter to re-read")
        self.source.setMaximumHeight(90)
        QShortcut(QKeySequence("Ctrl+Return"), self.source, activated=lambda: self.analyze(self.source.toPlainText()))

        left = QSplitter(Qt.Orientation.Vertical)
        left.addWidget(self.canvas)
        left.addWidget(scroll)
        left.addWidget(self.source)
        left.setSizes([260, 360, 80])

        self.word_view = QTextBrowser(openExternalLinks=False)
        self.sentence_view = QTextBrowser()
        self.translate_button = QPushButton("Translate sentence (offline)")
        self.translate_button.clicked.connect(self.translate_sentence)
        sentence_tab = QWidget()
        sentence_layout = QVBoxLayout(sentence_tab)
        sentence_layout.setContentsMargins(0, 8, 0, 0)
        sentence_layout.addWidget(self.translate_button)
        sentence_layout.addWidget(self.sentence_view, 1)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.word_view, "Word")
        self.tabs.addTab(sentence_tab, "Sentence")
        self.known_panel = KnownPanel(self.ctx.known)
        self.known_panel.changed.connect(self.known_changed)
        self.tabs.addTab(self.known_panel, "Known words")
        self._update_known_count()
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.open_known)
        legend = QLabel("  ".join(f'<span style="color:{c}">●</span> N{n}' for n, c in sorted(detail_html.theme.JLPT_COLORS.items(), reverse=True)))
        legend.setObjectName("caption")
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 8, 8, 8)
        right_layout.addWidget(self.tabs, 1)
        right_layout.addWidget(legend)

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
        self.ruby.set_font_size(s.font_size)
        for action, value in ((self.ruby_action, s.show_furigana), (self.jlpt_action, s.show_jlpt_colors),
                              (self.watch_action, s.watch_screenshots), (self.fixed_action, s.use_fixed_region),
                              (self.top_action, s.always_on_top)):
            action.blockSignals(True)
            action.setChecked(value)
            action.blockSignals(False)
        self.ruby.set_show_jlpt(s.show_jlpt_colors)
        self.ruby.set_show_ruby(s.show_furigana)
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
        self.hover.start(WindowTarget(info.handle, info.title))
        self.showMinimized()

    def _on_hover_area(self, image, region: Region, target_screen) -> None:
        logical = screen.image_region_to_logical(region, image.width, target_screen.geometry().width())
        self.hover.start(RegionTarget(target_screen.name(), logical))
        self.showMinimized()

    def _on_hover_state(self, active: bool) -> None:
        self.hover_action.setText("Hover ■" if active else "Hover")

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
        self.canvas.set_image(image)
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
        self.canvas.set_image(image)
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
                self.canvas.set_image(img.copy())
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
        self._render_sentence()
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
        self.sentence_view.setHtml(detail_html.sentence_html(self._analysis, details))

    def known_changed(self) -> None:
        """Known words/kanji changed (from any view): refresh the reader AND the hover card."""
        self._reannotate()
        self.hover.refresh_known()
        self._update_known_count()
        self.known_panel.refresh()

    def _update_known_count(self) -> None:
        known = self.ctx.known
        count = len(known.words()) + len(known.kanji())
        self.tabs.setTabText(self.tabs.indexOf(self.known_panel), f"Known words ({count})")

    def _reannotate(self) -> None:
        if self._analysis is not None:
            selected = self.ruby.selected_index()
            self._analysis = self.ctx.reader.analyze(self._analysis.text, self._analysis.translation)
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
        self.word_view.setHtml(detail_html.word_html(detail, known.is_word_known(word.lemma), set(known.kanji())))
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

    def _toggle_kanji(self, kanji: str) -> None:
        if self.ctx.known.is_kanji_known(kanji):
            self.ctx.known.remove_kanji(kanji)
        else:
            self.ctx.known.add_kanji(kanji)
        self.known_changed()

    def word_menu(self, index: int, pos: QPoint) -> None:
        if self._analysis is None:
            return
        word = self._analysis.words[index].word
        if not word.is_content:
            return
        menu = QMenu(self)
        known = self.ctx.known.is_word_known(word.lemma)
        menu.addAction(f"{'Unmark' if known else 'I know'} {word.lemma}  (K)", lambda: self.toggle_known(index))
        for kanji in kanji_in(word.surface):
            label = f"Forget kanji {kanji}" if self.ctx.known.is_kanji_known(kanji) else f"I know kanji {kanji}"
            menu.addAction(label, lambda k=kanji: self._toggle_kanji(k))
        menu.addSeparator()
        menu.addAction("Copy word", lambda: QGuiApplication.clipboard().setText(word.lemma))
        menu.addAction("Copy sentence", lambda: QGuiApplication.clipboard().setText(self._analysis.text))
        menu.exec(pos)

    def translate_sentence(self) -> None:
        if self._analysis is None:
            return
        text = self._analysis.text
        self.translate_button.setEnabled(False)
        self.status("Translating…")
        self._bg.run(lambda: translate.translate(text), self._on_translation, self._on_translate_error)

    def _on_translation(self, result: str) -> None:
        self.translate_button.setEnabled(True)
        if self._analysis is not None:
            self._analysis = SentenceAnalysis(self._analysis.text, self._analysis.words, self._analysis.jlpt_counts, result)
            self._render_sentence()
            self.tabs.setCurrentIndex(1)
        self.status("", 0)

    def _on_translate_error(self, message: str) -> None:
        self.translate_button.setEnabled(True)
        self.status(message)

    # --- view options ------------------------------------------------------
    def open_known(self) -> None:
        self.tabs.setCurrentWidget(self.known_panel)
        self.known_panel.words_tab.entry.setFocus()

    def _toggle_ruby(self, enabled: bool) -> None:
        self.ruby.set_show_ruby(enabled)
        if self.live.overlay is not None:
            self.live.overlay.ruby.set_show_ruby(enabled)
        self.update_settings(show_furigana=enabled)

    def _toggle_jlpt(self, enabled: bool) -> None:
        self.ruby.set_show_jlpt(enabled)
        if self.live.overlay is not None:
            self.live.overlay.ruby.set_show_jlpt(enabled)
        self.update_settings(show_jlpt_colors=enabled)

    def _font_delta(self, delta: int) -> None:
        size = min(FONT_MAX, max(FONT_MIN, self.ctx.settings.font_size + delta))
        self.update_settings(font_size=size)
        self.ruby.set_font_size(size)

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
