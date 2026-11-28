"""Optional global hotkey (pynput). Works on Windows and X11, not on Wayland.

On Wayland / Steam Deck bind a system shortcut or Steam Input button to the
command ``kanjilens capture`` instead; it signals the running app over IPC.
"""

from __future__ import annotations

import logging
from typing import Callable

log = logging.getLogger(__name__)


class GlobalHotkey:
    def __init__(self, combo: str, callback: Callable[[], None]) -> None:
        self._combo = combo
        self._callback = callback
        self._listener = None

    def start(self) -> bool:
        """Returns False when global hotkeys aren't possible here."""
        try:
            from pynput import keyboard
        except Exception as exc:  # ImportError, or backend errors on Wayland/headless
            log.info("global hotkey disabled: %s", exc)
            return False
        try:
            self._listener = keyboard.GlobalHotKeys({self._combo: self._callback})
            self._listener.start()
        except Exception as exc:  # invalid combo or no X server
            log.warning("could not register hotkey %s: %s", self._combo, exc)
            self._listener = None
            return False
        return True

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
