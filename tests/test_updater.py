"""Installing a new KanjiLens from GitHub: the zip of the release, checked, and swapped in after closing."""

import hashlib
import io
import subprocess
import sys
import zipfile

import pytest

from kanjilens import updater, updates
from kanjilens.updater import Asset, UpdateError

REPO_URL = "https://github.com/mizuiroame/kanji-lens/releases/download/v9.9.9/KanjiLens-9.9.9-windows.zip"


def _zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buffer.getvalue()


GOOD = _zip({"KanjiLens/KanjiLens.exe": b"new exe", "KanjiLens/_internal/lib.dll": b"lib"})


def _asset(data: bytes = GOOD, **changes) -> Asset:
    asset = Asset("KanjiLens-9.9.9-windows.zip", REPO_URL, len(data), hashlib.sha256(data).hexdigest())
    return asset._replace(**changes)


def _item(**asset_changes) -> dict:
    asset = {"name": "KanjiLens-9.9.9-windows.zip", "browser_download_url": REPO_URL, "size": len(GOOD),
             "digest": "sha256:" + hashlib.sha256(GOOD).hexdigest()} | asset_changes
    return {"tag_name": "v9.9.9", "html_url": "https://github.com/mizuiroame/kanji-lens/releases/tag/v9.9.9",
            "assets": [{"name": "other.txt"}, asset]}


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _opener(data: bytes):
    return lambda request, timeout: _Response(data)


# --- which file -----------------------------------------------------------------------------------------

def test_the_release_brings_its_windows_zip():
    release = updates.newest([_item()])
    assert release.asset == _asset()


@pytest.mark.parametrize("changes", [
    {"browser_download_url": "https://evil.example/KanjiLens-9.9.9-windows.zip"},
    {"browser_download_url": REPO_URL.replace("https://", "http://")},
    {"digest": None}, {"digest": "md5:abc"}, {"digest": "sha256:xyz"}, {"size": "big"},
    {"name": "KanjiLens-9.9.8-windows.zip"}, {"size": 5_000_000_000},
])
def test_a_zip_from_elsewhere_or_without_its_sha256_is_not_installed(changes):
    assert updates.newest([_item(**changes)]).asset is None  # the release page can still be opened


# --- download -------------------------------------------------------------------------------------------

def test_the_download_is_checked(tmp_path):
    seen = []
    path = updater.download(_asset(), tmp_path, _opener(GOOD), seen.append)
    assert path.read_bytes() == GOOD and seen[-1] == len(GOOD)


@pytest.mark.parametrize("data", [GOOD[:-1], GOOD + b"x", GOOD[:-1] + b"!"])
def test_a_download_not_as_published_is_refused(tmp_path, data):
    with pytest.raises(UpdateError):
        updater.download(_asset(), tmp_path, _opener(data), lambda n: None)
    assert list(tmp_path.iterdir()) == []  # nothing half-downloaded left


def test_a_download_stops_when_kanjilens_closes(tmp_path):
    with pytest.raises(UpdateError, match="stopped"):
        updater.download(_asset(), tmp_path, _opener(GOOD), lambda n: None, cancelled=lambda: True)
    assert list(tmp_path.iterdir()) == []


# --- unpacking ------------------------------------------------------------------------------------------

def test_the_new_version_is_unpacked_beside_the_installed_one(tmp_path):
    zipped = tmp_path / "new.zip"
    zipped.write_bytes(GOOD)
    (tmp_path / ".KanjiLens-update").mkdir()  # planted by someone else: not used
    staged = updater.unpack(zipped, tmp_path / "KanjiLens")
    assert staged.parent == tmp_path and staged.name.startswith(".KanjiLens-update-")
    assert (staged / "KanjiLens.exe").read_bytes() == b"new exe"


def test_a_download_whose_redirect_leaves_https_is_refused(tmp_path):
    class Plain(_Response):
        def geturl(self):
            return "http://example.com/x.zip"

    with pytest.raises(UpdateError):
        updater.download(_asset(), tmp_path, lambda request, timeout: Plain(GOOD), lambda n: None)


def test_an_installed_folder_it_cannot_write_is_told_before_downloading(tmp_path, monkeypatch):
    target = tmp_path / "KanjiLens"
    target.mkdir()
    assert updater.can_replace(target)
    def refused(**kwargs):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(updater.tempfile, "mkdtemp", refused)
    assert not updater.can_replace(target)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["KanjiLens"]  # the probe left nothing


@pytest.mark.parametrize("files", [
    {"KanjiLens/KanjiLens.exe": b"x", "KanjiLens/../../evil.dll": b"x"},
    {"KanjiLens/KanjiLens.exe": b"x", "C:/Windows/evil.dll": b"x"},
    {"KanjiLens/_internal/lib.dll": b"x"},  # no KanjiLens.exe
    {"Other/KanjiLens.exe": b"x"},
    {"KanjiLens/KanjiLens.exe": b"x", "KanjiLens/CON.txt": b"x"},
    {"KanjiLens/KanjiLens.exe": b"x", "KanjiLens/a.dll.": b"x"},
    {"KanjiLens/KanjiLens.exe": b"x", "KanjiLens/a.dll": b"x", "KanjiLens/A.DLL": b"x"},
    {"KanjiLens/KanjiLens.exe": b"x", "KanjiLens//a.dll": b"x"},
])
def test_a_zip_that_would_write_elsewhere_or_lacks_the_exe_is_refused(tmp_path, files):
    zipped = tmp_path / "new.zip"
    zipped.write_bytes(_zip(files))
    with pytest.raises(UpdateError):
        updater.unpack(zipped, tmp_path / "KanjiLens")
    assert not (tmp_path.parent / "evil.dll").exists()


def test_a_zip_too_large_unpacked_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "MAX_UNPACKED", 5)
    zipped = tmp_path / "new.zip"
    zipped.write_bytes(GOOD)
    with pytest.raises(UpdateError):
        updater.unpack(zipped, tmp_path / "KanjiLens")


# --- swapping -------------------------------------------------------------------------------------------

def test_only_the_app_built_as_an_exe_installs_updates(monkeypatch, tmp_path):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert updater.install_dir() is None
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "KanjiLens" / "KanjiLens.exe"))
    (tmp_path / "KanjiLens").mkdir()
    assert updater.install_dir() == tmp_path / "KanjiLens"


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell swaps the folders")
def test_the_folders_are_swapped_once_kanjilens_has_closed(tmp_path):
    target, staged = tmp_path / "KanjiLens", tmp_path / ".KanjiLens-9.9.9"
    for folder, exe in ((target, b"old"), (staged, b"new")):
        (folder / "_internal").mkdir(parents=True)
        (folder / "KanjiLens.exe").write_bytes(exe)
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    command = updater.swap_command(updater.write_script(tmp_path), gone.pid, staged, target, tmp_path / "u.log", start=False)
    subprocess.run(command, check=True, timeout=60)
    assert (target / "KanjiLens.exe").read_bytes() == b"new"
    assert not staged.exists() and not (tmp_path / "KanjiLens.old").exists()
    assert "updated" in (tmp_path / "u.log").read_text()


@pytest.mark.skipif(sys.platform != "win32", reason="PowerShell swaps the folders")
def test_a_swap_that_fails_puts_the_old_version_back(tmp_path):
    target = tmp_path / "KanjiLens"
    (target / "_internal").mkdir(parents=True)
    (target / "KanjiLens.exe").write_bytes(b"old")
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    command = updater.swap_command(updater.write_script(tmp_path), gone.pid, tmp_path / "missing", target, tmp_path / "u.log",
                                   start=False)
    subprocess.run(command, timeout=60, check=False)  # it exits 1: the swap failed
    assert (target / "KanjiLens.exe").read_bytes() == b"old"
    assert "the old one is back" in (tmp_path / "u.log").read_text()
