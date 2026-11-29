"""Global hotkeys that work while the game has focus.

Windows: poll ``GetAsyncKeyState`` with virtual-key codes on a Qt timer.
pynput's GlobalHotKeys silently never fires for Ctrl+Alt+<letter> on Windows
(with Ctrl held the letter arrives as a control character; with a Spanish
layout Ctrl+Alt is also AltGr) — verified by injecting the keys. Polling key
state is layout-independent and needs no hook.

Elsewhere (X11): pynput. On Wayland, bind system shortcuts to the
``kanjilens hover|capture|live`` commands instead (they use IPC).
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger(__name__)

POLL_MS = 40
_VK_MODIFIERS = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "cmd": 0x5B}
_VK_NAMED = {f"f{i}": 0x6F + i for i in range(1, 13)} | {"space": 0x20, "esc": 0x1B, "tab": 0x09}


@dataclass(frozen=True)
class Chord:
    modifiers: tuple[int, ...]
    key: int


def parse_combo(combo: str) -> Chord:
    """'<ctrl>+<alt>+k' -> virtual-key codes. Raises ValueError for unknown keys."""
    modifiers: list[int] = []
    key: int | None = None
    for part in (p.strip().lower() for p in combo.split("+") if p.strip()):
        name = part.strip("<>")
        if name in _VK_MODIFIERS:
            modifiers.append(_VK_MODIFIERS[name])
        elif name in _VK_NAMED:
            key = _VK_NAMED[name]
        elif len(name) == 1 and name.isalnum():
            key = ord(name.upper())
        else:
            raise ValueError(f"unsupported key {part!r} in {combo!r}")
    if key is None:
        raise ValueError(f"no main key in {combo!r}")
    return Chord(tuple(modifiers), key)


class ChordState:
    """Edge detection: fire once per press, not on every poll while held."""

    def __init__(self, chord: Chord) -> None:
        self.chord = chord
        self._down = False

    def update(self, is_pressed: Callable[[int], bool]) -> bool:
        down = is_pressed(self.chord.key) and all(is_pressed(m) for m in self.chord.modifiers)
        fired = down and not self._down
        self._down = down
        return fired


class GlobalHotkeys:
    def __init__(self, bindings: dict[str, Callable[[], None]]) -> None:
        self._bindings = {combo: cb for combo, cb in bindings.items() if combo}
        self._listener = None
        self._timer = None
        self._states: list[tuple[ChordState, Callable[[], None]]] = []

    def start(self) -> bool:
        if not self._bindings:
            return False
        return self._start_polling() if sys.platform == "win32" else self._start_pynput()

    def _start_polling(self) -> bool:
        import ctypes

        from PySide6.QtCore import QTimer

        user32 = ctypes.windll.user32

        def is_pressed(vk: int) -> bool:
            return bool(user32.GetAsyncKeyState(vk) & 0x8000)

        for combo, callback in self._bindings.items():
            try:
                self._states.append((ChordState(parse_combo(combo)), callback))
            except ValueError as exc:
                log.warning("ignoring hotkey: %s", exc)
        if not self._states:
            return False

        def poll() -> None:
            for state, callback in self._states:
                if state.update(is_pressed):
                    log.info("hotkey fired: %s", state.chord)
                    callback()

        self._timer = QTimer()
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(poll)
        self._timer.start()
        return True

    def _start_pynput(self) -> bool:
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
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
