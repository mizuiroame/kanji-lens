"""The text size of each part of the window ("blocks"), kept in Settings.text_percent.

Each view registers how a size is applied to it and which of its widgets zoom with the wheel."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtWidgets import QWidget

from ..config import Settings
from .text_size import DEFAULT_PERCENT, Step, WheelZoom, bounded, next_percent

Apply = Callable[[int, int], None]  # (percent, base font size in points)
STATUS_MS = 2000
DEFAULT_BLOCK = "reader"


@dataclass(frozen=True)
class _Block:
    apply: Apply
    widgets: tuple[QWidget, ...]


class TextBlocks:
    def __init__(self, settings: Callable[[], Settings], save: Callable[[dict[str, int]], None],
                 status: Callable[..., None]) -> None:
        """``save(text_percent)`` stores the new sizes; ``status(message, timeout_ms)`` tells the user."""
        self._settings = settings
        self._save = save
        self._status = status
        self._blocks: dict[str, _Block] = {}
        self._zooms: list[WheelZoom] = []

    def register(self, name: str, apply: Apply, *widgets: QWidget) -> None:
        if name in self._blocks:
            raise ValueError(f"text block {name!r} registered twice")
        self._blocks[name] = _Block(apply, widgets)
        if widgets:
            self._zooms.append(WheelZoom(self.stepper(name), *widgets))

    def percent(self, name: str) -> int:
        return bounded(self._settings().text_percent.get(name, DEFAULT_PERCENT))

    def stepper(self, name: str) -> Step:
        return lambda direction: self.step(name, direction)

    def step(self, name: str, direction: int) -> None:
        percent = next_percent(self.percent(name), direction)
        self._save({**self._settings().text_percent, name: percent})
        self.apply(name)
        self._status(f"Text size: {percent}%", STATUS_MS)

    def apply(self, name: str) -> None:
        self._blocks[name].apply(self.percent(name), self._settings().font_size)

    def apply_all(self) -> None:
        for name in self._blocks:
            self.apply(name)

    def block_of(self, widget: QWidget | None) -> str | None:
        if widget is None:
            return None
        return next((name for name, block in self._blocks.items()
                     if any(w is widget or w.parent() is widget for w in block.widgets)), None)

    def current(self, focus: QWidget | None) -> str:
        """For the keyboard: the block under the mouse, or else the one being typed in."""
        under_mouse = next((name for name, block in self._blocks.items() if any(w.underMouse() for w in block.widgets)), None)
        return under_mouse or self.block_of(focus) or DEFAULT_BLOCK
