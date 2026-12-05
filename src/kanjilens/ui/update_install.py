"""The "New" button: in the exe, download the release, check it, and restart into it; from source, open its page.

The download runs in the background, its share told in the status bar; a failure leaves this version as it is."""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox

from .. import updater, updates

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

INSTALL, PAGE, LATER = "install", "page", "later"
PROGRESS_MS = 500
STATUS_MS = 10000
QUIT_DELAY_MS = 800  # the status bar is read before the window goes
MB = 1024 * 1024


def ask_user(parent, release: updates.Release) -> str:
    box = QMessageBox(QMessageBox.Icon.Question, "New version",
                      f"KanjiLens {release.version} is out.\n\n"
                      f"Install it now? It is downloaded from GitHub ({release.asset.size // MB} MB) and checked; "
                      "then KanjiLens closes and opens again. Your words, settings and models stay as they are.",
                      parent=parent)
    install = box.addButton("Install", QMessageBox.ButtonRole.AcceptRole)
    page = box.addButton("What's new", QMessageBox.ButtonRole.HelpRole)
    box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(install)
    box.exec()
    clicked = box.clickedButton()
    return INSTALL if clicked is install else PAGE if clicked is page else LATER


def protected_text(release: updates.Release, target: Path) -> str:
    """Why this folder can't be updated from here, and what to do once so the next ones can."""
    local = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return (f"KanjiLens {release.version} is out, but it can't replace its own folder:\n{target}\n\n"
            "Windows protects it (as it does Program Files). Close KanjiLens and move that folder once to one "
            f"of yours, for example:\n{Path(local) / 'Programs' / 'KanjiLens'}\n\n"
            "Opened from there, \"New\" installs by itself. Your words, settings and models stay as they are.")


def explain_protected(parent, release: updates.Release, target: Path) -> str:
    box = QMessageBox(QMessageBox.Icon.Information, "New version", protected_text(release, target), parent=parent)
    box.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)  # the folders can be copied
    page = box.addButton("Download page", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(page)
    box.exec()
    return PAGE if box.clickedButton() is page else LATER


class UpdateInstaller(QObject):
    def __init__(self, window: MainWindow, background=None, quit_app: Callable[[], None] | None = None,
                 quit_delay_ms: int = QUIT_DELAY_MS) -> None:
        super().__init__(window)
        self.window = window
        self._background = background
        self._quit = quit_app or (lambda: QApplication.instance().quit())
        self._quit_delay_ms = quit_delay_ms
        self._done = 0  # bytes so far, written by the download's thread
        self._lock = threading.Lock()
        self._release: updates.Release | None = None
        self._progress = QTimer(self, interval=PROGRESS_MS, timeout=self._tell_progress)
        self.busy = False
        self._cancelled = threading.Event()
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.cancel)

    def cancel(self) -> None:
        """KanjiLens is closing: the download stops at its next piece (the swap, once started, goes on)."""
        self._cancelled.set()

    def offer(self, release: updates.Release, ask: Callable[[updates.Release], str] | None = None,
              explain: Callable[[updates.Release, Path], str] | None = None) -> None:
        target = updater.install_dir()
        if self.busy:
            self.window.status(f"KanjiLens {release.version} is downloading already", STATUS_MS)
            return
        if target is None or release.asset is None:
            QDesktopServices.openUrl(QUrl(release.url))
            return
        if not updater.can_replace(target):  # "Install" isn't offered where it can't work
            choice = explain(release, target) if explain is not None else explain_protected(self.window, release, target)
        else:
            choice = ask(release) if ask is not None else ask_user(self.window, release)
        if choice == PAGE:
            QDesktopServices.openUrl(QUrl(release.url))
        elif choice == INSTALL:
            self._install(release, target)

    # --- installing ---------------------------------------------------------------------------------------
    def _install(self, release: updates.Release, target: Path) -> None:
        self.busy, self._release, self._done = True, release, 0
        self._cancelled.clear()
        self._progress.start()
        self._tell_progress()
        background = self._background or self.window.background
        background.run(lambda: self._fetch(release.asset, target), self._on_ready, self._on_failed)

    def _fetch(self, asset: updater.Asset, target: Path) -> Path:
        """In the background: the checked download, unpacked beside the installed folder."""
        folder = Path(tempfile.mkdtemp(prefix="kanjilens-update-"))
        try:
            zipped = updater.download(asset, folder, progress=self._count, cancelled=self._cancelled.is_set)
            if self._cancelled.is_set():
                raise updater.UpdateError("stopped: KanjiLens closed")
            staged = updater.unpack(zipped, target)
            if self._cancelled.is_set():  # closed while unpacking: the window may never hear back, so tidy now
                shutil.rmtree(staged, ignore_errors=True)
                raise updater.UpdateError("stopped: KanjiLens closed")
            return staged
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _count(self, done: int) -> None:
        with self._lock:
            self._done = done

    def _tell_progress(self) -> None:
        release = self._release
        if release is None or release.asset is None:
            return
        with self._lock:
            done = self._done
        share = round(100 * done / release.asset.size) if release.asset.size else 0
        self.window.status(f"Downloading KanjiLens {release.version}: {share}%", STATUS_MS)

    def _on_ready(self, staged: Path) -> None:
        self._progress.stop()
        if self._cancelled.is_set():  # closed meanwhile: KanjiLens isn't opened again behind the user's back
            shutil.rmtree(staged, ignore_errors=True)
            return
        target = updater.install_dir()
        if target is None:
            self._on_failed("the installed folder can't be found")
            return
        try:
            updater.launch_swap(staged, target)
        except OSError as exc:
            self._on_failed(f"the installer could not start ({exc})")
            return
        self.window.status(f"Installing KanjiLens {self._release.version}: it opens again in a moment", STATUS_MS)
        if self._quit_delay_ms:
            QTimer.singleShot(self._quit_delay_ms, self._quit)
        else:
            self._quit()

    def _on_failed(self, message: str) -> None:
        self._progress.stop()
        self.busy = False
        log.warning("update failed: %s", message)
        self.window.status(f"Could not update: {message}. This version stays.", STATUS_MS)
