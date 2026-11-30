"""Draw the app icon (a lens over 字) into src/kanjilens/assets. Run after changing the design."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QTransform

from kanjilens.ui import theme

ASSETS = Path(__file__).resolve().parent.parent / "src" / "kanjilens" / "assets"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
CANVAS = 256.0


def draw(size: int) -> QImage:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / CANVAS, size / CANVAS)
    small = size <= 32  # thicker strokes so it stays readable
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(theme.INK))
    p.drawRoundedRect(QRectF(4, 4, 248, 248), 52, 52)

    ring = 22 if small else 16
    p.setPen(QPen(QColor(theme.SEAL), ring * 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(184, 184), QPointF(220, 220))
    p.setPen(QPen(QColor(theme.SEAL), ring))
    p.setBrush(QColor(theme.INK_RAISED))
    p.drawEllipse(QPointF(116, 116), 88, 88)

    font = theme.japanese_font(100)
    font.setWeight(font.Weight.Black if small else font.Weight.Bold)
    glyph = QPainterPath()
    glyph.addText(0, 0, font, "字")
    box = glyph.boundingRect()
    scale = 108 / max(box.width(), box.height())
    centred = QTransform().translate(116, 116).scale(scale, scale).translate(-box.center().x(), -box.center().y())
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(theme.PAPER))
    p.drawPath(centred.map(glyph))
    p.end()
    return image


def to_pil(image: QImage) -> Image.Image:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return Image.open(io.BytesIO(bytes(buffer.data())))


def main() -> None:
    app = QGuiApplication([])
    ASSETS.mkdir(parents=True, exist_ok=True)
    images = [to_pil(draw(size)) for size in SIZES]
    images[-1].save(ASSETS / "kanjilens.png")
    images[-1].save(ASSETS / "kanjilens.ico", sizes=[(s, s) for s in SIZES], append_images=images[:-1])
    del app


if __name__ == "__main__":
    main()
