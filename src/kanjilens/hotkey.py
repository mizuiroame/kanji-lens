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
from typing import Callable, Iterable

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


MODIFIER_ORDER = ("ctrl", "alt", "shift", "cmd")
KEY_CHOICES = tuple("abcdefghijklmnopqrstuvwxyz0123456789") + tuple(f"f{i}" for i in range(1, 13))


def split_combo(combo: str) -> tuple[frozenset[str], str]:
    """'<ctrl>+<alt>+h' -> ({'ctrl', 'alt'}, 'h'); '' -> (set(), '')."""
    parts = [p.strip().strip("<>").lower() for p in combo.split("+") if p.strip()]
    keys = [p for p in parts if p not in _VK_MODIFIERS]
    return frozenset(p for p in parts if p in _VK_MODIFIERS), keys[-1] if keys else ""


def join_combo(modifiers: Iterable[str], key: str) -> str:
    """The settings' format: modifiers in a fixed order, then the key; named keys in <>."""
    chosen = set(modifiers)
    names = [f"<{m}>" for m in MODIFIER_ORDER if m in chosen] + [key if len(key) == 1 else f"<{key}>"]
    return "+".join(names)


def combo_problem(combo: str) -> str | None:
    """Why this combo can't be a global hotkey; None if it can ('' = off)."""
    if not combo:
        return None
    try:
        parse_combo(combo)
    except ValueError as exc:
        return str(exc)
    modifiers, key = split_combo(combo)
    if key not in _VK_NAMED and not modifiers & {"ctrl", "alt"}:
        return f"{combo}: a letter or a number needs Ctrl or Alt, or it fires while typing"
    return None


def hotkey_problems(combos: dict[str, str], changed: Iterable[str] | None = None) -> list[str]:
    """Every combo that can't be used, and every pair that would fire together.

    With ``changed``, only the problems that involve those names: one written by hand
    long ago must not stop the user from saving something else.
    """
    changed = set(combos if changed is None else changed)
    problems = [p for name in combos if name in changed for p in [combo_problem(combos[name])] if p]
    usable = [(name, combo, *split_combo(combo)) for name, combo in combos.items() if combo and not combo_problem(combo)]
    for i, (name, combo, mods, key) in enumerate(usable):
        for other, other_combo, other_mods, other_key in usable[i + 1:]:
            if key != other_key or not {name, other} & changed:
                continue
            if mods == other_mods:
                problems.append(f"{combo} is used twice ({name} and {other})")
            elif mods <= other_mods or other_mods <= mods:  # polling doesn't ask for the other modifiers to be up
                problems.append(f"{combo} and {other_combo} would fire together")
    return problems


class ChordState:
    """Edge detection: fire once per press, not on every poll while held."""

    def __init__(self, chord: Chord, is_pressed: Callable[[int], bool] | None = None) -> None:
        self.chord = chord
        # Bound again while its keys are still held (just saved in Settings): that press isn't a new one.
        self._down = is_pressed is not None and self._held(is_pressed)

    def _held(self, is_pressed: Callable[[int], bool]) -> bool:
        return is_pressed(self.chord.key) and all(is_pressed(m) for m in self.chord.modifiers)

    def update(self, is_pressed: Callable[[int], bool]) -> bool:
        down = self._held(is_pressed)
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
                self._states.append((ChordState(parse_combo(combo), is_pressed), callback))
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
