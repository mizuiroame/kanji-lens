"""Frozen full-screen screenshot on which the user drags the region to read."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QScreen
from PySide6.QtWidgets import QVBoxLayout, QWidget
from PIL import Image

from .image_canvas import ImageCanvas


class RegionOverlay(QWidget):
    regionSelected = Signal(object, object)  # (PIL image, Region)

    def __init__(self, image: Image.Image, screen: QScreen) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._image = image
        self.canvas = ImageCanvas(self, hint="Drag around the Japanese text  ·  Esc / right-click to cancel")
        self.canvas.set_image(image)
        self.canvas.regionSelected.connect(self._done)
        self.canvas.cancelled.connect(self.close)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.canvas)
        self.setGeometry(screen.geometry())

    def show_and_focus(self) -> None:
        self.showFullScreen()
        self.activateWindow()
        self.canvas.setFocus()

    def _done(self, region) -> None:
        self.regionSelected.emit(self._image, region)
        self.close()
