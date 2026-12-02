"""Getting text in from pictures: a box on the screen, an image opened or pasted, new Steam screenshots."""

from __future__ import annotations

from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image
from PySide6.QtCore import QBuffer, QIODevice, QObject, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog

from ..capture import screen
from ..capture.steam import screenshot_dirs
from ..capture.watcher import ScreenshotWatcher
from ..config import Region
from .image_canvas import crop
from .region_overlay import RegionOverlay

if TYPE_CHECKING:
    from .main_window import MainWindow

WATCH_INTERVAL_MS = 1000
HIDE_BEFORE_CAPTURE_MS = 250
IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.webp *.bmp)"


class CaptureFlow(QObject):
    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        self._overlay: RegionOverlay | None = None
        self._watcher: ScreenshotWatcher | None = None
        self._ocr_generation = 0
        self._region_callback = None
        self._watch_timer = QTimer(self, interval=WATCH_INTERVAL_MS, timeout=self._poll_screenshots)

    # --- a box on the screen -------------------------------------------------------
    def select_screen_region(self, callback) -> None:
        """Freeze the screen and let the user drag a box.

        ``callback(image, region, screen)`` receives it; None means "OCR it once".
        """
        self._region_callback = callback
        self.window.hide()
        QTimer.singleShot(HIDE_BEFORE_CAPTURE_MS, self._grab_and_select)

    def _grab_and_select(self) -> None:
        target = self.window.screen() or QGuiApplication.primaryScreen()
        if screen.is_wayland():
            # External tools can take seconds (or hang); keep the UI responsive.
            self.window.background.run(screen.grab_with_tool, lambda image: self._show_overlay(image, target), self._capture_failed)
            return
        try:
            image = screen.grab_with_qt(target)
        except screen.CaptureError as exc:
            self._capture_failed(str(exc))
            return
        self._show_overlay(image, target)

    def _capture_failed(self, message: str) -> None:
        self._restore_after_capture()
        self.window.status(message)

    def _show_overlay(self, image: Image.Image, target) -> None:
        self._overlay = RegionOverlay(image, target)
        callback = self._region_callback
        if callback is None:
            self._overlay.regionSelected.connect(self._on_overlay_region)
        else:
            self._overlay.regionSelected.connect(lambda img, region: callback(img, region, target))
        self._overlay.destroyed.connect(self._restore_after_capture)
        self._overlay.show_and_focus()

    def _restore_after_capture(self) -> None:
        self._overlay = None
        if self.window.panel.visible:
            self.window.showMinimized()  # the game panel stands in for it
            return
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def _on_overlay_region(self, image: Image.Image, region: Region) -> None:
        self.window.show_picture(image)
        self.on_canvas_region(region)

    # --- images ----------------------------------------------------------------------
    def open_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self.window, "Open screenshot", str(Path.home()), IMAGE_FILTER)
        if path:
            self.load_image(Path(path))

    def load_image(self, path: Path) -> bool:
        try:
            with Image.open(path) as img:
                image = img.copy()
        except OSError as exc:
            self.window.status(f"Could not open {path.name}: {exc}")
            return False
        self.window.show_picture(image)
        s = self.window.ctx.settings
        if s.use_fixed_region and s.fixed_region:
            self.window.canvas.show_region(s.fixed_region)
            self.run_ocr(crop(image, s.fixed_region))
        else:
            self.window.status(f"Loaded {path.name} — drag a box around the text")
        return True

    def paste(self) -> None:
        clip = QGuiApplication.clipboard()
        qimage = clip.image()
        if not qimage.isNull():
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            qimage.save(buffer, "PNG")
            with Image.open(BytesIO(bytes(buffer.data()))) as img:
                self.window.show_picture(img.copy())
            self.window.status("Image pasted — drag a box around the text")
            return
        text = clip.text().strip()
        if text:
            self.window.source.setPlainText(text)
            self.window.analyze(text)

    def on_canvas_region(self, region: Region) -> None:
        image = self.window.canvas.image()
        if image is None:
            return
        self.window.update_settings(fixed_region=region)  # remembered for 'Fixed region' mode
        self.run_ocr(crop(image, region))

    def run_ocr(self, image: Image.Image, on_text: Callable[[str], None] | None = None,
                on_error: Callable[[str], None] | None = None) -> None:
        """OCR in the background. Default handlers show the text in the window."""
        self._ocr_generation += 1
        generation = self._ocr_generation

        def done(text: str) -> None:
            if generation != self._ocr_generation:
                # Superseded by a newer capture: drop the stale text, but still
                # tell a custom caller the job is over (live mode waits on it).
                if on_text is not None:
                    on_text("")
                return
            (on_text or self._on_ocr_text)(text)

        def failed(message: str) -> None:
            self.window.status(f"OCR failed: {message}")
            if on_error is not None:
                on_error(message)

        self.window.status("Reading text… (the first OCR loads the model, ~10 s)")
        ocr = self.window.ctx.ocr
        self.window.background.run(lambda: ocr.read(image), done, failed)

    def _on_ocr_text(self, text: str) -> None:
        if not text:
            self.window.status("No text found in that box — try a tighter selection")
            return
        self.window.source.setPlainText(text)
        self.window.analyze(text)

    # --- screenshot watching ------------------------------------------------------------
    def set_watching(self, enabled: bool) -> None:
        settings = self.window.ctx.settings
        if enabled:
            folders = [Path(d) for d in settings.screenshot_dirs] or screenshot_dirs()
            if not folders:
                self.window.status("No Steam screenshot folder found — set one in settings.json (screenshot_dirs)")
            self._watcher = ScreenshotWatcher(folders)
            self._watch_timer.start()
        else:
            self.stop()
        if enabled != settings.watch_screenshots:
            self.window.update_settings(watch_screenshots=enabled)

    def stop(self) -> None:
        self._watch_timer.stop()
        self._watcher = None

    def _poll_screenshots(self) -> None:
        if self._watcher is None:
            return
        fresh = self._watcher.poll()
        if fresh and self.load_image(fresh[-1]):
            self.window.raise_()

    def set_fixed(self, enabled: bool) -> None:
        window = self.window
        window.update_settings(use_fixed_region=enabled)
        window.canvas.show_region(window.ctx.settings.fixed_region if enabled else None)
        if enabled and window.ctx.settings.fixed_region is None:
            window.status("Drag a box once; it will be reused for every new screenshot")
