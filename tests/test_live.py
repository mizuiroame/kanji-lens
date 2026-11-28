import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image, ImageDraw
from PySide6.QtWidgets import QApplication

from kanjilens.capture.live import ChangeDetector
from kanjilens.capture.screen import CaptureError, image_region_to_logical
from kanjilens.config import Region, Settings
from kanjilens.reader import Reader
from kanjilens.ui.live import LiveController
from kanjilens.ui.main_window import AppContext, MainWindow

from .test_ui import FakeOcr


def text_box(n_glyphs: int, size=(400, 80)) -> Image.Image:
    """A dark dialogue box with ``n_glyphs`` light 'characters' typed so far."""
    img = Image.new("RGB", size, (15, 15, 30))
    draw = ImageDraw.Draw(img)
    for i in range(n_glyphs):
        draw.rectangle((10 + i * 24, 25, 28 + i * 24, 55), fill=(240, 240, 240))
    return img


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


# --- change detection ------------------------------------------------------------
def test_reads_only_after_text_settles():
    det = ChangeDetector(stable_frames=2)
    frames = [text_box(3), text_box(6), text_box(9), text_box(9), text_box(9), text_box(9)]
    assert [det.feed(f) for f in frames] == [False, False, False, False, True, False]


def test_reads_again_when_text_changes():
    det = ChangeDetector(stable_frames=1)
    results = [det.feed(f) for f in (text_box(5), text_box(5), text_box(5), text_box(8), text_box(8))]
    assert results == [False, True, False, False, True]


def test_same_text_after_a_flash_is_not_reread():
    det = ChangeDetector(stable_frames=1)
    assert [det.feed(text_box(5)) for _ in range(2)] == [False, True]
    det.feed(text_box(0))  # box flashes empty
    assert [det.feed(text_box(5)) for _ in range(2)] == [False, False]


def test_blinking_cursor_is_not_a_change():
    det = ChangeDetector(stable_frames=1)
    base = text_box(8)
    blink = base.copy()
    ImageDraw.Draw(blink).polygon([(380, 60), (392, 60), (386, 70)], fill=(240, 240, 240))  # ▼ indicator
    results = [det.feed(f) for f in (base, blink, base, blink, base)]
    assert results == [False, True, False, False, False]  # read once; blinking doesn't reset or re-read


def test_thin_text_line_change_is_detected():
    def line(text_width):
        img = Image.new("RGB", (716, 66), (11, 15, 42))
        draw = ImageDraw.Draw(img)
        for x in range(10, text_width, 30):  # thin strokes like 26pt kana on a big box
            draw.line((x, 20, x + 12, 46), fill="white", width=2)
            draw.line((x + 12, 20, x, 46), fill="white", width=2)
        return img

    det = ChangeDetector(stable_frames=1)
    assert [det.feed(line(300)) for _ in range(2)] == [False, True]
    assert [det.feed(line(600)) for _ in range(2)] == [False, True]


def test_empty_or_black_area_is_ignored():
    det = ChangeDetector(stable_frames=1)
    assert not any(det.feed(Image.new("RGB", (300, 60), "black")) for _ in range(4))


def test_reset_forgets_history():
    det = ChangeDetector(stable_frames=1)
    det.feed(text_box(4)); det.feed(text_box(4))
    det.reset()
    assert [det.feed(text_box(4)) for _ in range(2)] == [False, True]


def test_hidpi_region_mapping():
    assert image_region_to_logical(Region(300, 150, 600, 90), 3840, 1920) == Region(150, 75, 300, 45)
    assert image_region_to_logical(Region(10, 10, 50, 50), 1920, 1920) == Region(10, 10, 50, 50)


# --- controller ----------------------------------------------------------------------
def test_controller_emits_settled_frames_and_respects_busy(qapp):
    frames = iter([text_box(2), text_box(4), text_box(4), text_box(4), text_box(4)])
    ctrl = LiveController(interval_ms=1000)
    got = []
    ctrl.frameReady.connect(got.append)
    ctrl.start(lambda: next(frames))
    assert ctrl.running
    ctrl.tick(); ctrl.tick()
    ctrl.set_busy(True)
    ctrl.tick()  # skipped while OCR is running: frame not consumed
    ctrl.set_busy(False)
    ctrl.tick(); ctrl.tick()
    assert len(got) == 1
    ctrl.stop()
    assert not ctrl.running


def test_controller_stops_after_repeated_capture_errors(qapp):
    def broken():
        raise CaptureError("screen gone")

    ctrl = LiveController(interval_ms=1000)
    errors = []
    ctrl.failed.connect(errors.append)
    ctrl.start(broken)
    for _ in range(5):
        ctrl.tick()
    assert errors == ["screen gone"] and not ctrl.running


# --- full session ------------------------------------------------------------------------
@pytest.fixture
def window(qapp, tokenizer, known, dictionary, monkeypatch):
    monkeypatch.setattr("kanjilens.config.save", lambda settings, path=None: None)
    settings = Settings(watch_screenshots=False, live_region=Region(0, 0, 400, 80), live_screen="")
    win = MainWindow(AppContext(Reader(tokenizer, known, dictionary), known, FakeOcr("日本に行きたい"), settings))
    yield win
    win.live.stop()
    win.background.wait()
    win.close()


def _drain(win):
    win.background.wait()
    for _ in range(5):
        QApplication.processEvents()


def test_live_session_reads_settled_text_into_overlay(window, monkeypatch):
    frames = [text_box(3), text_box(6), text_box(6), text_box(6), text_box(6)]
    monkeypatch.setattr("kanjilens.capture.screen.is_wayland", lambda: False)
    monkeypatch.setattr("kanjilens.capture.screen.grab_region_qt", lambda scr, region: frames.pop(0) if frames else text_box(6))
    window.live.start()
    assert window.live.active and window.live.overlay.isVisible()
    for _ in range(5):
        window.live.controller.tick()
        _drain(window)
    overlay_text = "".join(aw.word.surface for aw in window.live.overlay.ruby.words())
    assert overlay_text == "日本に行きたい"
    assert window.source.toPlainText() == "日本に行きたい"  # main window mirrors it
    assert window.ctx.ocr.calls == [(400, 80)]  # read once, not every frame


def test_known_toggle_in_main_window_updates_overlay(window, monkeypatch):
    monkeypatch.setattr("kanjilens.capture.screen.is_wayland", lambda: False)
    monkeypatch.setattr("kanjilens.capture.screen.grab_region_qt", lambda scr, region: text_box(6))
    window.live.start()
    window.show_text("日本に行きたい")
    index = next(i for i, aw in enumerate(window.current_analysis().words) if aw.word.lemma == "行く")
    window.toggle_known(index)
    assert window.live.overlay.ruby.words()[index].known


def test_live_without_region_asks_for_one(window, monkeypatch):
    window.ctx.settings = window.ctx.settings.with_changes(live_region=None)
    asked = []
    monkeypatch.setattr(window, "select_screen_region", lambda cb: asked.append(cb))
    window.live.toggle()
    assert asked and not window.live.active


def test_live_refuses_wayland_with_clear_message(window, monkeypatch):
    monkeypatch.setattr("kanjilens.capture.screen.is_wayland", lambda: True)
    window.live.start()
    assert not window.live.active
    assert "Wayland" in window.statusBar().currentMessage()


def test_closing_overlay_stops_live(window, monkeypatch):
    monkeypatch.setattr("kanjilens.capture.screen.is_wayland", lambda: False)
    monkeypatch.setattr("kanjilens.capture.screen.grab_region_qt", lambda scr, region: text_box(6))
    window.live.start()
    window.live.overlay.close()
    assert not window.live.active and not window.live.controller.running


def test_word_click_in_overlay_opens_dictionary_popup(window, monkeypatch):
    monkeypatch.setattr("kanjilens.capture.screen.is_wayland", lambda: False)
    monkeypatch.setattr("kanjilens.capture.screen.grab_region_qt", lambda scr, region: text_box(6))
    window.live.start()
    window.show_text("日本に行きたい")
    window.live.overlay.ruby.wordActivated.emit(0)
    assert window.live.overlay.popup.isVisible()
    assert "Japan" in window.live.overlay.popup.browser.toPlainText()
