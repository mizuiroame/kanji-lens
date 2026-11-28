"""User settings persisted as JSON next to the user database."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from . import paths

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Region:
    x: int
    y: int
    width: int
    height: int

    def is_valid(self) -> bool:
        return self.width > 4 and self.height > 4


@dataclass(frozen=True)
class Settings:
    screenshot_dirs: tuple[str, ...] = ()  # empty -> auto-detect Steam screenshot folders
    watch_screenshots: bool = True
    fixed_region: Region | None = None  # OCR this region of every new screenshot
    use_fixed_region: bool = False
    hotkey: str = "<ctrl>+<alt>+j"
    font_size: int = 26
    show_jlpt_colors: bool = True
    show_furigana: bool = True
    always_on_top: bool = False

    def with_changes(self, **changes) -> "Settings":
        return replace(self, **changes)


def _settings_path() -> Path:
    return paths.data_dir() / "settings.json"


def _from_dict(raw: dict) -> Settings:
    known = {f.name for f in fields(Settings)}
    data = {k: v for k, v in raw.items() if k in known}
    if isinstance(data.get("fixed_region"), dict):
        data["fixed_region"] = Region(**data["fixed_region"])
    if "screenshot_dirs" in data:
        data["screenshot_dirs"] = tuple(str(d) for d in data["screenshot_dirs"])
    return Settings(**data)


def load(path: Path | None = None) -> Settings:
    path = path or _settings_path()
    if not path.exists():
        return Settings()
    try:
        return _from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError) as exc:
        log.warning("ignoring unreadable settings file %s: %s", path, exc)
        return Settings()


def save(settings: Settings, path: Path | None = None) -> None:
    path = path or _settings_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
