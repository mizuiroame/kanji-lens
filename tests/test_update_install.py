"""The "New" button: installs the release from GitHub in the exe, opens its page from source."""

import pytest

from kanjilens import updater, updates
from kanjilens.ui import update_install
from kanjilens.ui.update_install import INSTALL, PAGE, UpdateInstaller
from kanjilens.updater import Asset, UpdateError

from .test_hover import qapp, window  # noqa: F401 (fixtures)

ASSET = Asset("KanjiLens-9.0.0-windows.zip", "https://github.com/x", 10, "0" * 64)
RELEASE = updates.Release("9.0.0", "https://github.com/mizuiroame/kanji-lens/releases/tag/v9.0.0", ASSET)


class Now:
    """Runs the job at once, as the background would later."""

    def run(self, job, done, failed):
        try:
            result = job()
        except Exception as exc:  # noqa: BLE001 - as the background reports it
            failed(str(exc))
        else:
            done(result)


@pytest.fixture
def installer(window, monkeypatch, tmp_path):  # noqa: F811
    opened, swapped, quit_ = [], [], []
    monkeypatch.setattr(update_install.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    monkeypatch.setattr(updater, "install_dir", lambda: tmp_path / "KanjiLens")
    monkeypatch.setattr(updater, "can_replace", lambda target: True)
    monkeypatch.setattr(updater, "download", lambda asset, folder, progress, cancelled: folder / asset.name)
    monkeypatch.setattr(updater, "unpack", lambda zipped, target: tmp_path / ".KanjiLens-update")
    monkeypatch.setattr(updater, "launch_swap", lambda staged, target: swapped.append((staged, target)))
    inst = UpdateInstaller(window, background=Now(), quit_app=lambda: quit_.append(1), quit_delay_ms=0)
    inst.opened, inst.swapped, inst.quit_ = opened, swapped, quit_
    return inst


def test_in_the_exe_it_is_downloaded_swapped_and_kanjilens_restarts(installer, tmp_path):
    installer.offer(RELEASE, ask=lambda release: INSTALL)
    assert installer.swapped == [(tmp_path / ".KanjiLens-update", tmp_path / "KanjiLens")]
    assert installer.quit_ == [1] and not installer.opened


def test_the_page_can_be_chosen_instead(installer):
    installer.offer(RELEASE, ask=lambda release: PAGE)
    assert installer.opened == [RELEASE.url] and not installer.swapped


def test_from_source_or_without_a_checked_zip_the_page_opens(installer, monkeypatch):
    asked = []
    installer.offer(RELEASE._replace(asset=None), ask=asked.append)
    monkeypatch.setattr(updater, "install_dir", lambda: None)
    installer.offer(RELEASE, ask=asked.append)
    assert installer.opened == [RELEASE.url, RELEASE.url] and asked == []


def test_a_protected_folder_opens_the_page_and_says_why(installer, monkeypatch, window):  # noqa: F811
    monkeypatch.setattr(updater, "can_replace", lambda target: False)
    installer.offer(RELEASE, ask=lambda release: INSTALL)
    assert installer.opened == [RELEASE.url] and not installer.swapped
    assert "can't be changed" in window.statusBar().currentMessage()


def test_a_failed_download_keeps_this_version_and_says_so(installer, monkeypatch, window):  # noqa: F811
    def broken(asset, folder, progress, cancelled):
        raise UpdateError("the download is not the file the release published")

    monkeypatch.setattr(updater, "download", broken)
    installer.offer(RELEASE, ask=lambda release: INSTALL)
    assert not installer.swapped and not installer.quit_
    assert "Could not update" in window.statusBar().currentMessage()
    assert not installer.busy  # it can be tried again


def test_closing_kanjilens_stops_the_download_and_installs_nothing(installer, monkeypatch):
    seen = []

    def download(asset, folder, progress, cancelled):
        installer.cancel()  # KanjiLens closes while it downloads
        seen.append(cancelled())
        raise UpdateError("stopped: KanjiLens closed")

    monkeypatch.setattr(updater, "download", download)
    installer.offer(RELEASE, ask=lambda release: INSTALL)
    assert seen == [True] and not installer.swapped and not installer.quit_


def test_closing_while_it_unpacks_does_not_reopen_kanjilens(installer, monkeypatch, tmp_path):
    staged = tmp_path / ".KanjiLens-update-x"

    def unpack(zipped, target):
        staged.mkdir()
        installer.cancel()
        return staged

    monkeypatch.setattr(updater, "unpack", unpack)
    installer.offer(RELEASE, ask=lambda release: INSTALL)
    assert not installer.swapped and not installer.quit_ and not staged.exists()
