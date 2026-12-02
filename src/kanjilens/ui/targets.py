"""What hover mode watches: a game window (follows it around) or a fixed screen area."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from PIL import Image
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QGuiApplication, QScreen

from ..capture import screen as screen_capture
from ..capture import windows
from ..config import Region


class Target(Protocol):
    label: str

    def rect(self) -> QRect | None:
        """Global logical rectangle, or None while hidden/minimised/closed."""
        ...

    def grab(self, rect: QRect) -> Image.Image | None:
        """The target's pixels for ``rect`` (None = skip this scan)."""
        ...

    def under_cursor(self) -> bool:
        """Is the target what the mouse is actually over (not a window covering it)?"""
        ...


def grab_screen(rect: QRect) -> Image.Image | None:
    scr = screen_for(rect.center())
    local = rect.translated(-scr.geometry().topLeft())
    try:
        return screen_capture.grab_region_qt(scr, Region(local.x(), local.y(), local.width(), local.height()))
    except screen_capture.CaptureError:
        return None


def screen_for(point: QPoint) -> QScreen:
    return QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()


def physical_to_logical(rect: windows.Rect) -> QRect:
    """Win32/X11 report physical pixels; Qt draws in logical ones (HiDPI scaling)."""
    for scr in QGuiApplication.screens():
        geo, dpr = scr.geometry(), scr.devicePixelRatio()
        phys = QRect(geo.x(), geo.y(), round(geo.width() * dpr), round(geo.height() * dpr))
        if phys.contains(QPoint(rect.x + rect.width // 2, rect.y + rect.height // 2)):
            return QRect(
                geo.x() + round((rect.x - geo.x()) / dpr),
                geo.y() + round((rect.y - geo.y()) / dpr),
                round(rect.width / dpr),
                round(rect.height / dpr),
            )
    return QRect(rect.x, rect.y, rect.width, rect.height)


def logical_to_physical(rect: QRect) -> windows.Rect:
    """The other way, to move a window with Win32."""
    for scr in QGuiApplication.screens():
        geo, dpr = scr.geometry(), scr.devicePixelRatio()
        if geo.contains(rect.center()):
            return windows.Rect(
                geo.x() + round((rect.x() - geo.x()) * dpr),
                geo.y() + round((rect.y() - geo.y()) * dpr),
                round(rect.width() * dpr),
                round(rect.height() * dpr),
            )
    return windows.Rect(rect.x(), rect.y(), rect.width(), rect.height())


@dataclass
class WindowTarget:
    handle: int
    label: str
    _area: windows.Rect | None = field(default=None, repr=False, compare=False)  # from rect(), for grab()

    def rect(self) -> QRect | None:
        self._area = windows.game_rect(self.handle)  # an emulator's menus are not the game
        return physical_to_logical(self._area) if self._area else None

    def grab(self, rect: QRect) -> Image.Image | None:
        # Window content even when covered (PrintWindow). Fallback: the screen,
        # but only while the game is really what's visible under the mouse.
        content = windows.capture_game(self.handle, self._area)  # the same area rect() measured
        if content is not None:
            return content
        return grab_screen(rect) if self.under_cursor() else None

    def under_cursor(self) -> bool:
        under = windows.window_under_cursor()
        return under is None or under == self.handle


@dataclass
class RegionTarget:
    screen_name: str
    region: Region
    label: str = "screen area"

    def rect(self) -> QRect | None:
        scr = next((s for s in QGuiApplication.screens() if s.name() == self.screen_name), QGuiApplication.primaryScreen())
        origin = scr.geometry().topLeft()
        return QRect(origin.x() + self.region.x, origin.y() + self.region.y, self.region.width, self.region.height)

    def grab(self, rect: QRect) -> Image.Image | None:
        return grab_screen(rect)

    def under_cursor(self) -> bool:
        return True
