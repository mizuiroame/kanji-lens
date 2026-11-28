"""Platform-aware locations for app data (dictionary) and user data (known words)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "kanjilens"
ENV_OVERRIDE = "KANJILENS_HOME"


def data_dir() -> Path:
    """Directory holding the dictionary database and user stores.

    Honors ``KANJILENS_HOME`` so tests and portable installs can relocate it.
    """
    override = os.environ.get(ENV_OVERRIDE)
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_NAME
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = (Path(xdg) if xdg else Path.home() / ".local" / "share") / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def dictionary_db() -> Path:
    return data_dir() / "dictionary.sqlite"


def user_db() -> Path:
    return data_dir() / "user.sqlite"


def downloads_dir() -> Path:
    path = data_dir() / "downloads"
    path.mkdir(parents=True, exist_ok=True)
    return path
