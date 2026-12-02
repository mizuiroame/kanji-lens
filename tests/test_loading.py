"""The notice over the game between choosing a window and the first text, and the app icon."""

import threading

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from .test_hover import FakeDetector, FakeTarget, LineOcr, qapp, settle, window  # noqa: F401 - fixtures


@pytest.fixture(autouse=True)
def overlays_excluded_from_capture(monkeypatch):
    """As on Windows, whatever the tests run on; the X11 test turns it off."""
    monkeypatch.setattr("kanjilens.ui.hover_session.CAPTURE_EXCLUSION", True)


class SlowOcr(LineOcr):
    """Model not loaded yet; warm_up loads it (or fails)."""

    def __init__(self, error=None):
        super().__init__()
        self._model = None
        self.error = error
        self.loads = []

    def warm_up(self, download=True):
        self.loads.append(download)
        if self.error:
            raise RuntimeError(self.error)
        self._model = object()

    def is_cached(self):
        return True


class WarmDetector:
    def __init__(self):
        self.warmed = 0

    def warm_up(self):
        self.warmed += 1


def _notice(win):
    return win.hover.loading.text if win.hover.loading.isVisible() else None


def _run_background(win):
    win.background.wait()
    for _ in range(5):
        QApplication.processEvents()


def test_notice_until_the_first_text(window):  # noqa: F811
    window.ctx.ocr = SlowOcr()
    window.hover.start(FakeTarget())
    assert _notice(window) == "Loading the text reader…"
    assert QRect(200, 100, 800, 400).contains(window.hover.loading.geometry())
    _run_background(window)
    assert _notice(window) == "Reading the screen…"
    settle(window, scans=3)
    assert window.hover._frame is not None
    assert _notice(window) is None


def test_reader_is_loaded_when_the_app_opens(window):  # noqa: F811
    window.ctx.ocr, window.hover.detector = SlowOcr(), WarmDetector()
    window.hover.preload()
    _run_background(window)
    assert window.ctx.ocr.loaded and window.hover.detector.warmed == 1
    window.hover.start(FakeTarget())
    assert _notice(window) == "Reading the screen…"  # no wait for the reader


def test_loading_it_when_the_app_opens_can_be_turned_off(window):  # noqa: F811
    window.ctx.ocr, window.hover.detector = SlowOcr(), WarmDetector()
    window.ctx.settings = window.ctx.settings.with_changes(preload_reader=False)
    window.hover.preload()
    _run_background(window)
    assert not window.ctx.ocr.loaded and window.hover.detector.warmed == 0


def test_reader_not_downloaded_yet_is_not_loaded_when_the_app_opens(window, monkeypatch):  # noqa: F811
    window.ctx.ocr, window.hover.detector = SlowOcr(), WarmDetector()
    monkeypatch.setattr(window.ctx.ocr, "is_cached", lambda: False)  # the first start downloads it
    window.hover.preload()
    _run_background(window)
    assert not window.ctx.ocr.loaded


def test_reader_that_cannot_load_when_the_app_opens_says_so_on_hover(window):  # noqa: F811
    window.ctx.ocr, window.hover.detector = SlowOcr("no space left"), WarmDetector()
    window.hover.preload()
    _run_background(window)
    window.hover.start(FakeTarget())
    _run_background(window)
    assert "no space left" in _notice(window)


def test_reader_is_not_downloaded_by_the_load_when_the_app_opens(window):  # noqa: F811
    window.ctx.ocr, window.hover.detector = SlowOcr(), WarmDetector()
    window.hover.preload()
    _run_background(window)
    assert window.ctx.ocr.loads == [False]


class HeldOcr(SlowOcr):
    """Loads only once ``release`` is set, whatever the speed of the machine."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def warm_up(self, download=True):
        assert self.release.wait(5)
        super().warm_up(download)


def test_hover_started_while_the_reader_loads_waits_for_that_load(window):  # noqa: F811
    window.ctx.ocr, window.hover.detector = HeldOcr(), WarmDetector()
    window.hover.preload()
    window.hover.start(FakeTarget())  # before the preload is done
    assert _notice(window) == "Loading the text reader…"
    window.ctx.ocr.release.set()
    _run_background(window)
    assert window.ctx.ocr.loads == [False]  # not loaded a second time
    assert _notice(window) == "Reading the screen…"


def test_hover_started_while_a_failing_load_runs_tries_again_and_may_download(window):  # noqa: F811
    window.ctx.ocr, window.hover.detector = SlowOcr("damaged file"), WarmDetector()
    window.hover.preload()
    window.hover.start(FakeTarget())
    _run_background(window)
    _run_background(window)
    assert window.ctx.ocr.loads == [False, True]
    assert "damaged file" in _notice(window)


def test_nothing_more_is_loaded_once_the_app_is_closing(window, monkeypatch):  # noqa: F811
    window.ctx.ocr, window.hover.detector = SlowOcr(), WarmDetector()
    loads = []
    monkeypatch.setattr("kanjilens.translate.warm_up", lambda: loads.append(1))
    window.hover.close()
    window.hover.preload()
    window.hover._load_readers()
    _run_background(window)
    assert window.ctx.ocr.loads == [] and window.hover.detector.warmed == 0 and loads == []


def test_translator_is_loaded_when_hover_starts(window, monkeypatch):  # noqa: F811
    loads = []
    monkeypatch.setattr("kanjilens.translate.warm_up", lambda: loads.append(1))
    window.hover.start(FakeTarget())
    _run_background(window)
    assert loads == [1]


def test_notice_skips_the_model_step_when_already_loaded(window):  # noqa: F811
    window.ctx.ocr = SlowOcr()
    window.ctx.ocr.warm_up()
    window.hover.start(FakeTarget())
    assert _notice(window) == "Reading the screen…"


def test_notice_reports_a_model_that_cannot_load(window):  # noqa: F811
    window.ctx.ocr = SlowOcr("OCR is not installed")
    window.hover.start(FakeTarget())
    _run_background(window)
    assert "OCR is not installed" in _notice(window)
    assert window.hover._hide_notice.isActive()


def test_notice_gives_up_politely_when_there_is_no_text(window):  # noqa: F811
    window.ctx.ocr = SlowOcr()
    window.hover.tracker._detector = FakeDetector([])
    window.hover.start(FakeTarget())
    _run_background(window)
    settle(window, scans=10)
    assert "No Japanese text found yet" in _notice(window)
    assert window.hover._hide_notice.isActive()


def test_notice_goes_away_when_hover_stops(window):  # noqa: F811
    window.ctx.ocr = SlowOcr()
    window.hover.start(FakeTarget())
    window.hover.stop()
    _run_background(window)  # the model finishing later must not bring it back
    assert _notice(window) is None


def test_notice_hides_while_the_game_is_minimised(window):  # noqa: F811
    window.ctx.ocr = SlowOcr()
    target = FakeTarget()
    window.hover.start(target)
    target._rect = None
    _run_background(window)
    assert _notice(window) is None


def test_app_icon_is_packaged(qapp):  # noqa: F811
    from kanjilens.ui import theme

    sizes = {(s.width(), s.height()) for s in theme.app_icon().availableSizes()}
    assert sizes >= {(16, 16), (32, 32), (256, 256)}


def test_notice_follows_the_game_while_the_model_loads(window):  # noqa: F811
    window.ctx.ocr = SlowOcr()
    target = FakeTarget()
    window.hover.start(target)
    target._rect = QRect(0, 50, 600, 300)
    window.hover.scan()
    assert target._rect.contains(window.hover.loading.geometry())
    target._rect = None  # minimised
    window.hover.scan()
    assert _notice(window) is None


def test_notice_makes_way_for_the_scan_without_capture_exclusion(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr("kanjilens.ui.hover_session.CAPTURE_EXCLUSION", False)
    window.ctx.ocr = SlowOcr()
    window.hover.start(FakeTarget())
    assert _notice(window) == "Loading the text reader…"
    assert not window.hover._can_capture_now()
    _run_background(window)
    assert _notice(window) is None and window.hover._can_capture_now()
    settle(window, scans=3)
    assert window.hover._frame is not None


def test_late_scan_of_an_earlier_session_is_ignored(window):  # noqa: F811
    window.hover.start(FakeTarget())
    window.background.wait()  # finished, its result not delivered yet
    window.hover.start(FakeTarget(QRect(0, 0, 900, 500)))
    for _ in range(5):
        QApplication.processEvents()
    assert window.hover._frame is None and not window.hover._busy
    settle(window, scans=3)
    assert window.hover._frame.rect == QRect(0, 0, 900, 500)
