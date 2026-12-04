"""Main reader window: screenshot, furigana text, dictionary panel."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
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
from ..annotate import word_at, word_spans
from ..capture import screen
from ..card_store import CardStore
from ..config import Region, Settings
from ..game_cards import word_context
from ..known import KnownStore
from ..progress import ProgressStore
from ..reader import Reader, SentenceAnalysis
from ..report import Report
from ..scene.layout import sentence_span, sentences
from ..study import Context, StudyStore
from ..text.chars import is_japanese
from ..translation_store import TranslationStore
from . import detail_html, report_flow, theme, word_menu
from .anki_export import AnkiExport
from .capture_flow import CaptureFlow
from .cat_installer import CatInstaller
from .device_status import DeviceLabel
from .game_panel import hotkey_text
from .game_voice import GameVoice
from .hover_session import HoverSession
from .image_canvas import ImageCanvas
from .known_panel import KnownPanel
from .learning import LearningActions
from .live_session import LiveSession
from .panel_session import PanelSession
from .preferences import Preferences
from .progress_panel import ProgressPanel
from .progress_recorder import ProgressRecorder
from .report_dialog import ReportDialog
from .ruby_view import RubyView
from .speaker import Speaker
from .study_panel import StudyPanel
from .targets import RegionTarget, Target, WindowTarget
from .text_blocks import TextBlocks
from .text_log import TextLog
from .text_server import TextServer
from .text_size import SizeButtons, TitledBlock, scaled_html
from .translations import TRANSLATING, TranslationService, text_translation
from .window_picker import AREA_CHOICE, WindowPicker
from .workers import Background

log = logging.getLogger(__name__)

DEFAULT_SIZE = (1280, 900)  # widened to the toolbar when the screen has room
TOOLBAR_SLACK_PX = 24  # the window's frame and the bars' handles
LEFT_SIZES = [300, 420, 180]  # log or screenshot, reader, source text
SCREEN_MARGIN = 8
MAX_SENTENCES = 20  # translated without being asked
TITLE_BAR_PX = 40  # room for the frame Windows adds around the window
READER_HINT = "Capture the screen or paste Japanese text to start"
GAME_READER_HINT = "The text under the mouse appears here: click a word for its meaning"
LOG_TITLE, PICTURE_TITLE = "Read from the game", "Screenshot"
BLOCKS = ("log", "reader", "source", "word", "sentence", "known", "study", "card")  # keys of Settings.text_percent
MIN_READER_PT = 8
PROGRESS_REFRESH_MS = 500  # the Progress tab redrawn at most this often while the game is read
MAX_GRAMMAR_NOTES = 12  # the most useful of a long pasted text


@dataclass
class AppContext:
    reader: Reader
    known: KnownStore
    ocr: ocr.OcrEngine
    settings: Settings
    study: StudyStore = field(default_factory=lambda: StudyStore(":memory:"))
    cards: CardStore = field(default_factory=lambda: CardStore(":memory:"))  # the game panel's, kept
    progress: ProgressStore = field(default_factory=lambda: ProgressStore(":memory:"))  # what was read, looked up
    translations: TranslationStore = field(default_factory=lambda: TranslationStore(":memory:"))  # kept between sessions


class MainWindow(QMainWindow):
    hotkeyPressed = Signal()  # emitted from the hotkey thread; queued onto the UI thread
    liveHotkeyPressed = Signal()
    hoverHotkeyPressed = Signal()
    knownHotkeyPressed = Signal()
    unknownHotkeyPressed = Signal()
    studyHotkeyPressed = Signal()
    translateHotkeyPressed = Signal()
    reportHotkeyPressed = Signal()
    analysisChanged = Signal()
    hotkeysChanged = Signal()  # in the settings window; the app binds them again

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self._bg = Background()
        self.translations = TranslationService(lambda: self._bg, ctx.reader.names_spelled_out, self, ctx.translations)
        self.translations.translated.connect(self.on_translated)
        self.translations.failed.connect(self.on_translation_failed)
        self.learning = LearningActions(ctx.known, ctx.study, ctx.reader.names, self.translations, self.status, self)
        self.translations.translated.connect(self.learning.on_translated)
        self.learning.knownChanged.connect(self.known_changed)
        self.learning.studyChanged.connect(self._refresh_study)
        self.learning.namesChanged.connect(self._on_names_changed)
        self._analysis: SentenceAnalysis | None = None
        self._html = {"word": "", "sentence": ""}  # as generated, before the text size is applied
        self.setWindowTitle("KanjiLens")
        self.resize(*DEFAULT_SIZE)
        self.text_blocks = TextBlocks(lambda: self.ctx.settings, lambda percents: self.update_settings(text_percent=percents),
                                      self.status)
        self.capture = CaptureFlow(self)
        self._build_ui()
        self._apply_settings()
        self.hotkeyPressed.connect(self.start_capture, Qt.ConnectionType.QueuedConnection)
        self.hotkeysChanged.connect(self._update_hotkey_tips)
        self.live = LiveSession(self)
        self.liveHotkeyPressed.connect(self.live.toggle, Qt.ConnectionType.QueuedConnection)
        self.hover = HoverSession(self)
        self.text_blocks.register("card", lambda p, base: self.hover.card.set_text_percent(p))
        self.text_blocks.apply("card")
        self.panel = PanelSession(self)
        self.voice = GameVoice(self)
        self.learning.voice_for = self.voice.clip
        self.progress = ProgressRecorder(self)
        self._progress_refresh = QTimer(self, singleShot=True, interval=PROGRESS_REFRESH_MS,
                                        timeout=self._refresh_progress)
        self.progress.changed.connect(self._progress_refresh.start)
        self.speaker = Speaker(self)
        self.text_server = TextServer(self)
        self.progress.lineRead.connect(self.text_server.send)
        for study_panel in (self.study_panel, self.panel.study_panel):
            study_panel.sayRequested.connect(self.speaker.say)
        self.anki = AnkiExport(self)
        self.anki.attach(self.study_panel)
        self.anki.attach(self.panel.study_panel)
        self.text_blocks.register("panel", self.panel.set_text_percent, self.panel.panel.scroll.viewport())
        self.text_blocks.apply("panel")
        self.translateHotkeyPressed.connect(self.panel.translate, Qt.ConnectionType.QueuedConnection)
        self._reporting = False  # the report window is open
        self.reportHotkeyPressed.connect(lambda: self.report_problem(report_flow.from_hover(self)),
                                         Qt.ConnectionType.QueuedConnection)
        self.hover.card.set_show_ruby(ctx.settings.show_furigana)
        self.hover.card.set_show_jlpt(ctx.settings.show_jlpt_colors)
        self.hover.stateChanged.connect(self._on_hover_state)
        self.hover.textRead.connect(self._on_game_text)
        self.hover.wordShown.connect(self._on_game_word)
        self.hoverHotkeyPressed.connect(self.toggle_hover, Qt.ConnectionType.QueuedConnection)
        self.knownHotkeyPressed.connect(self.hover.known_hotkey, Qt.ConnectionType.QueuedConnection)
        self.unknownHotkeyPressed.connect(lambda: self.hover.mark_hovered(False), Qt.ConnectionType.QueuedConnection)
        self.studyHotkeyPressed.connect(self.hover.study_hovered, Qt.ConnectionType.QueuedConnection)
        self.capture.set_watching(ctx.settings.watch_screenshots)
        if not ctx.reader.has_dictionary:
            self.status("Dictionary not installed — run `kanjilens setup` for definitions and JLPT levels.")

    def report_problem(self, found: tuple[Report, Image.Image | None] | None) -> None:
        """The report window for a wrong reading or translation; ``found``: report_flow's, None if nothing."""
        if self._reporting:  # the hotkey again while the window is open
            return
        if found is None:
            self.status("Nothing to report yet: turn Hover on and point at the word or line that is wrong", 8000)
            return
        self._reporting = True
        try:
            dialog = ReportDialog(*found, self)
            if dialog.exec() != ReportDialog.DialogCode.Accepted:
                return
            if dialog.opened:
                self.status("The issue is open in your browser: press Ctrl+V in it to attach the picture, "
                            "then send it", 15000)
            else:
                self.status(f"The browser didn't open. The report is kept in {dialog.saved or 'nowhere'}", 15000)
        finally:
            self._reporting = False

    def devices(self) -> tuple[str | None, str | None, str | None]:
        """(reading, finding text, translating): what each runs on, None while not loaded."""
        ocr, detector = self.ctx.ocr, self.hover.detector
        reading = ocr.device if getattr(ocr, "loaded", False) else None  # a stand-in reader says nothing
        finding = detector.device if getattr(detector, "loaded", False) else None
        return reading, finding, translate.device()

    def place_on_screen(self) -> None:
        """Centre on the primary screen, wide enough for the whole toolbar if it has room. Left to the system,
        with monitors at different scales the window could open with its title bar above the screen."""
        area = QGuiApplication.primaryScreen().availableGeometry().adjusted(
            SCREEN_MARGIN, SCREEN_MARGIN + TITLE_BAR_PX, -SCREEN_MARGIN, -SCREEN_MARGIN)
        first_row = self.main_bar.sizeHint().width() + TOOLBAR_SLACK_PX  # Settings and Help in sight
        self.setMinimumWidth(min(first_row, area.width()))
        wanted = self.size().expandedTo(QSize(self.toolbar_width(), 0))
        size = wanted.boundedTo(area.size()).expandedTo(self.minimumSizeHint())
        frame = QRect(QPoint(0, 0), size)
        frame.moveCenter(area.center())
        frame.moveTo(max(frame.x(), area.x()), max(frame.y(), area.y()))
        self.setGeometry(frame)

    def toolbar_width(self) -> int:
        """What both bars take side by side."""
        return self.main_bar.sizeHint().width() + self.options_bar.sizeHint().width() + TOOLBAR_SLACK_PX

    def _wrap_toolbar(self) -> None:
        two_rows = self.width() < self.toolbar_width()
        if two_rows != self.toolBarBreak(self.options_bar):
            if two_rows:
                self.insertToolBarBreak(self.options_bar)
            else:
                self.removeToolBarBreak(self.options_bar)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._wrap_toolbar()

    @property
    def background(self) -> Background:
        return self._bg

    # --- construction ----------------------------------------------------
    def _build_ui(self) -> None:
        # Two bars: Settings and Help on the first, never narrower than the window; on a narrow window the
        # options go to a second row instead of hiding behind ».
        bar = self.main_bar = QToolBar("Main", movable=False)
        self.addToolBar(bar)
        self.hover_action = self._action(bar, "Hover", self.toggle_hover, "Ctrl+H")
        bar.widgetForAction(self.hover_action).setObjectName("primary")
        self.panel_action = self._action(bar, "Game panel", lambda: self.panel.open(), "Ctrl+G")
        self.live_action = self._action(bar, "Live panel", lambda: self.live.toggle(), "Ctrl+L")
        self._update_hotkey_tips()
        self._action(bar, "Capture", self.start_capture, "Ctrl+Shift+C", "Grab the screen once and select text (hides this window first)")
        self._action(bar, "Open image", self.open_image, "Ctrl+O")
        self._action(bar, "Paste", self.paste, "Ctrl+V", "Paste an image or Japanese text")
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(spacer)
        self.update_action = self._action(bar, "New", lambda: None)
        bar.widgetForAction(self.update_action).setObjectName("primary")
        self._action(bar, "Settings", lambda: self.preferences.open_settings(), "Ctrl+,",
                     "Hotkeys, the game panel, Study, the graphics card and screenshot folders")
        self._action(bar, "Help", lambda: self.preferences.show_welcome(), "F1", "The tour of KanjiLens")
        bar = self.options_bar = QToolBar("Options", movable=False)
        self.addToolBar(bar)
        self.watch_action = self._action(bar, "Watch screenshots", self.capture.set_watching, checkable=True, tip="Load new Steam screenshots automatically (F12 / Steam+R1 on Deck)")
        self.fixed_action = self._action(bar, "Fixed region", self.capture.set_fixed, checkable=True, tip="Re-use the last box on every new screenshot — ideal for game text boxes")
        bar.addSeparator()
        self.ruby_action = self._action(bar, "Furigana", self._toggle_ruby, "F", checkable=True)
        self.jlpt_action = self._action(bar, "JLPT colors", self._toggle_jlpt, "J", checkable=True)
        bar.addSeparator()
        self.top_action = self._action(bar, "Pin on top", self._set_on_top, checkable=True)
        self.preferences = Preferences(self, self.update_action)
        self.device_label = DeviceLabel(self.devices)
        self.statusBar().addPermanentWidget(self.device_label)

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
        self.top_block = TitledBlock(PICTURE_TITLE, self.top, self.text_blocks.stepper("log"))
        self.reader_block = TitledBlock("Reader", self.reader_scroll, self.text_blocks.stepper("reader"))
        self.source_block = TitledBlock("Text (editable)", self.source, self.text_blocks.stepper("source"))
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
        self.study_panel.knowRequested.connect(self.learning.know_word)
        self.study_panel.removeRequested.connect(self.stop_studying)
        self.tabs.addTab(self.study_panel, "Study")
        self.progress_panel = ProgressPanel(self.ctx.progress, self.ctx.study, self.ctx.known, self.ctx.reader.jlpt_lists)
        self.progress_panel.studyRequested.connect(self.study_suggested)
        self.tabs.addTab(self.progress_panel, "Progress")
        self.tabs.currentChanged.connect(self._on_tab)
        self._update_study_count()
        self._tab_blocks = ("word", "sentence", "known", "study")
        self.tabs.setCornerWidget(SizeButtons("this tab", self._step_tab_text))
        self._register_text_blocks()
        for keys, direction in (("Ctrl+-", -1), ("Ctrl+=", +1), ("Ctrl++", +1)):
            QShortcut(QKeySequence(keys), self, activated=lambda d=direction: self.text_blocks.step(self.text_blocks.current(self.focusWidget()), d))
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
        self.card_buttons = SizeButtons("the card over the game", self.text_blocks.stepper("card"), title="Hover card")
        bottom.addWidget(self.card_buttons)
        right_layout.addLayout(bottom)

        main = QSplitter(Qt.Orientation.Horizontal)
        main.addWidget(left)
        main.addWidget(right)
        main.setSizes([760, 420])
        self.setCentralWidget(main)

    def _update_hotkey_tips(self) -> None:
        """The global hotkeys can change in the settings window."""
        s = self.ctx.settings

        def anywhere(combo: str) -> str:
            return f" ({hotkey_text(combo)} anywhere)" if combo else ""

        for action, tip in (
            (self.hover_action, "Pick the game window, then point at Japanese text for readings, meanings and "
                                f"translation{anywhere(s.hover_hotkey)}"),
            (self.panel_action, "Cards of the game's lines: furigana, translation, grammar and words to study"
                                + (f" ({hotkey_text(s.translate_hotkey)} translates the screen)" if s.translate_hotkey else "")),
            (self.live_action, "Watch a text box continuously and show it with furigana in a floating panel"
                               f"{anywhere(s.live_hotkey)}"),
        ):
            action.setToolTip(f"{tip}  ({action.shortcut().toString()})")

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
        self.text_blocks.apply_all()  # the card's comes with hover mode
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

    def apply_settings(self, new: Settings) -> None:
        self.preferences.apply(new)

    def welcome_if_new(self) -> None:
        self.preferences.welcome_if_new()

    def show_welcome(self) -> None:
        self.preferences.show_welcome()

    def check_for_updates(self) -> None:
        self.preferences.check()

    def on_update_checked(self, release) -> None:
        self.preferences.on_checked(release)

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

    def _on_game_word(self, text: str, index: int, _start: int = 0) -> None:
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
        self.capture.select_screen_region(callback)

    def open_image(self) -> None:
        self.capture.open_image()

    def load_image(self, path: Path) -> bool:
        return self.capture.load_image(path)

    def paste(self) -> None:
        self.capture.paste()

    def _on_canvas_region(self, region: Region) -> None:
        self.capture.on_canvas_region(region)

    def run_ocr(self, image: Image.Image, on_text=None, on_error=None) -> None:
        self.capture.run_ocr(image, on_text, on_error)

    def show_text(self, text: str) -> None:
        self.source.setPlainText(text)
        self.analyze(text, focus=False)

    # --- reading -----------------------------------------------------------
    def current_analysis(self) -> SentenceAnalysis | None:
        return self._analysis

    def word_detail(self, index: int):
        if self._analysis is None or not 0 <= index < len(self._analysis.words):
            return None
        word = self._analysis.words[index].word
        return self.ctx.reader.detail(word) if word.explained else None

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
        grammar = self.ctx.reader.grammar_notes(self._analysis, MAX_GRAMMAR_NOTES)
        self._set_html("sentence", detail_html.sentence_html(self._analysis, details, note, grammar))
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
        return self.learning.start_studying(lemma, context)

    def on_translated(self, sentence: str, _translation: str) -> None:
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
        context = Context(sentence, start - s0, self.translations.translation(sentence), self.hover.picture(text))
        self.start_studying(word.lemma, context)

    def stop_studying(self, lemma: str) -> None:
        self.learning.stop_studying(lemma)

    def _refresh_study(self) -> None:
        self.study_panel.refresh()
        self._update_study_count()
        self._refresh_progress()  # coverage and suggestions follow Study and known words

    def _update_study_count(self) -> None:
        total = self.study_panel.total()
        self.tabs.setTabText(self.tabs.indexOf(self.study_panel), f"Study ({total})" if total else "Study")

    def _step_tab_text(self, direction: int) -> None:
        index = self.tabs.currentIndex()
        if index < len(self._tab_blocks):  # Progress keeps its own sizes
            self._step_text(self._tab_blocks[index], direction)

    def study_suggested(self, lemma: str, sentence: str, start: int) -> None:
        """A word looked up often, to Study with the sentence it was last looked up in."""
        translation = self.translations.translation(sentence) if sentence else ""
        self.start_studying(lemma, Context(sentence, start, translation or "", None))

    def _on_tab(self, index: int) -> None:
        if self.tabs.widget(index) is self.progress_panel:
            self.progress_panel.refresh()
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
            word = self._analysis.words[index].word
            if word.is_content:  # a particle is no word looked up
                sentence, start = word_context(self._analysis, index)
                self.progress.looked_up(word.lemma, sentence, start)

    def _refresh_progress(self) -> None:
        if self.tabs.currentWidget() is self.progress_panel:
            self.progress_panel.refresh()
        self.panel.refresh_progress()

    def _render_word(self, index: int) -> bool:
        """Fill the Word tab without bringing it to the front."""
        if self._analysis is None or not 0 <= index < len(self._analysis.words):
            return False
        word = self._analysis.words[index].word
        if not word.explained:
            return False
        detail = self.ctx.reader.detail(word)
        known = self.ctx.known
        self._set_html("word", detail_html.word_html(detail, known.is_word_known(word.lemma), set(known.kanji())))
        return True

    def toggle_known(self, index: int) -> None:
        if self._analysis is None:
            return
        word = self._analysis.words[index].word
        if word.is_content:
            self.learning.toggle_word(word.lemma)

    def toggle_kanji(self, kanji: str) -> None:
        self.learning.toggle_kanji(kanji)

    def word_menu(self, index: int, pos: QPoint) -> None:
        menu = word_menu.build(self, index, self)
        if menu is not None:
            menu.exec(pos)
            menu.deleteLater()

    # --- names -------------------------------------------------------------
    def ask_name(self, text: str, start: int) -> None:
        """The user says that the word there is a name, and how it is read."""
        self.learning.ask_name(text, self.ctx.reader.name_candidates(text, start), self)

    def forget_name(self, name: str) -> None:
        self.learning.forget_name(name)

    def _on_names_changed(self) -> None:
        self._reannotate()
        self._retranslate_reader()
        self.hover.refresh_known()
        self._refresh_study()

    # --- translation of the reader's text ----------------------------------
    def translate_sentence(self) -> None:
        """Translate the text of the reader, one sentence at a time as the hover card does."""
        if self._analysis is None or self._analysis.translation is not None:
            return
        for sentence in sentences(self._analysis.text):
            self.translations.request(sentence)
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
        translation, _ = text_translation(self.translations, analysis.text)
        if translation is not None:
            self._analysis = replace(analysis, translation=translation)
        self._render_sentence()

    def _translation_note(self) -> str:
        return text_translation(self.translations, self._analysis.text)[1]

    def _on_translator_installed(self) -> None:
        self._bg.run(translate.reset, lambda _: self._translate_again(), self.status)  # it may wait for a translation

    def _translate_again(self) -> None:
        self.translations.forget()
        self._retranslate_reader()

    def _retranslate_reader(self) -> None:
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
        self.panel.set_show_ruby(enabled)
        self.update_settings(show_furigana=enabled)

    def _toggle_jlpt(self, enabled: bool) -> None:
        self.ruby.set_show_jlpt(enabled)
        self.hover.card.set_show_jlpt(enabled)
        self.known_panel.set_show_levels(enabled)
        if self.live.overlay is not None:
            self.live.overlay.ruby.set_show_jlpt(enabled)
        self.panel.set_show_jlpt(enabled)
        self.update_settings(show_jlpt_colors=enabled)

    def _step_text(self, block: str, direction: int) -> None:
        self.text_blocks.step(block, direction)

    def _percent(self, block: str) -> int:
        return self.text_blocks.percent(block)

    def _apply_text_size(self, block: str) -> None:
        self.text_blocks.apply(block)

    def _register_text_blocks(self) -> None:
        css = theme.japanese_css
        blocks = self.text_blocks
        blocks.register("log", lambda p, base: self.game_log.setStyleSheet(css(base, p)), self.game_log.viewport())
        blocks.register("reader", lambda p, base: self.ruby.set_font_size(max(MIN_READER_PT, round(base * p / 100))),
                        self.ruby, self.reader_scroll.viewport())
        blocks.register("source", lambda p, base: self.source.setStyleSheet(css(base, p)), self.source.viewport())
        for block in ("word", "sentence"):
            blocks.register(block, lambda p, base, block=block: self._apply_html_size(block, p),
                            self._html_view(block).viewport())
        known = [w for tab in (self.known_panel.words_tab, self.known_panel.kanji_tab)
                 for w in (tab.list.viewport(), tab.entry, tab.filter)]
        blocks.register("known", lambda p, base: self.known_panel.set_text_style(css(base, p)), *known)
        blocks.register("study", lambda p, base: self.study_panel.set_text_percent(p),
                        self.study_panel, self.study_panel.scroll.viewport(), self.study_panel.view.viewport())

    def _apply_html_size(self, block: str, percent: int) -> None:
        self._html_view(block).setStyleSheet(f"font-size: {theme.BASE_PT * percent / 100:.1f}pt;")
        self._set_html(block, self._html[block])

    def _html_view(self, block: str) -> QTextBrowser:
        return self.word_view if block == "word" else self.sentence_view

    def _set_html(self, block: str, html: str) -> None:
        self._html[block] = html
        self._html_view(block).setHtml(scaled_html(html, self._percent(block)))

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
        self.capture.stop()
        self.live.stop()
        self.hover.stop()
        self.voice.stop()  # no thread left in the sound device while Python ends
        super().closeEvent(event)
