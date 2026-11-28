"""Download dictionary sources and build the local database (``kanjilens setup``)."""

from __future__ import annotations

import logging
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from . import paths
from .dictionary.build import build

log = logging.getLogger(__name__)

JMDICT_URL = "https://www.edrdg.org/pub/Nihongo/JMdict_e.gz"
# Pinned commit so upstream changes can't silently alter the data.
JLPT_COMMIT = "1ad66734417aca9dbcca6b2d5ee440cb13ab3ba0"
JLPT_URL = f"https://raw.githubusercontent.com/jamsinclair/open-anki-jlpt-decks/{JLPT_COMMIT}/src/n{{level}}.csv"
USER_AGENT = "kanjilens-setup/0.1"
TIMEOUT_S = 120

Downloader = Callable[[str, Path], None]


MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
CHUNK = 1 << 16


class _HttpsOnlyRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.URLError(f"refusing redirect to non-HTTPS URL: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_HttpsOnlyRedirects)


def http_download(url: str, dest: Path) -> None:
    if not url.startswith("https://"):
        raise ValueError(f"refusing non-HTTPS download: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with _opener.open(request, timeout=TIMEOUT_S) as response, open(tmp, "wb") as out:
            total = 0
            while chunk := response.read(CHUNK):
                total += len(chunk)
                if total > MAX_DOWNLOAD_BYTES:
                    raise ValueError(f"download exceeds {MAX_DOWNLOAD_BYTES} bytes: {url}")
                out.write(chunk)
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


def fetch_sources(target: Path, download: Downloader = http_download, force: bool = False) -> tuple[Path, list[Path]]:
    jmdict = target / "JMdict_e.gz"
    if force or not jmdict.exists():
        log.info("downloading JMdict (~20 MB)")
        download(JMDICT_URL, jmdict)
    csvs: list[Path] = []
    for level in range(5, 0, -1):
        dest = target / f"n{level}.csv"
        if force or not dest.exists():
            download(JLPT_URL.format(level=level), dest)
        csvs.append(dest)
    return jmdict, csvs


def run_setup(
    download: Downloader = http_download,
    force: bool = False,
    jmdict_file: Path | None = None,
    report: Callable[[str], None] = print,
) -> dict[str, int]:
    """Fetch sources (unless a local JMdict file is given) and build the database."""
    target = paths.downloads_dir()
    if jmdict_file is not None:
        if not jmdict_file.exists():
            raise FileNotFoundError(jmdict_file)
        _, csvs = fetch_sources(target, download, force)
        jmdict = jmdict_file
    else:
        jmdict, csvs = fetch_sources(target, download, force)
    report("Building dictionary database (takes about a minute)...")
    stats = build(paths.dictionary_db(), jmdict, csvs)
    report(f"Done: {stats['entries']:,} dictionary entries, {stats['jlpt']:,} JLPT words -> {paths.dictionary_db()}")
    return stats
