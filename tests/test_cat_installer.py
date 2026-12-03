"""Getting CAT-Translate from the Sentence tab."""

import pytest

from kanjilens import cat_download, cat_translate, translate
from kanjilens.cat_download import LARGE, DownloadCancelled
from kanjilens.translate import Translated

from .test_hover import qapp, window  # noqa: F401 (fixtures)


class Jobs:
    """Background work run when the test says so."""

    def __init__(self):
        self.waiting = []

    def run(self, fn, on_done, on_error):
        self.waiting.append((fn, on_done, on_error))

    def wait(self):
        pass

    def finish(self):
        fn, on_done, on_error = self.waiting.pop(0)
        try:
            result = fn()
        except Exception as exc:
            on_error(str(exc))
        else:
            on_done(result)


@pytest.fixture
def installer(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cat_translate, "recommended", lambda use_gpu: LARGE)
    widget = window.cat_installer
    widget._background = window._bg = Jobs()
    window.show()
    window.tabs.setCurrentIndex(1)
    widget.show_state()
    return widget


def offer(installer):
    installer.start_button.click()
    installer._background.finish()


def test_size_is_told_before_downloading(installer, monkeypatch):
    calls = []
    monkeypatch.setattr(cat_download, "install", lambda *args: calls.append(args))
    offer(installer)
    assert "3.3B" in installer.text.text() and "3.4 GB" in installer.text.text()
    assert installer.download_button.isVisible() and not calls
    installer.later_button.click()
    assert installer.start_button.isVisible() and not installer.download_button.isVisible()


def test_download_shows_its_progress_and_then_the_new_translator(installer, window, monkeypatch):  # noqa: F811
    seen = []

    def install(model, report, cancel):
        report(model.size // 2, model.size)
        seen.append((installer.bar.value(), installer.text.text()))

    monkeypatch.setattr(cat_download, "install", install)
    window.translations._done["猫。"] = "old"
    offer(installer)
    installer.download_button.click()
    assert installer.bar.isVisible() and installer.stop_button.isVisible()
    monkeypatch.setattr(cat_download, "installed", lambda: LARGE)
    installer._background.finish()
    assert seen == [(500, "Downloading CAT-Translate 3.3B: 1.7 GB of 3.4 GB")]
    assert "Translating with CAT-Translate 3.3B" in installer.text.text() and not installer.start_button.isVisible()
    assert window._bg.waiting[0][0] is translate.reset
    window._bg.finish()
    assert window.translations.translation("猫。") == ""


def test_stopping_the_download(installer, monkeypatch):
    def install(model, report, cancel):
        assert cancel.is_set()
        raise DownloadCancelled("stopped")

    monkeypatch.setattr(cat_download, "install", install)
    done = []
    installer.installed.connect(lambda: done.append(True))
    offer(installer)
    installer.download_button.click()
    installer.stop_button.click()
    installer._background.finish()
    assert installer.start_button.isVisible() and not done
    installer.download()  # again
    assert not installer._cancel.is_set()


def test_graphics_card_that_cannot_be_checked(installer, monkeypatch):
    def broken(use_gpu):
        raise RuntimeError("driver")

    monkeypatch.setattr(cat_translate, "recommended", broken)
    offer(installer)
    assert "graphics card" in installer.text.text() and installer.start_button.isVisible()


def test_translation_under_way_when_the_new_translator_comes(window, monkeypatch):  # noqa: F811
    window._bg = Jobs()
    assert window.hover._translation_text("猫。") == "translating…"
    window.translations.forget()
    window._bg.waiting[0][1](Translated("from the old one", "", ""))
    assert window.translations.translation("猫。") == "" and len(window._bg.waiting) == 2
    window._bg.waiting[1][1](Translated("from the new one", "", ""))
    assert window.translations.translation("猫。") == "from the new one"


def test_failed_download_can_be_tried_again(installer, monkeypatch):
    def install(*args):
        raise OSError("no internet")

    monkeypatch.setattr(cat_download, "install", install)
    offer(installer)
    installer.download_button.click()
    installer._background.finish()
    assert "no internet" in installer.text.text() and installer.start_button.isVisible()


def test_closing_the_app_stops_the_download(installer):
    installer.stop()
    assert installer._cancel.is_set()
