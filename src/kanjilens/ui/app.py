"""Build the application context and run the Qt event loop."""

from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QApplication

from .. import config, ipc, ocr, paths
from ..dictionary.lookup import Dictionary, DictionaryUnavailable
from ..hotkey import GlobalHotkeys
from ..known import KnownStore
from ..reader import Reader
from ..text.tokenizer import default_tokenizer
from . import theme
from .main_window import AppContext, MainWindow

log = logging.getLogger(__name__)


def build_context() -> AppContext:
    try:
        dictionary = Dictionary(paths.dictionary_db())
    except DictionaryUnavailable as exc:
        log.warning("%s", exc)
        dictionary = None
    known = KnownStore(paths.user_db())
    reader = Reader(default_tokenizer(), known, dictionary)
    return AppContext(reader=reader, known=known, ocr=ocr.OcrEngine(), settings=config.load())


def run(initial_command: str | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("KanjiLens")
    app.setDesktopFileName("io.github.kanjilens")
    app.setStyleSheet(theme.stylesheet())

    if ipc.send(initial_command or "show"):
        return 0  # another instance is running and took the command

    window = MainWindow(build_context())
    server = ipc.CommandServer(window)
    server.command.connect(lambda cmd: _dispatch(window, cmd))
    if not server.listen():
        log.warning("IPC server unavailable; `kanjilens capture` won't reach this window")

    settings = window.ctx.settings
    hotkeys = GlobalHotkeys({
        settings.hotkey: window.hotkeyPressed.emit,
        settings.live_hotkey: window.liveHotkeyPressed.emit,
        settings.hover_hotkey: window.hoverHotkeyPressed.emit,
        settings.known_hotkey: window.knownHotkeyPressed.emit,
    })
    if hotkeys.start():
        window.status(f"Hotkeys: hover {settings.hover_hotkey} · capture {settings.hotkey} · live panel {settings.live_hotkey}", 6000)
    app.aboutToQuit.connect(hotkeys.stop)
    app.aboutToQuit.connect(lambda: _shutdown(window))

    window.show()
    if initial_command:
        _dispatch(window, initial_command)
    return app.exec()


SHUTDOWN_WAIT_MS = 5000


def _shutdown(window: MainWindow) -> None:
    """Let in-flight OCR/translation finish (bounded), then close the databases."""
    window.live.stop()
    window.hover.stop()
    window.background.wait(SHUTDOWN_WAIT_MS)
    window.ctx.known.close()
    window.ctx.reader.close()


def _dispatch(window: MainWindow, command: str) -> None:
    if command in {"capture", "region"}:
        window.start_capture()
    elif command == "live":
        window.live.toggle()
    elif command == "hover":
        window.toggle_hover()
    else:
        window.showNormal()
        window.raise_()
        window.activateWindow()
