"""The main window's Settings, Help and update notice."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction

from .. import config, updater, updates
from ..config import Settings
from .settings_dialog import HOTKEYS, SettingsDialog
from .update_install import UpdateInstaller
from .welcome import WelcomeDialog

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

RESTART_FIELDS = {"use_gpu": "reading on the graphics card"}
HOTKEY_FIELDS = frozenset(name for name, _ in HOTKEYS)
STUDY_FIELDS = frozenset({"study_include_known", "study_new_per_day"})
STATUS_MS = 8000


_UNANSWERED = object()


def _fetch() -> updates.Release | None | object:
    try:
        return updates.fetch_newest()
    except (OSError, ValueError) as exc:  # no network, GitHub's rate limit, a captive portal's page
        log.info("could not check for a new version: %s", exc)
        return _UNANSWERED


def _today() -> datetime:
    return datetime.now(timezone.utc)


class Preferences(QObject):
    def __init__(self, window: MainWindow, update_action: QAction) -> None:
        super().__init__(window)
        self.window = window
        self.update_action = update_action
        self._release: updates.Release | None = None
        self._checking = False
        update_action.setVisible(False)
        self.installer = UpdateInstaller(window)
        update_action.triggered.connect(self._open_release)

    # --- settings ------------------------------------------------------------------------------
    def open_settings(self) -> None:
        speaker = self.window.speaker
        dialog = SettingsDialog(self.window.ctx.settings, self.window, voices=speaker.voices.japanese_voices(),
                                listen=speaker.listen)
        if dialog.exec() == SettingsDialog.DialogCode.Accepted:
            self.apply(dialog.settings())

    def apply(self, new: Settings) -> None:
        window = self.window
        old = window.ctx.settings
        changes = config.changed_fields(old, new)
        if not changes:
            return
        window.update_settings(**changes)
        if {"watch_screenshots", "screenshot_dirs"} & changes.keys():
            window.watch_action.blockSignals(True)
            window.watch_action.setChecked(new.watch_screenshots)
            window.watch_action.blockSignals(False)
            window.capture.set_watching(new.watch_screenshots)
        if "study_retention" in changes:
            window.ctx.study.set_retention(new.study_retention)
        if STUDY_FIELDS & changes.keys():
            window.study_panel.set_options(new.study_include_known, new.study_new_per_day)
        window.panel.apply_settings(new, changes.keys())
        problem = self.serve_text() if {"websocket", "websocket_port"} & changes.keys() else ""
        if "speech_voice" in changes:
            window.speaker.voices.choose(new.speech_voice)
        if "game_voice" in changes:
            window.voice.apply_setting(new.game_voice)
        if HOTKEY_FIELDS & changes.keys():
            window.hotkeysChanged.emit()
        if changes.get("check_updates"):
            self.check()
        later = [text for name, text in RESTART_FIELDS.items() if name in changes]
        message = f"Saved. Restart KanjiLens to change {', '.join(later)}." if later else "Settings saved"
        window.status(f"{message}. {problem}" if problem else message, STATUS_MS)

    def serve_text(self) -> str:
        """The websocket on or off, as Settings say; what went wrong (said in the status bar), or ""."""
        s, server = self.window.ctx.settings, self.window.text_server
        if not s.websocket:
            server.stop()
            return ""
        if server.start(s.websocket_port):
            return ""
        problem = f"Could not send the lines read: {server.error}."
        self.window.status(problem, STATUS_MS)
        return problem

    # --- the tour ------------------------------------------------------------------------------------
    def welcome_if_new(self) -> None:
        if not self.window.ctx.settings.welcome_shown:
            self.window.update_settings(welcome_shown=True)  # once, even if it is closed at once
            self.show_welcome()

    def show_welcome(self) -> None:
        WelcomeDialog(self.window.ctx.settings, self.window).exec()

    # --- updates -------------------------------------------------------------------------------------
    def check(self) -> None:
        s = self.window.ctx.settings
        if self._checking or not s.check_updates or not updates.is_due(s.last_update_check, _today()):
            return
        self._checking = True
        self.window.background.run(_fetch, self.on_checked, self._on_failed)

    def _on_failed(self, message: str) -> None:
        self._checking = False
        log.warning("update check failed: %s", message)

    def on_checked(self, release: updates.Release | None | object) -> None:
        self._checking = False
        if release is _UNANSWERED:
            return  # offline: asked again the next time KanjiLens starts
        if not updates.is_newer(release):
            self.window.update_settings(last_update_check=_today().date().isoformat())
            return
        # A newer one isn't recorded as checked: until it is installed, every start asks again and shows "New".
        self._release = release
        self.update_action.setText(f"New: {release.version}")
        how = "install it" if updater.install_dir() and release.asset else "open its page to download it"
        self.update_action.setToolTip(f"KanjiLens {release.version} is out: {how}")
        self.update_action.setVisible(True)
        self.window.status(f"KanjiLens {release.version} is out: press \"New\" in the toolbar to get it", STATUS_MS)

    def _open_release(self) -> None:
        if self._release is not None:
            self.installer.offer(self._release)  # installed from here in the exe, else its page opens
