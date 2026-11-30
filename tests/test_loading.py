"""The notice over the game between choosing a window and the first text, and the app icon."""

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

    def warm_up(self):
        if self.error:
            raise RuntimeError(self.error)
        self._model = object()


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
