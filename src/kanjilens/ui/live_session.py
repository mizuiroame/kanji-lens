"""Live mode: watch a screen area, OCR it when the text settles, show it in the overlay.

The overlay mirrors the main window's current analysis, so known-word toggles,
the dictionary and the sentence breakdown all stay in sync in both places.
"""

from __future__ import annotations

import logging
import sys
from typing import TYPE_CHECKING

from PIL import Image
from PySide6.QtCore import QObject, QPoint, QRect
from PySide6.QtGui import QGuiApplication, QScreen

from ..capture import screen as screen_capture
from ..config import Region
from . import detail_html
from .live import LiveController
from .live_overlay import LiveOverlay

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

OVERLAY_STEP_PT, OVERLAY_MIN_PT, OVERLAY_MAX_PT = 2, 12, 72


def find_screen(name: str) -> QScreen:
    for candidate in QGuiApplication.screens():
        if candidate.name() == name:
            return candidate
    return QGuiApplication.primaryScreen()


def global_rect(target: QScreen, region: Region) -> QRect:
    origin = target.geometry().topLeft()
    return QRect(origin.x() + region.x, origin.y() + region.y, region.width, region.height)


class LiveSession(QObject):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.window = window
        settings = window.ctx.settings
        self.controller = LiveController(settings.live_interval_ms, self)
        self.controller.frameReady.connect(self._on_frame)
        self.controller.failed.connect(self._on_failed)
        self.overlay: LiveOverlay | None = None
        self._screen: QScreen | None = None
        self._last_text = ""
        window.analysisChanged.connect(self._mirror)

    @property
    def active(self) -> bool:
        return self.overlay is not None

    # --- lifecycle -----------------------------------------------------------
    def toggle(self) -> None:
        if self.active:
            self.stop()
        else:
            self.start()

    def start(self) -> None:
        settings = self.window.ctx.settings
        if settings.live_region is None or not settings.live_region.is_valid():
            self.pick_region()
            return
        if screen_capture.is_wayland():
            self.window.status("Live mode needs Windows or an X11 session (Wayland blocks continuous capture). "
                               "On Steam Deck use Desktop Mode, which runs X11.")
            return
        self._screen = find_screen(settings.live_screen)
        self._ensure_overlay()
        self.controller.start(lambda: screen_capture.grab_region_qt(self._screen, settings.live_region))
        self.window.status("Live mode on — text in the watched area is read automatically", 5000)

    def stop(self) -> None:
        self.controller.stop()
        if self.overlay is not None:
            overlay, self.overlay = self.overlay, None
            overlay.closed.disconnect(self.stop)
            overlay.close()
            overlay.deleteLater()

    def pick_region(self) -> None:
        self.controller.stop()
        if self.overlay is not None:
            self.overlay.hide()
        self.window.select_screen_region(self._on_region_picked)

    def _on_region_picked(self, image: Image.Image, region: Region, target: QScreen) -> None:
        logical = screen_capture.image_region_to_logical(region, image.width, target.geometry().width())
        self.window.update_settings(live_region=logical, live_screen=target.name(), overlay_pos=None)
        if self.overlay is not None:
            self.overlay.show()
        self.start()

    # --- overlay -------------------------------------------------------------
    def _ensure_overlay(self) -> None:
        settings = self.window.ctx.settings
        if self.overlay is None:
            overlay = LiveOverlay(settings.overlay_font_size)
            overlay.ruby.set_show_jlpt(settings.show_jlpt_colors)
            overlay.ruby.set_show_ruby(settings.show_furigana)
            overlay.pauseToggled.connect(self._set_paused)
            overlay.pickRegionRequested.connect(self.pick_region)
            overlay.openMainRequested.connect(self._open_main)
            overlay.closed.connect(self.stop)
            overlay.sizeStepped.connect(self._step_size)
            overlay.moved.connect(lambda pos: self.window.update_settings(overlay_pos=(pos.x(), pos.y())))
            overlay.ruby.wordActivated.connect(self._show_word_popup)
            overlay.ruby.wordContextRequested.connect(self.window.word_menu)
            self.overlay = overlay
        region_rect = global_rect(self._screen, settings.live_region)
        if settings.overlay_pos is not None:
            self.overlay.resize(max(region_rect.width(), self.overlay.minimumWidth()), self.overlay.height())
            self.overlay.move(QPoint(*settings.overlay_pos))
        else:
            self.overlay.place_near(region_rect)
        self.overlay.set_paused(False)
        self.overlay.show()
        excluded = screen_capture.exclude_from_capture(int(self.overlay.winId()))
        if not excluded and self.overlay.frameGeometry().intersects(region_rect):
            # Without capture exclusion we'd OCR our own panel: keep it clear of the area.
            self.overlay.place_near(region_rect)
        self._mirror()

    def _mirror(self) -> None:
        if self.overlay is None:
            return
        analysis = self.window.current_analysis()
        self.overlay.set_words(list(analysis.words) if analysis else [])

    def _step_size(self, direction: int) -> None:
        size = min(OVERLAY_MAX_PT, max(OVERLAY_MIN_PT, self.window.ctx.settings.overlay_font_size + direction * OVERLAY_STEP_PT))
        self.window.update_settings(overlay_font_size=size)
        if self.overlay is not None:
            self.overlay.ruby.set_font_size(size)

    def _set_paused(self, paused: bool) -> None:
        if paused:
            self.controller.stop()
        else:
            self.start()
        if self.overlay is not None:
            self.overlay.set_paused(paused)

    def _open_main(self) -> None:
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def _show_word_popup(self, index: int) -> None:
        detail = self.window.word_detail(index)
        if detail is None or self.overlay is None:
            return
        known = self.window.ctx.known
        html = detail_html.word_html(detail, known.is_word_known(detail.word.lemma), set(known.kanji()))
        rect = self.overlay.ruby.word_rect(index)
        anchor = self.overlay.ruby.mapToGlobal(rect.bottomLeft().toPoint()) if rect else self.overlay.pos()
        self.overlay.popup.show_html(html, anchor + QPoint(0, 6))
        self.window.show_word(index)  # keep the main window in sync too

    # --- frames ------------------------------------------------------------------
    def _on_frame(self, image: Image.Image) -> None:
        if self.overlay is not None:
            self.overlay.set_status("reading")
        self.controller.set_busy(True)
        self.window.run_ocr(image, on_text=self._on_text, on_error=self._on_ocr_error)

    def _on_text(self, text: str) -> None:
        self.controller.set_busy(False)
        if self.overlay is not None:
            self.overlay.set_status("live")
        if not text or text == self._last_text:
            return
        self._last_text = text
        self.window.show_text(text)

    def _on_ocr_error(self, message: str) -> None:
        self.controller.set_busy(False)
        if self.overlay is not None:
            self.overlay.set_status("error", message[:60])

    def _on_failed(self, message: str) -> None:
        if self.overlay is not None:
            self.overlay.set_status("error", "capture failed")
        self.window.status(f"Live capture stopped: {message}")


def live_supported() -> bool:
    return sys.platform == "win32" or not screen_capture.is_wayland()
