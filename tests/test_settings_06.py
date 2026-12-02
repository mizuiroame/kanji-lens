"""0.6: hotkeys edited in a window, the update notice and the first-start tour (the parts without Qt)."""

from datetime import datetime, timezone

import pytest

from kanjilens import config, updates
from kanjilens.config import Settings
from kanjilens.hotkey import combo_problem, hotkey_problems, join_combo, split_combo


# --- hotkeys -------------------------------------------------------------------------------
def test_split_and_join_round_trip():
    assert split_combo("<ctrl>+<alt>+h") == (frozenset({"ctrl", "alt"}), "h")
    assert join_combo({"alt", "ctrl"}, "h") == "<ctrl>+<alt>+h"
    assert join_combo({"shift"}, "f5") == "<shift>+<f5>"
    assert split_combo("<shift>+<f5>") == (frozenset({"shift"}), "f5")
    assert split_combo("") == (frozenset(), "")


def test_a_letter_needs_ctrl_or_alt_but_a_function_key_can_be_alone():
    assert combo_problem("<ctrl>+<alt>+h") is None
    assert combo_problem("<f9>") is None
    assert combo_problem("h") is not None  # it would fire while typing
    assert combo_problem("<shift>+h") is not None
    assert combo_problem("") is None  # off


def test_the_same_combo_twice_is_a_problem():
    problems = hotkey_problems({"hover_hotkey": "<ctrl>+<alt>+h", "study_hotkey": "<alt>+<ctrl>+h", "hotkey": ""})
    assert len(problems) == 1 and "twice" in problems[0]
    assert hotkey_problems({"hover_hotkey": "<ctrl>+<alt>+h", "study_hotkey": "", "hotkey": ""}) == []


# --- settings --------------------------------------------------------------------------------
def test_new_settings_round_trip(tmp_path):
    path = tmp_path / "s.json"
    config.save(Settings(check_updates=False, last_update_check="2026-12-01", welcome_shown=True), path)
    loaded = config.load(path)
    assert (loaded.check_updates, loaded.last_update_check, loaded.welcome_shown) == (False, "2026-12-01", True)


def test_changed_fields_lists_only_what_changed():
    old = Settings()
    new = old.with_changes(use_gpu=False, panel_width=500)
    assert config.changed_fields(old, new) == {"use_gpu": False, "panel_width": 500}
    assert config.changed_fields(old, old) == {}


# --- updates ---------------------------------------------------------------------------------
def test_versions_compare_as_numbers():
    assert updates.parse_version("v0.10.0") > updates.parse_version("v0.9.3")
    assert updates.parse_version("0.5.1") == (0, 5, 1)
    assert updates.parse_version("reader-1") is None
    assert updates.parse_version("v1.0.0-rc1") is None


def test_the_newest_app_release_skips_model_releases_drafts_and_prereleases():
    releases = [
        {"tag_name": "cat-translate-1", "html_url": "https://github.com/mizuiroame/kanji-lens/releases/tag/cat-translate-1"},
        {"tag_name": "v0.7.0", "draft": True, "html_url": "https://github.com/mizuiroame/kanji-lens/releases/tag/v0.7.0"},
        {"tag_name": "v0.6.2", "prerelease": True, "html_url": "https://github.com/mizuiroame/kanji-lens/releases/tag/v0.6.2"},
        {"tag_name": "v0.6.1", "html_url": "https://github.com/mizuiroame/kanji-lens/releases/tag/v0.6.1"},
        {"tag_name": "v0.5.1", "html_url": "https://github.com/mizuiroame/kanji-lens/releases/tag/v0.5.1"},
    ]
    release = updates.newest(releases)
    assert release == updates.Release("0.6.1", "https://github.com/mizuiroame/kanji-lens/releases/tag/v0.6.1")
    assert updates.is_newer(release, "0.5.1")
    assert not updates.is_newer(release, "0.6.1")


def test_a_release_page_elsewhere_is_never_offered():
    releases = [{"tag_name": "v9.0.0", "html_url": "https://evil.example/kanji-lens"}]
    assert updates.newest(releases) is None


def test_garbage_from_the_network_gives_nothing():
    assert updates.newest("not a list") is None
    assert updates.newest([None, 3, {"tag_name": 5}]) is None


def test_checked_at_most_once_a_day():
    now = datetime(2026, 12, 2, 10, tzinfo=timezone.utc)
    assert updates.is_due("", now)
    assert updates.is_due("2026-12-01", now)
    assert not updates.is_due("2026-12-02", now)
    assert updates.is_due("garbage", now)


def test_fetch_reads_the_releases_with_a_timeout():
    seen = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit=-1):
            seen["limit"] = limit
            return b'[{"tag_name": "v0.6.0", "html_url": "https://github.com/mizuiroame/kanji-lens/releases/tag/v0.6.0"}]'

    def opener(request, timeout):
        seen["url"], seen["timeout"] = request.full_url, timeout
        seen["agent"] = request.get_header("User-agent")
        return Response()

    assert updates.fetch_newest(opener) == updates.Release("0.6.0", "https://github.com/mizuiroame/kanji-lens/releases/tag/v0.6.0")
    assert seen["url"].startswith("https://api.github.com/repos/mizuiroame/kanji-lens/releases")
    assert seen["timeout"] > 0 and seen["limit"] > 0
    assert seen["agent"].startswith("KanjiLens/")


def test_fetch_raises_on_bad_json():
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit=-1):
            return b"<html>"

    with pytest.raises(ValueError):
        updates.fetch_newest(lambda request, timeout: Response())


# --- after the review ---------------------------------------------------------------------------
def test_more_modifiers_on_the_same_key_also_clash():
    # Polling doesn't ask for the other modifiers to be up: Ctrl+Alt+Shift+H would fire Ctrl+Alt+H too.
    problems = hotkey_problems({"hover_hotkey": "<ctrl>+<alt>+h", "study_hotkey": "<ctrl>+<alt>+<shift>+h"})
    assert len(problems) == 1


def test_an_answer_too_large_is_an_error_not_a_cut():
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit=-1):
            return b"[" + b" " * limit + b"]"

    with pytest.raises(ValueError, match="large"):
        updates.fetch_newest(lambda request, timeout: Response())


@pytest.mark.parametrize("url", [
    "https://github.com/mizuiroame/kanji-lens/releases/../../other/x",
    "https://github.com.evil.example/mizuiroame/kanji-lens/releases/tag/v9.0.0",
    "http://github.com/mizuiroame/kanji-lens/releases/tag/v9.0.0",
])
def test_only_a_release_page_of_this_repository(url):
    assert updates.newest([{"tag_name": "v9.0.0", "html_url": url}]) is None


def test_people_who_used_an_earlier_version_skip_the_tour(tmp_path):
    path = tmp_path / "s.json"
    path.write_text('{"use_gpu": true}', encoding="utf-8")
    assert config.load(path).welcome_shown
    assert not config.load(tmp_path / "none.json").welcome_shown
