import os
import time

from kanjilens import config
from kanjilens.capture.steam import screenshot_dirs
from kanjilens.capture.watcher import ScreenshotWatcher
from kanjilens.config import Region, Settings


def test_settings_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    original = Settings(fixed_region=Region(10, 20, 300, 80), use_fixed_region=True, screenshot_dirs=("/a",), font_size=30)
    config.save(original, path)
    assert config.load(path) == original


def test_settings_tolerate_garbage_and_unknown_keys(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert config.load(path) == Settings()
    path.write_text('{"font_size": 40, "from_the_future": 1}', encoding="utf-8")
    assert config.load(path).font_size == 40


def test_settings_missing_file_gives_defaults(tmp_path):
    assert config.load(tmp_path / "nope.json") == Settings()


def test_with_changes_returns_new_object():
    s = Settings()
    t = s.with_changes(font_size=12)
    assert s.font_size == 26 and t.font_size == 12


def test_region_validity():
    assert Region(0, 0, 50, 20).is_valid()
    assert not Region(0, 0, 2, 20).is_valid()


def _touch(path, mtime):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    os.utime(path, (mtime, mtime))


def test_watcher_reports_only_new_settled_images(tmp_path):
    start = time.time() - 100
    _touch(tmp_path / "old.png", start - 10)
    watcher = ScreenshotWatcher([tmp_path], since=start, settle=0.5)
    _touch(tmp_path / "game" / "screenshots" / "a.jpg", start + 1)
    _touch(tmp_path / "game" / "screenshots" / "thumbnails" / "a.jpg", start + 1)
    _touch(tmp_path / "notes.txt", start + 1)
    _touch(tmp_path / "b.png", start + 2)

    assert [p.name for p in watcher.poll(now=start + 2.2)] == ["a.jpg"]  # b.png still settling
    assert [p.name for p in watcher.poll(now=start + 10)] == ["b.png"]
    assert watcher.poll(now=start + 20) == []


def test_watcher_ignores_missing_folders(tmp_path):
    assert ScreenshotWatcher([tmp_path / "missing"]).poll() == []


def test_steam_screenshot_dirs(tmp_path):
    remote = tmp_path / "Steam" / "userdata" / "12345" / "760" / "remote"
    remote.mkdir(parents=True)
    (tmp_path / "Steam" / "userdata" / "999").mkdir()
    assert screenshot_dirs([tmp_path / "Steam", tmp_path / "nothing"]) == [remote]


def test_watcher_skips_folders_untouched_since_start(tmp_path):
    start = time.time() - 100
    old_game = tmp_path / "old_game" / "screenshots"
    _touch(old_game / "late_mtime.png", start + 50)  # file mtime new, but folder untouched
    os.utime(old_game, (start - 50, start - 50))
    watcher = ScreenshotWatcher([tmp_path], since=start, settle=0)
    assert watcher.poll(now=start + 60) == []


def test_panel_width_out_of_range_is_ignored(tmp_path):
    from kanjilens import config

    path = tmp_path / "settings.json"
    path.write_text('{"panel_width": 5000, "panel_follow": false}', encoding="utf-8")
    loaded = config.load(path)
    assert loaded.panel_width == config.Settings.panel_width and loaded.panel_follow is False
    path.write_text('{"panel_width": 500}', encoding="utf-8")
    assert config.load(path).panel_width == 500
