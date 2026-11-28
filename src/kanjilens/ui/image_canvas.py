"""Show a screenshot and let the user drag (mouse or touchscreen) a box to OCR."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget
from PIL import Image

from ..config import Region
from . import theme

MIN_DRAG_PX = 6


def pil_to_qimage(image: Image.Image) -> QImage:
    rgba = image.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    qimg = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
    return qimg.copy()  # detach from the Python buffer


class ImageCanvas(QWidget):
    regionSelected = Signal(object)  # Region in image pixel coordinates
    cancelled = Signal()

    def __init__(self, parent: QWidget | None = None, hint: str = "Drag a box around the text") -> None:
        super().__init__(parent)
        self._image: Image.Image | None = None
        self._pixmap: QPixmap | None = None
        self._origin: QPointF | None = None
        self._current: QPointF | None = None
        self._last_region: Region | None = None
        self._hint = hint
        self.setMinimumSize(160, 100)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, False)  # touch arrives as synthesized mouse

    def set_image(self, image: Image.Image | None) -> None:
        self._image = image
        self._pixmap = QPixmap.fromImage(pil_to_qimage(image)) if image is not None else None
        self._origin = self._current = None
        self.update()

    def image(self) -> Image.Image | None:
        return self._image

    def show_region(self, region: Region | None) -> None:
        self._last_region = region
        self.update()

    # --- coordinate mapping ---------------------------------------------
    def _target_rect(self) -> QRectF:
        if self._pixmap is None:
            return QRectF()
        pw, ph = self._pixmap.width(), self._pixmap.height()
        scale = min(self.width() / pw, self.height() / ph)
        w, h = pw * scale, ph * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _to_image(self, point: QPointF) -> QPointF:
        target = self._target_rect()
        scale = self._pixmap.width() / target.width()
        x = min(max(point.x() - target.x(), 0), target.width()) * scale
        y = min(max(point.y() - target.y(), 0), target.height()) * scale
        return QPointF(x, y)

    def _to_widget(self, region: Region) -> QRectF:
        target = self._target_rect()
        scale = target.width() / self._pixmap.width()
        return QRectF(target.x() + region.x * scale, target.y() + region.y * scale, region.width * scale, region.height * scale)

    # --- painting --------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.INK))
        if self._pixmap is None:
            painter.setPen(QColor(theme.PAPER_DIM))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No screenshot yet")
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(self._target_rect(), self._pixmap, QRectF(self._pixmap.rect()))
        selection = self._selection_rect()
        box = selection or (self._to_widget(self._last_region) if self._last_region else None)
        if box is not None:
            shade = QColor(0, 0, 0, 120)
            outer = self._target_rect()
            painter.fillRect(QRectF(outer.left(), outer.top(), outer.width(), box.top() - outer.top()), shade)
            painter.fillRect(QRectF(outer.left(), box.bottom(), outer.width(), outer.bottom() - box.bottom()), shade)
            painter.fillRect(QRectF(outer.left(), box.top(), box.left() - outer.left(), box.height()), shade)
            painter.fillRect(QRectF(box.right(), box.top(), outer.right() - box.right(), box.height()), shade)
            painter.setPen(QPen(QColor(theme.SEAL), 2, Qt.PenStyle.SolidLine if selection else Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(box)
        elif self._hint:
            painter.setPen(QColor(theme.PAPER))
            painter.fillRect(QRect(0, 0, self.width(), 34), QColor(20, 20, 26, 200))
            painter.drawText(QRect(0, 0, self.width(), 34), Qt.AlignmentFlag.AlignCenter, self._hint)

    def _selection_rect(self) -> QRectF | None:
        if self._origin is None or self._current is None:
            return None
        return QRectF(self._origin, self._current).normalized()

    # --- interaction -----------------------------------------------------
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._pixmap is None:
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._origin = self._current = None
            self.update()
            self.cancelled.emit()
            return
        self._origin = self._current = event.position()
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._origin is not None:
            self._current = event.position()
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        selection = self._selection_rect()
        self._origin = self._current = None
        if selection is None or self._pixmap is None:
            return
        if selection.width() < MIN_DRAG_PX or selection.height() < MIN_DRAG_PX:
            self.update()
            return
        a, b = self._to_image(selection.topLeft()), self._to_image(selection.bottomRight())
        region = Region(int(a.x()), int(a.y()), int(b.x() - a.x()), int(b.y() - a.y()))
        self._last_region = region
        self.update()
        if region.is_valid():
            self.regionSelected.emit(region)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._origin = self._current = None
            self.cancelled.emit()
        else:
            super().keyPressEvent(event)


def crop(image: Image.Image, region: Region) -> Image.Image:
    box = (
        max(0, region.x),
        max(0, region.y),
        min(image.width, region.x + region.width),
        min(image.height, region.y + region.height),
    )
    return image.crop(box)
