"""List top-level windows and track a chosen one's on-screen client area.

Windows: Win32 via ctypes (no extra dependency).
Linux X11 / Steam Deck Desktop Mode: ``xdotool`` (preinstalled on many distros;
on SteamOS it may need installing — the app falls back to region selection).
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass

log = logging.getLogger(__name__)

XDOTOOL_TIMEOUT_S = 2
MIN_WINDOW_PX = 120


@dataclass(frozen=True)
class WindowInfo:
    handle: int
    title: str


@dataclass(frozen=True)
class Rect:
    """Physical screen pixels."""

    x: int
    y: int
    width: int
    height: int


def supported() -> bool:
    if sys.platform == "win32":
        return True
    return bool(os.environ.get("DISPLAY")) and shutil.which("xdotool") is not None


# --- Windows -------------------------------------------------------------------------
def _win32():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi
    return ctypes, wintypes, user32, dwmapi


_DWMWA_CLOAKED = 14
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_WS_EX_TRANSPARENT = 0x00000020
_SKIP_EXSTYLE = _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE | _WS_EX_TRANSPARENT  # overlays, tooltips, HUDs
OWN_TITLES = ("KanjiLens",)


def _win_list() -> list[WindowInfo]:
    ctypes, wintypes, user32, dwmapi = _win32()
    own_pid = os.getpid()
    found: list[WindowInfo] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        if user32.GetWindowLongW(hwnd, _GWL_EXSTYLE) & _SKIP_EXSTYLE:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        cloaked = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:
            return True  # hidden UWP / other-desktop windows
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == own_pid:
            return True
        rect = _win_rect(int(hwnd))
        if rect is None or rect.width < MIN_WINDOW_PX or rect.height < MIN_WINDOW_PX:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        if not buffer.value.startswith(OWN_TITLES):
            found.append(WindowInfo(int(hwnd), buffer.value))
        return True

    user32.EnumWindows(visit, 0)
    return found


def _win_rect(handle: int) -> Rect | None:
    ctypes, wintypes, user32, _ = _win32()
    if not user32.IsWindow(handle) or user32.IsIconic(handle):
        return None
    client = wintypes.RECT()
    if not user32.GetClientRect(handle, ctypes.byref(client)):
        return None
    origin = wintypes.POINT(0, 0)
    user32.ClientToScreen(handle, ctypes.byref(origin))
    return Rect(origin.x, origin.y, client.right - client.left, client.bottom - client.top)


GAME_AREA_SHARE = 0.5  # a child window this big is where the game is drawn (an emulator's)


def game_area(client: Rect, children: list[Rect]) -> Rect:
    """The part of the window the game is drawn in: without an emulator's menu and status bars."""
    best, best_area = client, 0
    for child in children:
        x0, y0 = max(child.x, client.x), max(child.y, client.y)
        x1 = min(child.x + child.width, client.x + client.width)
        y1 = min(child.y + child.height, client.y + client.height)
        area = max(0, x1 - x0) * max(0, y1 - y0)
        if area > best_area and area >= GAME_AREA_SHARE * client.width * client.height:
            best, best_area = Rect(x0, y0, x1 - x0, y1 - y0), area
    return best


def _win_children(handle: int) -> list[Rect]:
    ctypes, wintypes, user32, _ = _win32()
    found: list[Rect] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(child, _):
        rect = wintypes.RECT()
        if user32.IsWindowVisible(child) and user32.GetWindowRect(child, ctypes.byref(rect)):
            found.append(Rect(rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top))
        return True

    user32.EnumChildWindows(handle, visit, 0)
    return found


def game_rect(handle: int) -> Rect | None:
    """Where the game is drawn, in physical pixels; the whole client area but in an emulator."""
    client = window_rect(handle)
    if client is None or sys.platform != "win32":
        return client
    return game_area(client, _win_children(handle))


def capture_game(handle: int, area: Rect | None = None):
    """``capture_window`` cut to the game's area (see game_rect)."""
    image = capture_window(handle)
    client = window_rect(handle)
    if image is None or client is None or area is None or area == client:
        return image
    left, top = area.x - client.x, area.y - client.y
    if left < 0 or top < 0 or left + area.width > image.width or top + area.height > image.height:
        return None  # it moved meanwhile: this scan is skipped, the next one has both again
    return image.crop((left, top, left + area.width, top + area.height))


# --- X11 -------------------------------------------------------------------------------
def _xdotool(*args: str) -> str | None:
    try:
        result = subprocess.run(["xdotool", *args], capture_output=True, text=True, timeout=XDOTOOL_TIMEOUT_S, check=True)
    except (subprocess.SubprocessError, OSError) as exc:
        log.debug("xdotool %s failed: %s", args, exc)
        return None
    return result.stdout


def _x11_list() -> list[WindowInfo]:
    out = _xdotool("search", "--onlyvisible", "--name", ".")
    found = []
    for line in (out or "").split():
        if not line.isdigit():
            continue
        title = (_xdotool("getwindowname", line) or "").strip()
        rect = _x11_rect(int(line))
        if title and not title.startswith(OWN_TITLES) and rect and rect.width >= MIN_WINDOW_PX and rect.height >= MIN_WINDOW_PX:
            found.append(WindowInfo(int(line), title))
    return found


def parse_geometry(shell_output: str) -> Rect | None:
    values = dict(line.split("=", 1) for line in shell_output.splitlines() if "=" in line)
    try:
        return Rect(int(values["X"]), int(values["Y"]), int(values["WIDTH"]), int(values["HEIGHT"]))
    except (KeyError, ValueError):
        return None


def _x11_rect(handle: int) -> Rect | None:
    out = _xdotool("getwindowgeometry", "--shell", str(handle))
    return parse_geometry(out) if out else None


# --- public API --------------------------------------------------------------------------
def list_windows() -> list[WindowInfo]:
    if sys.platform == "win32":
        return _win_list()
    if supported():
        return _x11_list()
    return []


def window_rect(handle: int) -> Rect | None:
    """Client area in physical pixels, or None if the window is gone or minimised."""
    if sys.platform == "win32":
        return _win_rect(handle)
    return _x11_rect(handle)


def find_by_title(title: str) -> WindowInfo | None:
    """Reconnect to a remembered window: exact title first, then a prefix match."""
    if not title:
        return None
    windows = list_windows()
    exact = next((w for w in windows if w.title == title), None)
    return exact or next((w for w in windows if w.title.startswith(title[:24])), None)


# --- window content capture (Windows) -----------------------------------------------------
_PW_CLIENTONLY_FULLCONTENT = 0x1 | 0x2  # PW_CLIENTONLY | PW_RENDERFULLCONTENT (Win 8.1+)
_GA_ROOT = 2
MIN_CONTENT_STD = 2.0  # an all-black/blank capture means the API couldn't read the GPU surface


def capture_window(handle: int):
    """Grab a window's client area even when other windows cover it (Windows only).

    Uses PrintWindow with PW_RENDERFULLCONTENT, which works for most DirectX /
    OpenGL / Vulkan games and emulators. Returns None when unsupported or blank,
    so the caller can fall back to grabbing the visible screen.
    """
    if sys.platform != "win32":
        return None
    import numpy as np
    from PIL import Image

    ctypes, wintypes, user32, _ = _win32()
    gdi32 = ctypes.windll.gdi32
    rect = wintypes.RECT()
    if not user32.GetClientRect(handle, ctypes.byref(rect)) or rect.right < 8 or rect.bottom < 8:
        return None
    width, height = rect.right, rect.bottom
    window_dc = user32.GetDC(handle)
    memory_dc = gdi32.CreateCompatibleDC(window_dc)
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    try:
        gdi32.SelectObject(memory_dc, bitmap)
        if not user32.PrintWindow(handle, memory_dc, _PW_CLIENTONLY_FULLCONTENT):
            return None
        header = _bitmap_header(ctypes, wintypes, width, height)
        buffer = ctypes.create_string_buffer(width * height * 4)
        if not gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer, ctypes.byref(header), 0):
            return None
        image = Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1).convert("RGB")
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(handle, window_dc)
    if float(np.asarray(image.resize((64, 36))).std()) < MIN_CONTENT_STD:
        return None
    return image


def _bitmap_header(ctypes, wintypes, width: int, height: int):
    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
        ]

    # negative height = top-down rows
    return BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)


def window_under_cursor() -> int | None:
    """Top-level window under the mouse (Windows); None where we can't tell cheaply."""
    if sys.platform != "win32":
        return None
    ctypes, wintypes, user32, _ = _win32()
    point = wintypes.POINT()
    if not user32.GetCursorPos(ctypes.byref(point)):
        return None
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    child = user32.WindowFromPoint(point)
    if not child:
        return None
    user32.GetAncestor.restype = wintypes.HWND
    return int(user32.GetAncestor(child, _GA_ROOT) or 0) or None
