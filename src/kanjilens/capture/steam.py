"""Locate Steam screenshot folders on Linux/Steam Deck and Windows."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def steam_roots(home: Path | None = None) -> list[Path]:
    home = home or Path.home()
    if sys.platform == "win32":
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Steam",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Steam",
        ]
    else:
        candidates = [
            home / ".local" / "share" / "Steam",
            home / ".steam" / "steam",
            home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",  # Flatpak Steam
        ]
    seen: list[Path] = []
    for path in candidates:
        if path.is_dir() and path.resolve() not in [p.resolve() for p in seen]:
            seen.append(path)
    return seen


def screenshot_dirs(roots: list[Path] | None = None) -> list[Path]:
    """All ``userdata/<user>/760/remote`` folders (each game has a subfolder)."""
    found: list[Path] = []
    for root in roots if roots is not None else steam_roots():
        userdata = root / "userdata"
        if not userdata.is_dir():
            continue
        for user in sorted(userdata.iterdir()):
            remote = user / "760" / "remote"
            if remote.is_dir():
                found.append(remote)
    return found
