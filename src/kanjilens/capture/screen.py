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

