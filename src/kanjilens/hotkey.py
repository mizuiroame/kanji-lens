"""Optional global hotkeys (pynput). Works on Windows and X11, not on Wayland.

On Wayland / Steam Deck bind a system shortcut or Steam Input button to the
commands ``kanjilens capture`` / ``kanjilens live`` instead; they signal the
running app over IPC.
"""

from __future__ import annotations

import logging
from typing import Callable

log = logging.getLogger(__name__)


class GlobalHotkeys:
    def __init__(self, bindings: dict[str, Callable[[], None]]) -> None:
        self._bindings = {combo: cb for combo, cb in bindings.items() if combo}
        self._listener = None

    def start(self) -> bool:
        """Returns False when global hotkeys aren't possible here."""
        if not self._bindings:
            return False
        try:
            from pynput import keyboard
        except Exception as exc:  # ImportError, or backend errors on Wayland/headless
            log.info("global hotkeys disabled: %s", exc)
            return False
        try:
            self._listener = keyboard.GlobalHotKeys(self._bindings)
            self._listener.start()
        except Exception as exc:  # invalid combo or no X server
            log.warning("could not register hotkeys %s: %s", list(self._bindings), exc)
            self._listener = None
            return False
        return True

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
