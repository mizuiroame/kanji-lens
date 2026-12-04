"""A report of something KanjiLens read or translated wrong, as a GitHub issue the user fills in and sends.

The issue opens in the browser already written; the picture of the game can't go through a link, so the
window puts it on the clipboard (Ctrl+V in the issue attaches it). Everything is kept in a folder too.
Nothing is sent by KanjiLens itself: the user sees it all and sends it with their own GitHub account."""

from __future__ import annotations

import platform
import re
from datetime import datetime
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlencode

from PIL import Image

from . import __version__
from .updates import REPO

NEW_ISSUE = f"https://github.com/{REPO}/issues/new"
MAX_URL = 7000  # browsers and GitHub refuse much longer links
TITLE_CHARS = 50
PROBLEMS = {
    "read": "The text was read wrong",
    "translation": "The translation is wrong",
    "word": "A word or its reading is wrong",
    "other": "Something else",
}
_TITLES = {"read": "Read wrong", "translation": "Translation", "word": "Word", "other": "Report"}


class Report(NamedTuple):
    problem: str  # a key of PROBLEMS
    expected: str  # what the user says it should be
    text: str  # the line as KanjiLens read it
    translation: str = ""
    word: str = ""  # the word under the mouse, with its reading
    boxes: tuple[tuple[int, int, int, int], ...] = ()  # where the lines were found, in the picture's pixels
    picture_size: tuple[int, int] | None = None
    game: str = ""  # the window's title
    devices: str = ""


def system() -> str:
    return platform.platform(terse=True)


def title(report: Report) -> str:
    one_line = " ".join(report.text.split())
    line = one_line if len(one_line) <= TITLE_CHARS else one_line[:TITLE_CHARS] + "…"
    return f"{_TITLES.get(report.problem, 'Report')}: {_safe(line)}"


def _safe(text: str) -> str:
    """No @mention from a game's text or a window's title: nobody is pinged by a report."""
    return text.replace("@", "@\u200b")


def _fenced(text: str) -> list[str]:
    """A code block the text can't close early: its fence is longer than any run of backticks in it."""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return [f"{fence}text", _safe(text), fence]


def body(report: Report, version: str = __version__, system: str = "", picture: bool = True) -> str:
    rows = [f"**What is wrong:** {PROBLEMS.get(report.problem, report.problem)}"]
    if report.expected:
        rows += ["", "### What it should say", *_fenced(report.expected)]
    rows += ["", "### What KanjiLens read", *_fenced(report.text)]
    if report.translation:
        rows += ["**Translation:**", *_fenced(report.translation)]
    if report.word:
        rows.append(f"**Word under the mouse:** {_safe(report.word)}")
    rows += ["", "### Where"]
    if report.game:
        rows.append(f"- Game window: {_safe(report.game)}")
    if report.picture_size:
        rows.append(f"- Picture: {report.picture_size[0]} × {report.picture_size[1]} px")
    if report.boxes:
        rows.append("- Lines found (x0, y0, x1, y1): " + "; ".join(", ".join(map(str, b)) for b in report.boxes))
    rows += ["", "### KanjiLens", f"- Version {version} on {system or 'an unknown system'}"]
    if report.devices:
        rows.append(f"- {report.devices}")
    if picture:
        rows += ["", "_The picture of the game is on the clipboard: press Ctrl+V here to attach it._"]
    return "\n".join(rows)


def _cut(text: str, chars: int) -> str:
    return text if len(text) <= chars else text[:chars] + "…"


def _url(report: Report, text: str) -> str:
    return f"{NEW_ISSUE}?{urlencode({'title': title(report), 'body': text})}"


def fit(report: Report, version: str = __version__, system: str = "", picture: bool = True) -> Report:
    """The report as it is sent: its texts shortened, the longest first, until the link is short enough."""
    for chars in (None, 1500, 600, 200, 60, 20):
        shown = report if chars is None else report._replace(
            text=_cut(report.text, chars), translation=_cut(report.translation, chars),
            expected=_cut(report.expected, chars * 2), word=_cut(report.word, chars),
            game=_cut(report.game, chars), boxes=report.boxes[:10])
        if len(_url(shown, body(shown, version, system, picture))) <= MAX_URL:
            return shown
    return shown


def issue_url(report: Report, version: str = __version__, system: str = "", picture: bool = True) -> str:
    """The new-issue page, filled in with the body of ``fit``."""
    return _url(report, body(fit(report, version, system, picture), version, system, picture))


def save(report: Report, picture: Image.Image | None, folder: Path, version: str = __version__,
         system: str = "") -> Path:
    """Kept for the user: report.md and, if there is one, game.png. The folder it made is returned."""
    folder.mkdir(parents=True, exist_ok=True)
    stamp, n = datetime.now().strftime("%Y-%m-%d_%H%M%S"), 1
    here = folder / stamp
    while True:  # two reports in the same second each keep their own
        try:
            here.mkdir()
            break
        except FileExistsError:
            n += 1
            here = folder / f"{stamp}-{n}"
    (here / "report.md").write_text(f"# {title(report)}\n\n{body(report, version, system, picture=False)}\n",
                                    encoding="utf-8")
    if picture is not None:
        picture.save(here / "game.png")
    return here
