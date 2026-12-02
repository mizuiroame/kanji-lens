"""A note on disk while the screen is arranged for a game: if KanjiLens is closed by force, the game goes back
where it was at the next start (only the same window, and only if it is still where it was put)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QRect

from . import paths

log = logging.getLogger(__name__)

TOLERANCE = 3  # pixels


class Game(Protocol):
    handle: int

    def title(self) -> str: ...
    def state(self) -> str: ...
    def frame(self) -> QRect | None: ...
    def move(self, rect: QRect) -> bool: ...
    def maximize(self) -> None: ...


def _path() -> Path:
    return paths.data_dir() / "arranged.json"


def _rect(r: QRect) -> list[int]:
    return [r.x(), r.y(), r.width(), r.height()]


def remember(game: Game, original: QRect, arranged: QRect, maximized: bool) -> None:
    data = {"handle": game.handle, "title": game.title(), "original": _rect(original),
            "arranged": _rect(arranged), "maximized": maximized}
    try:
        tmp = _path().with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(_path())
    except OSError as exc:
        log.warning("could not keep the arranged game's place: %s", exc)


def forget() -> None:
    try:
        _path().unlink(missing_ok=True)
    except OSError as exc:
        log.warning("could not remove %s: %s", _path(), exc)


def _near(a: QRect, b: QRect) -> bool:
    return all(abs(x - y) <= TOLERANCE for x, y in zip(_rect(a), _rect(b), strict=True))


def restore_left_over(open_game: Callable[[int], Game]) -> bool:
    """At start: a note left means KanjiLens didn't close the panel. True if a game was put back."""
    if not _path().exists():
        return False
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        game = open_game(int(data["handle"]))
        original, put = QRect(*data["original"]), QRect(*data["arranged"])
        maximized, title = bool(data["maximized"]), str(data["title"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.warning("ignoring %s: %s", _path(), exc)
        forget()
        return False
    forget()
    if game.state() in {"gone", "minimized"} or game.title() != title:
        return False
    frame = game.frame()
    if frame is None or not _near(frame, put):
        return False  # moved since: the user's place now
    if maximized:
        game.maximize()
    else:
        game.move(original)
    log.info("put %s back where it was before the screen was arranged", title)
    return True
