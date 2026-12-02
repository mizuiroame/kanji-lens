"""The game's window frame, with a real Win32 window standing in for the game."""

import sys

import pytest

from kanjilens.capture import window_frame
from kanjilens.capture.windows import Rect

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Win32 windows")

_WS_OVERLAPPEDWINDOW = 0x00CF0000
_WS_POPUP = 0x80000000
_SW_SHOWNOACTIVATE = 4
_SW_MINIMIZE = 6
_SW_MAXIMIZE = 3


def _pump():
    """Our test window answers like a game would, from its message queue (moves are asynchronous)."""
    import ctypes
    from ctypes import wintypes

    user32, msg = ctypes.windll.user32, wintypes.MSG()
    while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


@pytest.fixture
def make_window():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID)
    made = []

    def make(style=_WS_OVERLAPPEDWINDOW, rect=(100, 100, 640, 480)):
        hwnd = user32.CreateWindowExW(0, "STATIC", "KanjiLens test game", style, *rect, None, None, None, None)
        assert hwnd
        user32.ShowWindow(hwnd, _SW_SHOWNOACTIVATE)
        made.append(hwnd)
        return int(hwnd)

    yield make
    for hwnd in made:
        user32.DestroyWindow(hwnd)


def test_frame_state_and_moving(make_window):
    import ctypes

    handle = make_window()
    seen = window_frame.frame(handle)
    assert seen is not None and abs(seen.width - 640) <= 20 and window_frame.state(handle) == "normal"
    assert window_frame.resizable(handle)
    assert window_frame.move(handle, Rect(200, 150, 800, 500))
    _pump()
    assert window_frame.frame(handle) == Rect(200, 150, 800, 500)
    ctypes.windll.user32.ShowWindow(handle, _SW_MINIMIZE)
    assert window_frame.state(handle) == "minimized" and window_frame.frame(handle) is None


def test_a_maximised_window_is_restored_to_be_moved(make_window):
    import ctypes

    handle = make_window()
    ctypes.windll.user32.ShowWindow(handle, _SW_MAXIMIZE)
    assert window_frame.state(handle) == "maximized"
    assert not window_frame.move(handle, Rect(100, 100, 600, 400))  # restored first
    _pump()
    assert window_frame.state(handle) == "normal"
    assert window_frame.move(handle, Rect(100, 100, 600, 400))
    _pump()
    assert window_frame.frame(handle) == Rect(100, 100, 600, 400)


def test_a_borderless_window_the_size_of_the_screen_is_fullscreen(make_window):
    import ctypes

    user32 = ctypes.windll.user32
    width, height = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    handle = make_window(_WS_POPUP, (0, 0, width, height))
    assert window_frame.state(handle) == "fullscreen" and not window_frame.resizable(handle)


def test_maximize(make_window):
    handle = make_window()
    window_frame.maximize(handle)
    _pump()
    assert window_frame.state(handle) == "maximized" and window_frame.is_foreground(handle) in {True, False}


def test_a_closed_window_is_gone(make_window):
    import ctypes

    handle = make_window()
    ctypes.windll.user32.DestroyWindow(handle)
    assert window_frame.state(handle) == "gone" and window_frame.frame(handle) is None


def test_no_activate_can_be_turned_on_and_off(make_window):
    import ctypes

    handle = make_window()
    window_frame.set_no_activate(handle, True)
    assert ctypes.windll.user32.GetWindowLongW(handle, -20) & 0x08000000
    window_frame.set_no_activate(handle, False)
    assert not ctypes.windll.user32.GetWindowLongW(handle, -20) & 0x08000000


def test_title(make_window):
    assert window_frame.title(make_window()) == "KanjiLens test game"
