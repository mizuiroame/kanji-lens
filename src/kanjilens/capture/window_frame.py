"""The game's window as a whole (not only its content): where its frame is, what state it is in, moving it.

Windows: Win32 via ctypes. Linux X11: xdotool, as in capture.windows; there a window is only ever "normal".
Calls that change the game's window are asynchronous: a game that hangs must not freeze KanjiLens."""

from __future__ import annotations

import logging
import sys
from functools import lru_cache

from . import windows
from .windows import Rect

log = logging.getLogger(__name__)

GONE, MINIMIZED, MAXIMIZED, FULLSCREEN, EXCLUSIVE, NORMAL = "gone", "minimized", "maximized", "fullscreen", "exclusive", "normal"

_DWMWA_EXTENDED_FRAME_BOUNDS = 9  # the frame as drawn, without the invisible resize borders
_GWL_STYLE = -16
_GWL_EXSTYLE = -20
_WS_CAPTION = 0x00C00000
_WS_THICKFRAME = 0x00040000
_WS_EX_NOACTIVATE = 0x08000000
_SW_MAXIMIZE = 3
_SW_RESTORE = 9
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_ASYNCWINDOWPOS = 0x4000
_MONITOR_DEFAULTTONEAREST = 2
_QUNS_RUNNING_D3D_FULL_SCREEN = 3


@lru_cache(maxsize=1)
def _api():
    """Our own handles, with the types of every function used (64-bit handles must not be cut to int)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")
    shell32 = ctypes.WinDLL("shell32")
    hwnd, rect_p = wintypes.HWND, ctypes.POINTER(wintypes.RECT)
    for name, restype, argtypes in (
        ("IsWindow", wintypes.BOOL, (hwnd,)),
        ("IsIconic", wintypes.BOOL, (hwnd,)),
        ("IsZoomed", wintypes.BOOL, (hwnd,)),
        ("GetWindowRect", wintypes.BOOL, (hwnd, rect_p)),
        ("GetWindowLongW", wintypes.LONG, (hwnd, ctypes.c_int)),
        ("GetWindowTextLengthW", ctypes.c_int, (hwnd,)),
        ("GetWindowTextW", ctypes.c_int, (hwnd, wintypes.LPWSTR, ctypes.c_int)),
        ("SetWindowLongW", wintypes.LONG, (hwnd, ctypes.c_int, wintypes.LONG)),
        ("GetForegroundWindow", hwnd, ()),
        ("MonitorFromWindow", wintypes.HMONITOR, (hwnd, wintypes.DWORD)),
        ("GetMonitorInfoW", wintypes.BOOL, (wintypes.HMONITOR, ctypes.c_void_p)),
        ("ShowWindowAsync", wintypes.BOOL, (hwnd, ctypes.c_int)),
        ("SetWindowPos", wintypes.BOOL, (hwnd, hwnd, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)),
    ):
        function = getattr(user32, name)
        function.restype, function.argtypes = restype, argtypes
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
    dwmapi.DwmGetWindowAttribute.argtypes = (hwnd, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)

    class MonitorInfo(ctypes.Structure):
        _fields_ = (("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD))

    return ctypes, wintypes, user32, dwmapi, shell32, MonitorInfo


def _rect(r) -> Rect:
    return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)


def _window_rect(handle: int) -> Rect | None:
    ctypes, wintypes, user32, *_ = _api()
    r = wintypes.RECT()
    return _rect(r) if user32.GetWindowRect(handle, ctypes.byref(r)) else None


def frame(handle: int) -> Rect | None:
    """The visible frame, title bar included, in physical pixels; None if it is gone or minimised."""
    if sys.platform != "win32":
        return windows.window_rect(handle)
    ctypes, wintypes, user32, dwmapi, *_ = _api()
    if not user32.IsWindow(handle) or user32.IsIconic(handle):
        return None
    r = wintypes.RECT()
    if dwmapi.DwmGetWindowAttribute(handle, _DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) == 0:
        return _rect(r)
    return _window_rect(handle)


def _monitor(handle: int) -> Rect | None:
    ctypes, _, user32, _, _, monitor_info = _api()
    info = monitor_info()
    info.cbSize = ctypes.sizeof(info)
    monitor = user32.MonitorFromWindow(handle, _MONITOR_DEFAULTTONEAREST)
    return _rect(info.rcMonitor) if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)) else None


def is_foreground(handle: int) -> bool:
    if sys.platform != "win32":
        return True
    return _api()[2].GetForegroundWindow() == handle


def _exclusive(handle: int) -> bool:
    """What Windows says while a Direct3D game fills the screen in front; also games in borderless mode
    with fullscreen optimisations, so the panel only says "seems"."""
    ctypes, _, _, _, shell32, _ = _api()
    state = ctypes.c_int()
    try:
        ok = shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0
    except (AttributeError, OSError):
        return False
    return ok and state.value == _QUNS_RUNNING_D3D_FULL_SCREEN and is_foreground(handle)


def state(handle: int, seen: Rect | None = None) -> str:
    """``seen``: the frame, when the caller has just read it."""
    if sys.platform != "win32":
        return NORMAL if windows.window_rect(handle) is not None else GONE
    user32 = _api()[2]
    if not user32.IsWindow(handle):
        return GONE
    if user32.IsIconic(handle):
        return MINIMIZED
    if _exclusive(handle):
        return EXCLUSIVE
    if user32.IsZoomed(handle):
        return MAXIMIZED
    style = user32.GetWindowLongW(handle, _GWL_STYLE)
    if style & _WS_CAPTION != _WS_CAPTION and (seen or frame(handle)) == _monitor(handle):
        return FULLSCREEN  # borderless, the size of the screen
    return NORMAL


def title(handle: int) -> str:
    if sys.platform != "win32":
        return ""
    ctypes, _, user32, *_ = _api()
    length = user32.GetWindowTextLengthW(handle)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(handle, buffer, length + 1)
    return buffer.value


def resizable(handle: int) -> bool:
    if sys.platform != "win32":
        return True
    return bool(_api()[2].GetWindowLongW(handle, _GWL_STYLE) & _WS_THICKFRAME)


def move(handle: int, target: Rect) -> bool:
    """Put the visible frame there. False if it can't now: a maximised window is restored instead,
    and its borders are only known once it is (the game does it on its own time): move it again then."""
    if sys.platform != "win32":
        return _x11_move(handle, target)
    user32 = _api()[2]
    if user32.IsZoomed(handle):
        user32.ShowWindowAsync(handle, _SW_RESTORE)
        return False
    outer, visible = _window_rect(handle), frame(handle)
    if outer is None or visible is None:
        return False
    left, top = visible.x - outer.x, visible.y - outer.y  # the invisible borders
    right = (outer.x + outer.width) - (visible.x + visible.width)
    bottom = (outer.y + outer.height) - (visible.y + visible.height)
    return bool(user32.SetWindowPos(handle, None, target.x - left, target.y - top, target.width + left + right,
                                    target.height + top + bottom, _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_ASYNCWINDOWPOS))


def maximize(handle: int) -> None:
    if sys.platform == "win32":
        _api()[2].ShowWindowAsync(handle, _SW_MAXIMIZE)


def _x11_move(handle: int, target: Rect) -> bool:
    moved = windows._xdotool("windowmove", str(handle), str(target.x), str(target.y))
    sized = windows._xdotool("windowsize", str(handle), str(target.width), str(target.height))
    return moved is not None and sized is not None


def set_no_activate(win_id: int, enabled: bool) -> None:
    """A window clicked without taking the keyboard from the game (Windows only)."""
    if sys.platform != "win32":
        return
    user32 = _api()[2]
    style = user32.GetWindowLongW(win_id, _GWL_EXSTYLE)
    wanted = style | _WS_EX_NOACTIVATE if enabled else style & ~_WS_EX_NOACTIVATE
    if wanted != style:
        user32.SetWindowLongW(win_id, _GWL_EXSTYLE, wanted)
