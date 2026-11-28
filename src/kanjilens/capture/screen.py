"""Full-screen grab. Qt works on Windows/X11; Wayland needs a compositor tool."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

log = logging.getLogger(__name__)

CAPTURE_TIMEOUT_S = 6

# (executable, argv builder) tried in order on Wayland sessions.
_WAYLAND_TOOLS: list[tuple[str, list[str]]] = [
    ("spectacle", ["spectacle", "--background", "--nonotify", "--fullscreen", "--output", "{out}"]),  # KDE / SteamOS
    ("grim", ["grim", "{out}"]),  # wlroots compositors
    ("gnome-screenshot", ["gnome-screenshot", "--file={out}"]),
]


class CaptureError(RuntimeError):
    pass


def is_wayland() -> bool:
    return sys.platform.startswith("linux") and bool(os.environ.get("WAYLAND_DISPLAY"))


def available_wayland_tool() -> str | None:
    for exe, _ in _WAYLAND_TOOLS:
        if shutil.which(exe):
            return exe
    return None


def grab_with_tool() -> Image.Image:
    """Screenshot through an external tool (Wayland). Raises CaptureError."""
    for exe, argv in _WAYLAND_TOOLS:
        if not shutil.which(exe):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "shot.png"
            cmd = [arg.replace("{out}", str(out)) for arg in argv]
            try:
                subprocess.run(cmd, check=True, timeout=CAPTURE_TIMEOUT_S, capture_output=True)
            except (subprocess.SubprocessError, OSError) as exc:
                log.warning("%s failed: %s", exe, exc)
                continue
            if out.exists():
                with Image.open(out) as img:
                    return img.copy()
    raise CaptureError(
        "No screenshot tool worked on this Wayland session. Install spectacle or grim, "
        "or use Steam screenshots (they are picked up automatically)."
    )


def grab_with_qt(screen) -> Image.Image:
    """Grab a QScreen. Imported lazily so non-GUI code doesn't need Qt."""
    from PySide6.QtCore import QBuffer, QIODevice

    pixmap = screen.grabWindow(0)
    if pixmap.isNull():
        raise CaptureError("screen grab returned nothing")
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buffer, "PNG")
    from io import BytesIO

    with Image.open(BytesIO(bytes(buffer.data()))) as img:
        return img.copy()



def grab_region_qt(screen, region) -> Image.Image:
    """Grab ``region`` (logical px relative to ``screen``'s top-left). Main thread only."""
    pixmap = screen.grabWindow(0, region.x, region.y, region.width, region.height)
    if pixmap.isNull():
        raise CaptureError("region grab returned nothing")
    from PySide6.QtGui import QImage

    image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    data = bytes(image.constBits())[: image.sizeInBytes()]
    return Image.frombuffer("RGBA", (image.width(), image.height()), data, "raw", "RGBA", image.bytesPerLine(), 1).convert("RGB")


def image_region_to_logical(region, image_width: int, screen_width: int):
    """Map a box drawn on a full-screen grab (device px) to logical screen px (HiDPI)."""
    from ..config import Region

    scale = image_width / screen_width if screen_width else 1.0
    return Region(
        round(region.x / scale),
        round(region.y / scale),
        max(1, round(region.width / scale)),
        max(1, round(region.height / scale)),
    )


# SetWindowDisplayAffinity flag (Windows 10 2004+): window stays visible on the
# monitor but is left out of screen captures, so the overlay never OCRs itself.
_WDA_EXCLUDEFROMCAPTURE = 0x11


def exclude_from_capture(win_id: int) -> bool:
    """Best effort; returns False on non-Windows or old Windows builds."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(int(win_id), _WDA_EXCLUDEFROMCAPTURE))
    except (AttributeError, OSError) as exc:
        log.info("capture exclusion unavailable: %s", exc)
        return False
