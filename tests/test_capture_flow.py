"""CaptureFlow: text from the clipboard, images and new Steam screenshots."""

from PIL import Image
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtWidgets import QApplication

from .test_ui import FakeOcr, qapp, window  # noqa: F401 - fixtures


def _status(win):
    return win.statusBar().currentMessage()


def _settle(win):
    win._bg.wait()
    for _ in range(3):
        QApplication.processEvents()


def test_pasted_text_is_read(window, monkeypatch):  # noqa: F811
    clipboard = QGuiApplication.clipboard()
    monkeypatch.setattr(clipboard, "image", lambda: QImage())
    monkeypatch.setattr(clipboard, "text", lambda: "  日本に行きたい  ")
    window.paste()
    assert window.source.toPlainText() == "日本に行きたい" and window.current_analysis().text == "日本に行きたい"


def test_pasted_image_is_shown_to_draw_a_box_on(window, monkeypatch):  # noqa: F811
    picture = QImage(30, 20, QImage.Format.Format_RGB32)
    picture.fill(0xFFFFFF)
    monkeypatch.setattr(QGuiApplication.clipboard(), "image", lambda: picture)
    window.paste()
    assert window.canvas.image().size == (30, 20) and _status(window).startswith("Image pasted")


def test_an_image_that_cannot_be_opened(window, tmp_path):  # noqa: F811
    bad = tmp_path / "bad.png"
    bad.write_text("not an image")
    assert not window.load_image(bad)
    assert _status(window).startswith("Could not open bad.png")


def test_a_box_drawn_on_the_picture_is_read_and_remembered(window, monkeypatch):  # noqa: F811
    from kanjilens.config import Region

    monkeypatch.setattr("kanjilens.config.save", lambda settings, path=None: None)
    window.show_picture(Image.new("RGB", (200, 100), "white"))
    window.ctx.ocr = FakeOcr("猫が好き")
    window._on_canvas_region(Region(10, 10, 50, 40))
    _settle(window)
    assert window.ctx.settings.fixed_region == Region(10, 10, 50, 40) and window.ctx.ocr.calls == [(50, 40)]
    assert window.current_analysis().text == "猫が好き"


def test_a_box_without_text_says_so(window):  # noqa: F811
    window.ctx.ocr = FakeOcr("")
    window.run_ocr(Image.new("RGB", (20, 20)))
    _settle(window)
    assert _status(window).startswith("No text found")


def test_fixed_region_without_a_box_yet(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr("kanjilens.config.save", lambda settings, path=None: None)
    window.capture.set_fixed(True)
    assert window.ctx.settings.use_fixed_region and _status(window).startswith("Drag a box once")


def test_new_screenshots_are_loaded(window, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr("kanjilens.config.save", lambda settings, path=None: None)
    monkeypatch.setattr("kanjilens.ui.capture_flow.screenshot_dirs", list)
    window.capture.set_watching(True)
    assert window.ctx.settings.watch_screenshots and _status(window).startswith("No Steam screenshot folder")
    shot = tmp_path / "shot.png"
    Image.new("RGB", (64, 48), "white").save(shot)
    monkeypatch.setattr(window.capture._watcher, "poll", lambda: [shot])
    window.capture._poll_screenshots()
    assert window.canvas.image().size == (64, 48)
    window.capture.set_watching(False)
    assert not window.ctx.settings.watch_screenshots and window.capture._watcher is None
