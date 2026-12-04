"""Is there a newer KanjiLens? Asked of GitHub's releases, at most once a day.

The model releases (``reader-1``, ``cat-translate-1``) live in the same list, so
the app's own are told apart by their tag: ``vMAJOR.MINOR.PATCH``.
"""

from __future__ import annotations

import json
import re
import urllib.request
from collections.abc import Callable
from datetime import date, datetime
from typing import NamedTuple
from urllib.parse import urlsplit

from . import __version__
from .updater import Asset

REPO = "mizuiroame/kanji-lens"
API_URL = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
PAGE_PREFIX = f"https://github.com/{REPO}/releases/"
TIMEOUT_S = 8
MAX_BYTES = 2_000_000
_TAG = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")
_SHA256 = re.compile(r"sha256:([0-9a-f]{64})")
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
MAX_ASSET_BYTES = 1024**3  # the 0.10 zip is 221 MB


class Release(NamedTuple):
    version: str  # without the v
    url: str  # its page on GitHub
    asset: Asset | None = None  # the Windows zip, when it can be installed from here


Opener = Callable[..., object]


def parse_version(tag: str) -> tuple[int, int, int] | None:
    match = _TAG.fullmatch(tag.strip()) if isinstance(tag, str) else None
    return tuple(int(n) for n in match.groups()) if match else None  # type: ignore[return-value]


def _as_release(item: object) -> tuple[tuple[int, int, int], Release] | None:
    if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
        return None
    version, url = parse_version(item.get("tag_name", "")), item.get("html_url")
    if version is None or not _is_release_page(url):
        return None
    number = ".".join(map(str, version))
    return version, Release(number, url, _asset(item.get("assets"), number))


def _asset(assets: object, version: str) -> Asset | None:
    """The release's Windows zip, only from this repository's downloads and with its SHA-256."""
    name = f"KanjiLens-{version}-windows.zip"
    for item in assets if isinstance(assets, list) else ():
        if not isinstance(item, dict) or item.get("name") != name:
            continue
        url, size, digest = item.get("browser_download_url"), item.get("size"), item.get("digest")
        match = _SHA256.fullmatch(digest) if isinstance(digest, str) else None
        if (isinstance(url, str) and url == f"{DOWNLOAD_PREFIX}v{version}/{name}" and isinstance(size, int)
                and 0 < size <= MAX_ASSET_BYTES and match):
            return Asset(name, url, size, match.group(1))
    return None


def _is_release_page(url: object) -> bool:
    if not isinstance(url, str):
        return False
    parts = urlsplit(url)
    return (parts.scheme == "https" and parts.netloc == "github.com" and url.startswith(PAGE_PREFIX)
            and ".." not in parts.path and not parts.query)


def newest(releases: object) -> Release | None:
    """The highest app version among GitHub's answer; None when it holds none."""
    if not isinstance(releases, list):
        return None
    found = [r for r in map(_as_release, releases) if r is not None]
    return max(found)[1] if found else None


def is_newer(release: Release | None, current: str = __version__) -> bool:
    mine = parse_version(current)
    return release is not None and mine is not None and parse_version(release.version) > mine


def is_due(last_check: str, now: datetime) -> bool:
    try:
        return date.fromisoformat(last_check) < now.date()
    except ValueError:
        return True


def fetch_newest(opener: Opener = urllib.request.urlopen) -> Release | None:
    """Ask GitHub (raises OSError when offline, ValueError when the answer isn't JSON)."""
    request = urllib.request.Request(API_URL, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"KanjiLens/{__version__}",
    })
    with opener(request, timeout=TIMEOUT_S) as response:
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError(f"GitHub's answer is too large (over {MAX_BYTES} bytes)")
    return newest(json.loads(body))
