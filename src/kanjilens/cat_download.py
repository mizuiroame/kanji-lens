"""Download models from KanjiLens' releases: CAT-Translate (optional, ja -> en) and the text reader.
Every file is checked (SHA-256); interrupted downloads go on where they were."""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import threading
import urllib.request
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QLockFile

from . import paths
from .setup_data import CHUNK, TIMEOUT_S, USER_AGENT, opener

log = logging.getLogger(__name__)

BASE_URL = "https://github.com/mizuiroame/kanji-lens/releases/download/cat-translate-1/"
DISK_MARGIN = 500 * 1024 * 1024
MODEL_FILE = "model.bin"
ASSEMBLED = "assembled"

Progress = Callable[[int, int], None]  # bytes done, bytes in all


class DownloadCancelled(RuntimeError):
    pass


@dataclass(frozen=True)
class RemoteFile:
    asset: str
    target: str
    size: int
    sha256: str


@dataclass(frozen=True)
class RemoteModel:
    name: str
    files: tuple[RemoteFile, ...]
    gpu_mb: int = 0  # video memory it takes, measured
    base_url: str = BASE_URL  # the release it is in
    folder: str = ""  # under models/; default: cat-translate-<name>
    marker: str = MODEL_FILE  # the file that is there once it is complete

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)

    @property
    def title(self) -> str:
        return f"CAT-Translate {self.name.upper()}"


CatModel = RemoteModel


_SHARED = (
    RemoteFile("cat.config.json", "config.json", 143, "0296a113ae4afba936af741bbd7c97ddeb966f3b8168081173565395ac4f9e4d"),
    RemoteFile("cat.vocabulary.json", "vocabulary.json", 2322401, "659e54b96bc93fd01f75e46ce2199991b8facfa871614c95d2305068f51de115"),
    RemoteFile("cat.tokenizer.model", "tokenizer.model", 1831879, "008293028e1a9d9a1038d9b63d989a2319797dfeaa03f171093a57b33a3a8277"),
)
SMALL = CatModel("1.4b", (
    *_SHARED,
    RemoteFile("cat-1.4b.model.bin", MODEL_FILE, 1410361135, "ecb8c895d9210f8a6a5da01b6e4f7db8b7e59f17c74b84bff5fb64486ce34a30"),
), gpu_mb=1800)
# In two parts: GitHub allows 2 GB a file.
LARGE = CatModel("3.3b", (
    *_SHARED,
    RemoteFile("cat-3.3b.model.bin.part0", MODEL_FILE, 1680114991, "0ae7c60e5b5ec1f5cb060b177b543f46cd648aa54964c199958bb0efd6bfebe9"),
    RemoteFile("cat-3.3b.model.bin.part1", MODEL_FILE, 1680114992, "1730b8287f11318f5304e274d76509848b7f2839b36afc320af39b15a7b14973"),
), gpu_mb=4400)
MODELS = (LARGE, SMALL)  # the best first


def models_dir() -> Path:
    return paths.data_dir() / "models"


def model_dir(model: RemoteModel) -> Path:
    return models_dir() / (model.folder or f"cat-translate-{model.name}")


def is_installed(model: RemoteModel) -> bool:
    return (model_dir(model) / model.marker).exists()  # the folder only gets its name once it is complete


def installed() -> CatModel | None:
    return next((m for m in MODELS if is_installed(m)), None)


@contextmanager
def download_lock():
    """One download at a time, also across windows and the command line."""
    models_dir().mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(models_dir() / "download.lock"))
    lock.setStaleLockTime(0)  # a long download isn't a stale one; a dead program's still is
    if not lock.tryLock(0):
        raise OSError("It is already being downloaded by another window")
    try:
        yield
    finally:
        lock.unlock()


def install(model: CatModel, progress: Progress = lambda done, total: None,
            cancel: threading.Event | None = None) -> None:
    if is_installed(model):
        if _staging(model).exists():  # its parts, left by a cut just after installing it
            shutil.rmtree(_staging(model), ignore_errors=True)
        return
    with download_lock():
        _install(model, progress, cancel or threading.Event())


def _staging(model: RemoteModel) -> Path:
    return model_dir(model).with_name(model_dir(model).name + ".part")


def _install(model: CatModel, progress: Progress, cancel: threading.Event) -> None:
    staging = _staging(model)
    staging.mkdir(exist_ok=True)
    shutil.rmtree(staging / ASSEMBLED, ignore_errors=True)  # half done by an earlier try: it takes space
    _check_space(model, staging)
    done = 0
    for remote in model.files:
        start = done
        fetch(model.base_url + remote.asset, staging / remote.asset, remote,
               lambda got: progress(start + got, model.size), cancel)
        done += remote.size
    assembled = _assemble(model, staging)
    shutil.rmtree(model_dir(model), ignore_errors=True)
    assembled.rename(model_dir(model))
    shutil.rmtree(staging, ignore_errors=True)
    log.info("%s installed", model.title)


def _check_space(model: CatModel, staging: Path) -> None:
    have = sum(f.stat().st_size for f in staging.iterdir() if f.is_file())
    # A file in several parts is joined into a copy; the parts go only once it is whole.
    single = [r for r in model.files if sum(f.target == r.target for f in model.files) == 1]
    copied = sum(r.size for r in model.files if r not in single)
    if not _can_link(staging):
        copied += sum(r.size for r in single)  # no hard links on this disk: those are copied too
    need = model.size - have + copied + DISK_MARGIN
    free = shutil.disk_usage(staging).free
    if free < need:
        raise OSError(f"Not enough disk space: {need / 1e9:.1f} GB needed, {free / 1e9:.1f} GB free")


def _hash_of(path: Path, cancel: threading.Event) -> "hashlib._Hash":
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        while chunk := source.read(1 << 20):
            _check(cancel)
            digest.update(chunk)
    return digest


def _check(cancel: threading.Event) -> None:
    if cancel.is_set():
        raise DownloadCancelled("The download was stopped; it goes on from there next time")


def fetch(url: str, dest: Path, remote: RemoteFile, progress: Callable[[int], None], cancel: threading.Event) -> None:
    """Download one file to ``dest``, going on from what is there, and check it."""
    if dest.exists() and dest.stat().st_size > remote.size:
        dest.unlink()
    have = dest.stat().st_size if dest.exists() else 0
    digest = _hash_of(dest, cancel) if have else hashlib.sha256()
    progress(have)
    if have < remote.size:
        digest = _download(url, dest, remote, have, digest, progress, cancel)
    if digest.hexdigest() != remote.sha256:
        dest.unlink()
        raise OSError(f"{remote.asset} arrived damaged; try again")


def _download(url: str, dest: Path, remote: RemoteFile, have: int, digest, progress: Callable[[int], None], cancel: threading.Event):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **({"Range": f"bytes={have}-"} if have else {})})
    with opener.open(request, timeout=TIMEOUT_S) as response:
        if have and response.status != 206:  # the server starts again from the beginning
            have, digest = 0, hashlib.sha256()
        with open(dest, "ab" if have else "wb") as out:
            while chunk := response.read(CHUNK):
                _check(cancel)
                have += len(chunk)
                if have > remote.size:
                    raise OSError(f"{remote.asset} is bigger than expected")
                out.write(chunk)
                digest.update(chunk)
                progress(have)
    if have < remote.size:
        raise OSError("The connection was cut; try again to go on from there")
    return digest


def _assemble(model: CatModel, staging: Path) -> Path:
    """The model's files under their names, in a folder of their own. The downloaded parts are not touched,
    so if this is cut short it is simply done again next time, without downloading anything."""
    assembled = staging / ASSEMBLED
    shutil.rmtree(assembled, ignore_errors=True)
    assembled.mkdir()
    parts: dict[str, list[RemoteFile]] = {}
    for remote in model.files:
        parts.setdefault(remote.target, []).append(remote)
    for target, remotes in parts.items():
        if len(remotes) == 1:
            _link_or_copy(staging / remotes[0].asset, assembled / target)
            continue
        joining = assembled / (target + ".joining")
        with open(joining, "wb") as out:
            for remote in remotes:
                with open(staging / remote.asset, "rb") as source:
                    shutil.copyfileobj(source, out, 1 << 20)
        joining.replace(assembled / target)
    return assembled


def _can_link(folder: Path) -> bool:
    probe, link = folder / ".link-probe", folder / ".link-probe-2"
    try:
        probe.write_bytes(b"")
        os.link(probe, link)
        return True
    except OSError:
        return False
    finally:
        link.unlink(missing_ok=True)
        probe.unlink(missing_ok=True)


def _link_or_copy(source: Path, dest: Path) -> None:
    try:
        os.link(source, dest)  # instant, and no more disk space
    except OSError:
        shutil.copyfile(source, dest)
