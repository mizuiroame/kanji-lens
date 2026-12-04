"""User settings persisted as JSON next to the user database."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path

from . import paths

log = logging.getLogger(__name__)

RETENTION_RANGE = (0.7, 0.97)
PANEL_WIDTH_RANGE = (280, 900)
PORT_RANGE = (1024, 65535)
PANEL_LAYOUTS = ("beside", "arrange")  # docked at the game's side / the screen shared out with it
PANEL_SIDES = ("auto", "left", "right")
MAX_NEW_PER_DAY = 100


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
    use_gpu: bool = True  # read text on an NVIDIA GPU when there is one; False = always the CPU
    preload_reader: bool = True  # load the text reader when the app opens; False = when it is first needed
    font_size: int = 26  # of the reader; the other blocks are in proportion
    text_percent: dict[str, int] = field(default_factory=dict)  # per block, see MainWindow.BLOCKS; missing = 100
    show_jlpt_colors: bool = True
    show_furigana: bool = True
    always_on_top: bool = False
    # Live mode: watch a screen area continuously and show furigana in an overlay.
    live_region: Region | None = None  # logical pixels relative to the screen's top-left
    live_screen: str = ""  # QScreen name the region belongs to
    live_interval_ms: int = 350
    overlay_pos: tuple[int, int] | None = None  # global logical position of the overlay
    overlay_font_size: int = 24
    live_hotkey: str = "<ctrl>+<alt>+l"
    # Hover mode: read text in place on a game window and explain what the mouse is over.
    hover_window_title: str = ""
    hover_hotkey: str = "<ctrl>+<alt>+h"
    known_hotkey: str = "<ctrl>+<alt>+k"
    unknown_hotkey: str = "<ctrl>+<alt>+u"
    # Spaced repetition of the words marked to learn.
    study_hotkey: str = "<ctrl>+<alt>+s"
    study_include_known: bool = False
    study_new_per_day: int = 10
    study_retention: float = 0.9  # wanted probability of remembering; higher = more reviews
    anki_auto_send: bool = True  # a word added to Study goes to Anki too, when it is open with AnkiConnect
    game_voice: bool = True  # while hover is on, the sound played is kept in memory for the voice of a word added
    # The lines read, sent to texthooker pages and Yomitan over a websocket (only this computer can connect).
    websocket: bool = False
    websocket_port: int = 6677  # where texthooker-ui looks first, as for Textractor
    speech_voice: str = ""  # the Windows voice that says the words (its id); empty: the first Japanese one
    # The game panel: a card for each line of the game.
    panel_follow: bool = True  # a card for each new line; False = only when Translate is pressed
    panel_width: int = 420  # logical pixels
    translate_hotkey: str = "<ctrl>+<alt>+t"
    report_hotkey: str = "<ctrl>+<alt>+r"  # report what the hover shows: a wrong reading or translation
    panel_layout: str = "beside"
    panel_side: str = "auto"
    # Once a day, ask GitHub whether there is a newer version (nothing is sent but the request itself).
    check_updates: bool = True
    last_update_check: str = ""  # ISO date of the last check that got an answer
    welcome_shown: bool = False  # the first-start tour

    def with_changes(self, **changes) -> "Settings":
        return replace(self, **changes)


def changed_fields(old: Settings, new: Settings) -> dict[str, object]:
    """The fields whose value differs, with the new value."""
    return {f.name: getattr(new, f.name) for f in fields(Settings) if getattr(old, f.name) != getattr(new, f.name)}


def _settings_path() -> Path:
    return paths.data_dir() / "settings.json"


def _valid_percents(raw: object) -> dict[str, int]:
    """Drop what isn't a number: one bad size must not reset every other setting."""
    items = raw.items() if isinstance(raw, dict) else ()
    return {str(k): int(v) for k, v in items if isinstance(v, (int, float)) and not isinstance(v, bool)}


def _valid_number(raw: object, low: float, high: float, default: float) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not low <= raw <= high:
        return default
    return raw


def _from_dict(raw: dict) -> Settings:
    known = {f.name for f in fields(Settings)}
    data = {k: v for k, v in raw.items() if k in known}
    switches = {f.name for f in fields(Settings) if isinstance(getattr(Settings, f.name, None), bool)}
    data = {k: v for k, v in data.items() if k not in switches or isinstance(v, bool)}  # "false" is not False
    for key in ("fixed_region", "live_region"):
        if isinstance(data.get(key), dict):
            data[key] = Region(**data[key])
    if data.get("overlay_pos") is not None:
        data["overlay_pos"] = tuple(int(v) for v in data["overlay_pos"])
    if "text_percent" in data:
        data["text_percent"] = _valid_percents(data["text_percent"])
    if "study_retention" in data:
        data["study_retention"] = float(_valid_number(data["study_retention"], *RETENTION_RANGE, Settings.study_retention))
    if "study_new_per_day" in data:
        data["study_new_per_day"] = int(_valid_number(data["study_new_per_day"], 0, MAX_NEW_PER_DAY, Settings.study_new_per_day))
    if "websocket_port" in data:
        data["websocket_port"] = int(_valid_number(data["websocket_port"], *PORT_RANGE, Settings.websocket_port))
    if "panel_width" in data:
        data["panel_width"] = int(_valid_number(data["panel_width"], *PANEL_WIDTH_RANGE, Settings.panel_width))
    if data.get("panel_layout") not in PANEL_LAYOUTS:
        data.pop("panel_layout", None)
    if data.get("panel_side") not in PANEL_SIDES:
        data.pop("panel_side", None)
    if "screenshot_dirs" in data:
        data["screenshot_dirs"] = tuple(str(d) for d in data["screenshot_dirs"])
    return Settings(**data)


def load(path: Path | None = None) -> Settings:
    path = path or _settings_path()
    if not path.exists():
        return Settings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw.setdefault("welcome_shown", True)  # from a version before the tour: they know their way
        return _from_dict(raw)
    except (OSError, ValueError, TypeError) as exc:
        log.warning("ignoring unreadable settings file %s: %s", path, exc)
        return Settings()


def save(settings: Settings, path: Path | None = None) -> None:
    path = path or _settings_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
