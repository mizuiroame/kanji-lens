"""Build the application context and run the Qt event loop."""

from __future__ import annotations

import logging
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from .. import config, ipc, ocr, paths, translate
from ..card_store import CardStore
from ..dictionary.lookup import Dictionary, DictionaryUnavailable
from ..hotkey import GlobalHotkeys, join_combo, split_combo
from ..known import KnownStore
from ..names import NameStore
from ..progress import ProgressStore
from ..reader import Reader
from ..study import StudyStore
from ..text.tokenizer import default_tokenizer
from ..translation_store import TranslationStore
from . import first_run, theme
from .game_panel import hotkey_text
from .main_window import AppContext, MainWindow

log = logging.getLogger(__name__)


def build_context() -> AppContext:
    try:
        dictionary = Dictionary(paths.dictionary_db())
    except DictionaryUnavailable as exc:
        log.warning("%s", exc)
        dictionary = None
    known = KnownStore(paths.user_db())
    reader = Reader(default_tokenizer(), known, dictionary, NameStore(paths.user_db()))
    settings = config.load()
    translate.configure(settings.use_gpu)
    study = StudyStore(paths.user_db(), retention=settings.study_retention)
    return AppContext(reader=reader, known=known, ocr=ocr.OcrEngine(settings.use_gpu), settings=settings, study=study,
                      cards=CardStore(paths.user_db()), progress=ProgressStore(paths.user_db()),
                      translations=TranslationStore(paths.user_db()))


APP_ID = "Mizuiro.KanjiLens"
LOG_BYTES = 2_000_000


def _setup_diagnostics() -> None:
    """Log to a file: the GUI runs under pythonw where stderr doesn't exist.

    Also routes uncaught exceptions (including ones raised inside Qt slots)
    and native crashes (faulthandler) into the same file.
    """
    import faulthandler
    from logging.handlers import RotatingFileHandler

    log_path = paths.data_dir() / "kanjilens.log"
    handler = RotatingFileHandler(log_path, maxBytes=LOG_BYTES, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    crash_file = open(paths.data_dir() / "crash.log", "a", encoding="utf-8")  # noqa: SIM115 - kept open for faulthandler
    faulthandler.enable(file=crash_file)

    def excepthook(kind, value, tb) -> None:
        logging.getLogger("kanjilens").error("uncaught exception", exc_info=(kind, value, tb))

    sys.excepthook = excepthook
    if sys.stderr is None:  # pythonw: libraries that print progress would crash on None
        sys.stderr = open(paths.data_dir() / "stderr.log", "a", encoding="utf-8")  # noqa: SIM115
        # the CLI's basicConfig handler captured the None stream; drop it
        for h in [h for h in root.handlers if isinstance(h, logging.StreamHandler) and getattr(h, "stream", 1) is None]:
            root.removeHandler(h)
    if sys.stdout is None:
        sys.stdout = sys.stderr


def _claim_taskbar_identity() -> None:
    """Without its own id, Windows groups the window under python.exe and shows Python's icon."""
    if sys.platform != "win32":
        return
    import ctypes

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


def run(initial_command: str | None = None) -> int:
    _setup_diagnostics()
    _claim_taskbar_identity()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("KanjiLens")
    app.setDesktopFileName("io.github.kanjilens")
    app.setWindowIcon(theme.app_icon())
    app.setStyleSheet(theme.stylesheet())

    if ipc.send(initial_command or "show"):
        return 0  # another instance is running and took the command
    if first_run.is_needed() and not first_run.run():
        return 0

    window = MainWindow(build_context())
    server = ipc.CommandServer(window)
    server.command.connect(lambda cmd: _dispatch(window, cmd))
    if not server.listen():
        log.warning("IPC server unavailable; `kanjilens capture` won't reach this window")

    hotkeys = _HotkeyBinding(window)
    if hotkeys.bind():
        window.status(f"Hover from anywhere: {hotkey_text(window.ctx.settings.hover_hotkey)}", 6000)
    window.hotkeysChanged.connect(lambda: hotkeys.bind() or window.status("No hotkey is on", 6000))
    app.aboutToQuit.connect(hotkeys.stop)
    app.aboutToQuit.connect(lambda: _shutdown(window))

    window.place_on_screen()
    window.show()
    _restore_arranged_game()
    window.hover.preload()
    window.check_for_updates()
    window.preferences.serve_text()
    if not initial_command:
        QTimer.singleShot(0, window.welcome_if_new)  # once the window is drawn
    if initial_command:
        _dispatch(window, initial_command)
    return app.exec()


SHUTDOWN_WAIT_MS = 5000


def _same_spelling(combo: str) -> str:
    """<Alt>+<Ctrl>+H and <ctrl>+<alt>+h are one hotkey, not two that fire together."""
    modifiers, key = split_combo(combo)
    return join_combo(modifiers, key) if key else combo


class _HotkeyBinding:
    """The global hotkeys of the settings; bound again when they change."""

    def __init__(self, window: MainWindow) -> None:
        self._window = window
        self._hotkeys: GlobalHotkeys | None = None

    def bind(self) -> bool:
        self.stop()
        s, w = self._window.ctx.settings, self._window
        self._hotkeys = GlobalHotkeys({_same_spelling(combo): emit for combo, emit in (
            (s.hotkey, w.hotkeyPressed.emit),
            (s.live_hotkey, w.liveHotkeyPressed.emit),
            (s.hover_hotkey, w.hoverHotkeyPressed.emit),
            (s.known_hotkey, w.knownHotkeyPressed.emit),
            (s.unknown_hotkey, w.unknownHotkeyPressed.emit),
            (s.study_hotkey, w.studyHotkeyPressed.emit),
            (s.translate_hotkey, w.translateHotkeyPressed.emit),
            (s.report_hotkey, w.reportHotkeyPressed.emit),
        )})
        return self._hotkeys.start()

    def stop(self) -> None:
        if self._hotkeys is not None:
            self._hotkeys.stop()
            self._hotkeys = None


def _restore_arranged_game() -> None:
    """A game KanjiLens arranged the screen for, and that it didn't give back because it was closed by force."""
    from .. import arranged
    from .panel_dock import Win32Game

    arranged.restore_left_over(Win32Game)


def _shutdown(window: MainWindow) -> None:
    """Let in-flight OCR/translation finish (bounded), then close the databases."""
    window.live.stop()
    window.text_server.stop()
    window.hover.close()
    window.panel.stop()
    window.study_panel.stop()
    window.cat_installer.stop()
    window.background.wait(SHUTDOWN_WAIT_MS)
    window.ctx.known.close()
    window.ctx.study.close()
    window.ctx.reader.close()


def _dispatch(window: MainWindow, command: str) -> None:
    if command in {"capture", "region"}:
        window.start_capture()
    elif command == "live":
        window.live.toggle()
    elif command == "hover":
        window.toggle_hover()
    elif command == "panel":
        window.panel.open()
    else:
        window.showNormal()
        window.raise_()
        window.activateWindow()
