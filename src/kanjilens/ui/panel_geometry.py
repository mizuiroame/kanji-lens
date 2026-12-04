"""Where the game panel goes (logical pixels): no Qt windows here, only rectangles.

``place``: beside the game; on the next screen when there is no room; over the game's edge when it fills the
only screen (PanelDock shares that screen out instead when the game is a window it can make smaller);
never over a game in exclusive fullscreen (that would minimise it).
``arrange``: share one screen out, like an emulator window: the game as big as fits, the panel at its side."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from PySide6.QtCore import QRect

Mode = Literal["docked", "other_screen", "overlay", "floating"]
GAP = 4
MIN_HEIGHT = 360


@dataclass(frozen=True)
class Placement:
    mode: Mode
    rect: QRect | None = None  # None: leave the panel where it is


def _screen_of(rect: QRect, screens: Sequence[QRect]) -> QRect:
    center = rect.center()
    return next((s for s in screens if s.contains(center)), screens[0])


def _height(top: int, height: int, screen: QRect) -> tuple[int, int]:
    """At least usable, never off the screen."""
    height = min(max(height, MIN_HEIGHT), screen.height())
    top = min(max(top, screen.top()), screen.bottom() + 1 - height)
    return top, height


def _beside(game: QRect, screen: QRect, width: int, side: str) -> QRect | None:
    room_right = screen.right() - game.right() - GAP
    room_left = game.left() - screen.left() - GAP
    if side == "auto":
        side = "right" if room_right >= width or room_right >= room_left else "left"
    if (room_right if side == "right" else room_left) < width:
        return None
    x = game.right() + 1 + GAP if side == "right" else game.left() - GAP - width
    top, height = _height(game.top(), game.height(), screen)
    return QRect(x, top, width, height)


def _next_screen(game: QRect, here: QRect, screens: Sequence[QRect], width: int, side: str) -> QRect | None:
    order = ("right", "left") if side in {"auto", "right"} else ("left", "right")
    for direction in order:
        for screen in screens:
            touching = screen.left() == here.right() + 1 if direction == "right" else screen.right() + 1 == here.left()
            if touching and screen.width() >= width:
                x = screen.left() if direction == "right" else screen.right() + 1 - width
                top, height = _height(game.top(), game.height(), screen)
                return QRect(x, top, width, height)
    return None


def place(game: QRect, screens: Sequence[QRect], width: int, side: str, kind: str) -> Placement:
    """``kind``: normal, maximized, fullscreen (borderless) or exclusive (exclusive fullscreen)."""
    here = _screen_of(game, screens)
    if kind != "exclusive" and (rect := _beside(game, here, width, side)) is not None:
        return Placement("docked", rect)
    if (rect := _next_screen(game, here, screens, width, side)) is not None:
        return Placement("other_screen", rect)
    if kind == "exclusive":
        return Placement("floating")
    visible = game.intersected(here)
    x = visible.left() if side == "left" else visible.right() + 1 - width
    return Placement("overlay", QRect(x, visible.top(), width, visible.height()))


def arrange(screen: QRect, game: QRect, width: int, side: str, resizable: bool) -> tuple[QRect, QRect]:
    """(where the game goes, where the panel goes) on one screen."""
    side = "left" if side == "left" else "right"
    panel_x = screen.left() if side == "left" else screen.right() + 1 - width
    panel = QRect(panel_x, screen.top(), width, screen.height())
    area_x = screen.left() + width if side == "left" else screen.left()
    area = QRect(area_x, screen.top(), screen.width() - width, screen.height()).adjusted(GAP, GAP, -GAP, -GAP)
    if resizable and game.width() > 0 and game.height() > 0:
        scale = min(area.width() / game.width(), area.height() / game.height())
        size = (round(game.width() * scale), round(game.height() * scale))
    else:
        size = (min(game.width(), area.width()), min(game.height(), area.height()))
    placed = QRect(0, 0, *size)
    placed.moveCenter(area.center())
    return placed, panel
