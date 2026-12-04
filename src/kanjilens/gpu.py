"""The graphics cards of this computer, as DirectML sees them (DXGI's adapters, in the same order).

DirectML takes the first adapter unless told otherwise, and on a laptop with two graphics cards that is often
the one built into the processor: the most dedicated video memory picks the real one (an RTX, a Radeon)."""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes
from dataclasses import dataclass
from functools import cache

log = logging.getLogger(__name__)

SOFTWARE = 0x2  # DXGI_ADAPTER_FLAG_SOFTWARE: Microsoft's Basic Render Driver
_ENUM_ADAPTERS1, _GET_DESC1, _RELEASE = 12, 10, 2  # vtable slots of IDXGIFactory1 / IDXGIAdapter1 / IUnknown
MB = 1024 * 1024


@dataclass(frozen=True)
class Adapter:
    index: int  # DirectML's device_id
    name: str
    video_mb: int  # dedicated video memory
    software: bool = False


class _Guid(ctypes.Structure):
    _fields_ = [("data1", wintypes.DWORD), ("data2", wintypes.WORD), ("data3", wintypes.WORD),
                ("data4", ctypes.c_ubyte * 8)]


class _Desc1(ctypes.Structure):
    _fields_ = [("description", wintypes.WCHAR * 128), ("vendor", wintypes.UINT), ("device", wintypes.UINT),
                ("subsys", wintypes.UINT), ("revision", wintypes.UINT), ("video", ctypes.c_size_t),
                ("system", ctypes.c_size_t), ("shared", ctypes.c_size_t), ("luid_low", wintypes.DWORD),
                ("luid_high", wintypes.LONG), ("flags", wintypes.UINT)]


_IID_FACTORY1 = _Guid(0x770AAE78, 0xF26F, 0x4DBA, (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87))


def _method(obj: ctypes.c_void_p, slot: int, restype, *argtypes):
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[slot])


def _release(obj: ctypes.c_void_p) -> None:
    _method(obj, _RELEASE, wintypes.ULONG)(obj)


def _dxgi_adapters() -> list[Adapter]:
    factory = ctypes.c_void_p()
    if ctypes.windll.dxgi.CreateDXGIFactory1(ctypes.byref(_IID_FACTORY1), ctypes.byref(factory)) != 0:
        return []
    found: list[Adapter] = []
    try:
        enum = _method(factory, _ENUM_ADAPTERS1, ctypes.c_long, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p))
        index = 0
        while True:
            adapter = ctypes.c_void_p()
            if enum(factory, index, ctypes.byref(adapter)) != 0:  # DXGI_ERROR_NOT_FOUND after the last one
                break
            try:
                desc = _Desc1()
                if _method(adapter, _GET_DESC1, ctypes.c_long, ctypes.POINTER(_Desc1))(adapter, ctypes.byref(desc)) == 0:
                    found.append(Adapter(index, desc.description.strip(), desc.video // MB, bool(desc.flags & SOFTWARE)))
            finally:
                _release(adapter)
            index += 1
    finally:
        _release(factory)
    return found


@cache
def adapters() -> tuple[Adapter, ...]:
    """Asked once: cards don't come and go while KanjiLens runs. Empty where DXGI isn't (tests on Linux)."""
    if sys.platform != "win32":
        return ()
    try:
        return tuple(_dxgi_adapters())
    except (OSError, AttributeError, ValueError):
        log.warning("could not list the graphics cards", exc_info=True)
        return ()


def best(found: tuple[Adapter, ...] | None = None) -> Adapter | None:
    """The card with the most video memory of its own; None with only a software one, or none."""
    real = [a for a in (adapters() if found is None else found) if not a.software]
    return max(real, key=lambda a: (a.video_mb, -a.index)) if real else None


def card_name() -> str:
    """What DirectML runs on, for people."""
    card = best()
    return card.name if card is not None else "the graphics card"


def nvidia_name() -> str:
    """The card CUDA runs on (the translator): NVIDIA's only. With two NVIDIA cards, a guess: the larger."""
    cards = [a for a in adapters() if a.name.upper().startswith("NVIDIA")]
    return max(cards, key=lambda a: a.video_mb).name if cards else "the NVIDIA card"
