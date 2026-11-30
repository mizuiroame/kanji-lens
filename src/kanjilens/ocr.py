"""Japanese OCR via manga-ocr (optional dependency, loaded lazily)."""

from __future__ import annotations

import logging
import re
import threading

from PIL import Image

from .ocr_prep import split_lines

log = logging.getLogger(__name__)

_WHITESPACE = re.compile(r"\s+")


class OcrUnavailable(RuntimeError):
    pass


def is_available() -> bool:
    try:
        import manga_ocr  # noqa: F401
    except ImportError:
        return False
    return True


class OcrEngine:
    """Wraps MangaOcr. The model (~450 MB) downloads on first use, then is cached."""

    def __init__(self) -> None:
        self._model = None
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()

    def _ensure_model(self):
        with self._lock:
            if self._model is None:
                try:
                    from manga_ocr import MangaOcr
                except ImportError as exc:
                    raise OcrUnavailable(
                        "OCR is not installed. Run: pip install 'kanjilens[ocr]'"
                    ) from exc
                log.info("loading manga-ocr model (first run downloads it)")
                self._model = MangaOcr()
            return self._model

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def warm_up(self) -> None:
        self._ensure_model()

    def read(self, image: Image.Image) -> str:
        if image.width < 4 or image.height < 4:
            return ""
        model = self._ensure_model()
        pieces = split_lines(image) or [image]
        return self._recognize(model, pieces)

    def read_line(self, crop: Image.Image, vertical: bool = False) -> str:
        """Read one detected line (see scene.lines for why it's chunked)."""
        if crop.width < 4 or crop.height < 4:
            return ""
        from .scene.lines import line_pieces

        return self._recognize(self._ensure_model(), line_pieces(crop, vertical))

    def _recognize(self, model, pieces: list[Image.Image]) -> str:
        with self._infer_lock:  # one MangaOcr instance: never run two inferences at once
            return "".join(_WHITESPACE.sub("", model(piece.convert("RGB"))) for piece in pieces)
