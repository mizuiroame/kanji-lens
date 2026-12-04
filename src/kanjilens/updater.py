"""Install a new KanjiLens: the release's Windows zip from GitHub, checked against its SHA-256, unpacked beside
the installed folder, and swapped in by a small PowerShell script once KanjiLens has closed (an exe that runs
can't be replaced). The old folder comes back if the swap fails. Words, settings and models live in AppData:
they are not touched.

Only for the exe; run from source, the release page is opened instead."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from . import __version__, paths

log = logging.getLogger(__name__)

TOP = "KanjiLens"  # the folder in the zip
EXE = "KanjiLens.exe"
CHUNK = 1 << 20
TIMEOUT_S = 30
SCRIPT = "kanjilens-update.ps1"
STAGED_PREFIX = ".KanjiLens-update-"
MAX_UNPACKED = 3 * 1024**3  # the 0.10 exe unpacks to under 1 GB
MAX_MEMBERS = 20_000
_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?")
_SYMLINK = 0o120000


class UpdateError(Exception):
    """Said to the user: the update stops, the installed version stays."""


class Asset(NamedTuple):
    name: str
    url: str  # https://github.com/<repo>/releases/download/...
    size: int
    sha256: str  # lowercase hex, as GitHub publishes it


def install_dir() -> Path | None:
    """The folder of the running KanjiLens.exe; None when run from source."""
    if not getattr(sys, "frozen", False):
        return None
    folder = Path(sys.executable).resolve().parent
    return folder if folder.is_dir() else None


def download(asset: Asset, folder: Path, opener=urllib.request.urlopen,
             progress: Callable[[int], None] = lambda done: None,
             cancelled: Callable[[], bool] = lambda: False) -> Path:
    """The zip, in ``folder``; UpdateError (and nothing left) if it isn't what the release published."""
    path = folder / asset.name
    digest, done = hashlib.sha256(), 0
    request = urllib.request.Request(asset.url, headers={"User-Agent": f"KanjiLens/{__version__}"})
    try:
        with opener(request, timeout=TIMEOUT_S) as response, path.open("wb") as out:
            final = getattr(response, "geturl", lambda: asset.url)()
            if not final.startswith("https://"):
                raise UpdateError("the download was sent away from HTTPS")
            while chunk := response.read(CHUNK):
                if cancelled():
                    raise UpdateError("stopped: KanjiLens closed")
                done += len(chunk)
                if done > asset.size:
                    raise UpdateError("the download is larger than the release says")
                digest.update(chunk)
                out.write(chunk)
                progress(done)
        if done != asset.size or digest.hexdigest() != asset.sha256:
            raise UpdateError("the download is not the file the release published (checked by its SHA-256)")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def can_replace(target: Path) -> bool:
    """Whether this user may rename the installed folder (not under Program Files without being admin)."""
    try:  # os.access ignores Windows' permissions on folders: try for real
        probe = Path(tempfile.mkdtemp(prefix=STAGED_PREFIX, dir=target.parent))
    except OSError:
        return False
    probe.rmdir()
    return os.access(target, os.W_OK)


def _member_path(name: str) -> PurePosixPath | None:
    """Where a zip member goes, inside the top folder only, with a name Windows keeps as it is."""
    if name.startswith("/") or ":" in name or "\\" in name:
        return None
    segments = name.rstrip("/").split("/")
    for segment in segments:
        if segment in ("", ".", "..") or segment[-1] in ". " or _RESERVED.fullmatch(segment):
            return None
    return PurePosixPath(*segments) if segments[0] == TOP else None


def _check_members(z: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    members = z.infolist()
    names = [m.filename for m in members]
    folded = [n.rstrip("/").casefold() for n in names]
    if (len(members) > MAX_MEMBERS or len(set(folded)) != len(folded)
            or any(_member_path(n) is None for n in names) or f"{TOP}/{EXE}" not in names
            or any(stat.S_IFMT(m.external_attr >> 16) == _SYMLINK for m in members)):
        raise UpdateError("the downloaded zip isn't a KanjiLens release")
    if sum(m.file_size for m in members) > MAX_UNPACKED:
        raise UpdateError("the downloaded zip unpacks too large")
    return members


def unpack(zipped: Path, target: Path) -> Path:
    """Into a folder beside ``target`` (the installed one), on the same drive so it can be renamed into place."""
    with zipfile.ZipFile(zipped) as z:
        members = _check_members(z)
        _remove_stale(target.parent)
        staged = Path(tempfile.mkdtemp(prefix=STAGED_PREFIX, dir=target.parent))  # new, with a name not guessed
        try:
            for member in members:
                name = member.filename
                parts = _member_path(name).parts[1:]
                if not parts:
                    continue
                destination = staged.joinpath(*parts)
                if name.endswith("/"):
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with z.open(name) as source, destination.open("wb") as out:
                    shutil.copyfileobj(source, out)
        except BaseException:
            shutil.rmtree(staged, ignore_errors=True)
            raise
    return staged


def _remove_stale(parent: Path) -> None:
    """Folders a killed update left; never through a link someone put there."""
    for old in parent.glob(f"{STAGED_PREFIX}*"):
        if old.is_dir() and not old.is_symlink() and not getattr(old, "is_junction", lambda: False)():
            shutil.rmtree(old, ignore_errors=True)


# Waits for KanjiLens to close, renames the installed folder aside, moves the new one in and starts it. If the new
# one can't be moved in, the old one is put back and started. A log is kept beside it, for a report.
_SWAP = r"""
param([int]$ProcessId, [string]$Staged, [string]$Target, [string]$Log, [switch]$NoStart)
$ErrorActionPreference = 'Stop'
$log = $Log
function Say($text) { Add-Content -LiteralPath $log -Value "$(Get-Date -Format s) $text" -ErrorAction SilentlyContinue }
function Start-KanjiLens { if (-not $NoStart) { Start-Process -FilePath (Join-Path $Target 'KanjiLens.exe') } }
$backup = "$Target.old"
for ($i = 0; $i -lt 240 -and (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue); $i++) { Start-Sleep -Milliseconds 250 }
function Test-Link($path) { (Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) }
if ((Test-Link $Staged) -or (Test-Link $backup)) { Say "a link stands where the update goes: nothing changed"; Start-KanjiLens; exit 1 }
if (Test-Path -LiteralPath $backup) { Remove-Item -LiteralPath $backup -Recurse -Force }
$moved = $false
for ($i = 0; $i -lt 120 -and -not $moved; $i++) {
    try { Rename-Item -LiteralPath $Target -NewName (Split-Path $backup -Leaf); $moved = $true }
    catch { Start-Sleep -Milliseconds 250 }
}
if (-not $moved) { Say "the installed folder is still in use: nothing changed"; Start-KanjiLens; exit 1 }
try {
    Move-Item -LiteralPath $Staged -Destination $Target
    Say "updated"
    try { Start-KanjiLens } catch { Say "the new version could not be started: $_" }
    try { Remove-Item -LiteralPath $backup -Recurse -Force } catch { Say "the old version could not be deleted: $_" }
} catch {
    Say "the new version could not be put in place, the old one is back: $_"
    if (Test-Path -LiteralPath $Target) { Remove-Item -LiteralPath $Target -Recurse -Force }
    Rename-Item -LiteralPath $backup -NewName (Split-Path $Target -Leaf)
    Start-KanjiLens
    exit 1
} finally {
    Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
}
"""


def write_script(folder: Path) -> Path:
    path = folder / SCRIPT
    path.write_text(_SWAP, encoding="utf-8-sig")  # with a BOM, as Windows PowerShell reads UTF-8
    return path


def swap_command(script: Path, pid: int, staged: Path, target: Path, log_file: Path,
                 start: bool = True) -> list[str]:
    """As a list: the paths reach PowerShell as they are, never through a shell."""
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
               "-WindowStyle", "Hidden", "-File", str(script),
               "-ProcessId", str(pid), "-Staged", str(staged), "-Target", str(target), "-Log", str(log_file)]
    return command if start else [*command, "-NoStart"]


def launch_swap(staged: Path, target: Path) -> None:
    """Started now, it waits for this process to end."""
    script = write_script(Path(tempfile.mkdtemp(prefix="kanjilens-update-")))  # not in the user's folder
    log_file = paths.data_dir() / "update.log"
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(swap_command(script, os.getpid(), staged, target, log_file), creationflags=flags,
                     close_fds=True)
    log.info("update ready: %s goes in place of %s once KanjiLens closes", staged, target)
