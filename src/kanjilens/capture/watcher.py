"""Poll folders for newly written screenshots (no inotify dependency, works everywhere)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Iterable

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
# Steam writes screenshots in two steps; wait until the file stops changing.
SETTLE_SECONDS = 0.6


class ScreenshotWatcher:
    """Call :meth:`poll` periodically; it returns images created since the last poll."""

    def __init__(self, folders: Iterable[Path], since: float | None = None, settle: float = SETTLE_SECONDS) -> None:
        self._folders = [Path(f) for f in folders]
        self._since = time.time() if since is None else since
        self._settle = settle
        self._seen: set[Path] = set()

    @property
    def folders(self) -> tuple[Path, ...]:
        return tuple(self._folders)

    def _candidates(self) -> Iterable[Path]:
        for folder in self._folders:
            yield from self._scan(folder)

    def _scan(self, folder: Path) -> Iterable[Path]:
        """Walk folders, but only list files in ones modified since we started.

        A directory's mtime changes when a file is added to it, so the years of
        old screenshots in untouched game folders are never listed again.
        """
        try:
            entries = list(os.scandir(folder))
            changed = folder.stat().st_mtime > self._since
        except OSError:
            return
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name != "thumbnails":
                        yield from self._scan(Path(entry.path))
                elif changed and Path(entry.name).suffix.lower() in IMAGE_SUFFIXES:
                    yield Path(entry.path)
            except OSError:
                continue

    def poll(self, now: float | None = None) -> list[Path]:
        now = time.time() if now is None else now
        fresh: list[tuple[float, Path]] = []
        for path in self._candidates():
            if path in self._seen:
                continue
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime <= self._since:
                continue
            if now - mtime < self._settle:
                continue  # still being written; pick it up next poll
            self._seen.add(path)
            fresh.append((mtime, path))
        return [p for _, p in sorted(fresh)]
