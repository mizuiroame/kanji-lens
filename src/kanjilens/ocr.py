"""Japanese OCR: manga-ocr on ONNX Runtime (reader_onnx), on the graphics card through DirectML when there is one.

The model (~440 MB) is downloaded once from KanjiLens' releases (``kanjilens setup`` or the first start)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence

from PIL import Image

from . import cat_download
from .cat_download import RemoteFile, RemoteModel
from .reader_beam import Reading

log = logging.getLogger(__name__)

BATCH_PIECES = 16  # pieces read at once; bounds the memory taken from the game
MIN_CROP_PX = 4
READER = RemoteModel(
    "reader",
    (
        RemoteFile("reader-encoder_model.onnx", "encoder_model.onnx", 343377067,
                   "df35f64c2400ea860c70a2d06f2a1f99892374a78c89fcf35308076557a3863f"),
        RemoteFile("reader-decoder_cross.onnx", "decoder_cross.onnx", 9455375,
                   "13ae99ba1e241a1ddb8f12a3734ebba364946d32ba92a151a2ce23562bdcbb9b"),
        RemoteFile("reader-decoder_step.onnx", "decoder_step.onnx", 89043849,
                   "4c906cc6b4c7fc5943206e5c79a726b8052fef687f676d01deb6473be9b8c582"),
        RemoteFile("reader-vocab.txt", "vocab.txt", 24072,
                   "344fbb6b8bf18c57839e924e2c9365434697e0227fac00b88bb4899b78aa594d"),
    ),
    base_url="https://github.com/mizuiroame/kanji-lens/releases/download/reader-1/",
    folder="reader-1",
    marker="encoder_model.onnx",
)


class OcrUnavailable(RuntimeError):
    pass


def is_available() -> bool:
    from importlib.util import find_spec

    return find_spec("onnxruntime") is not None


def _too_small(image: Image.Image) -> bool:
    return image.width < MIN_CROP_PX or image.height < MIN_CROP_PX


def install(progress: Callable[[int, int], None] = lambda done, total: None) -> None:
    """Download the model (once)."""
    cat_download.install(READER, progress)


def _joined(readings: Sequence[Reading]) -> str:
    return "".join(reading.text for reading in readings)


class OcrEngine:
    def __init__(self, use_gpu: bool = True) -> None:
        self._use_gpu = use_gpu
        self._model = None
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()

    def _ensure_model(self, download: bool = True):
        with self._lock:
            if self._model is None:
                if not is_available():
                    raise OcrUnavailable("OCR is not installed. Run: pip install 'kanjilens[ocr]'")
                if not self.is_cached():
                    if not download:
                        raise OcrUnavailable("the text reader isn't downloaded yet")
                    log.info("downloading the text reader (once, ~440 MB)")
                    install()
                self._model = self._load()
                log.info("text reader running on %s", self.device)
            return self._model

    def _load(self):
        from .reader_onnx import OnnxReader

        folder = cat_download.model_dir(READER)
        try:
            return OnnxReader(folder, self._use_gpu)
        except Exception as exc:
            if not self._use_gpu:
                raise
            log.warning("the graphics card can't be used, reading on the CPU: %s", exc)
            self._use_gpu = False
            return OnnxReader(folder, use_gpu=False)

    def is_cached(self) -> bool:
        """Downloaded: it can be loaded without internet."""
        return cat_download.is_installed(READER)

    @property
    def loaded(self) -> bool:
        return self._model is not None

    @property
    def device(self) -> str:
        """What the model runs on, for people."""
        return getattr(self._model, "device", "CPU")

    def warm_up(self, download: bool = True) -> None:
        """``download=False``: only from disk, for loading it ahead without anybody waiting."""
        self._ensure_model(download)

    def read(self, image: Image.Image) -> str:
        if _too_small(image):
            return ""
        from .ocr_prep import split_lines

        self._ensure_model()
        pieces = split_lines(image) or [image]
        return _joined(self._recognize(pieces))

    def read_line(self, crop: Image.Image, vertical: bool = False) -> str:
        """Read one detected line (see scene.lines for why it's chunked)."""
        return self.read_lines([(crop, vertical)])[0]

    def read_lines(self, crops: Sequence[tuple[Image.Image, bool]]) -> list[str]:
        """Read several ``(crop, vertical)`` lines together: much faster than one by one.
        Lines the model is unsure of are read again, cut other ways; "" for what it seems to invent where there
        is no text (see scene.lines)."""
        from .scene import lines

        read = self._first_readings(crops)
        again = [(i, pieces) for i, (crop, vertical) in enumerate(crops) if lines.is_unsure(read[i])
                 for pieces in lines.other_cuttings(crop, vertical)]
        others = list(zip([i for i, _ in again], self._read_groups([pieces for _, pieces in again]), strict=True))
        best = [lines.surest(first, [other for j, other in others if j == i]) for i, first in enumerate(read)]
        return ["" if lines.is_invented(readings) else _joined(readings) for readings in best]

    def read_lines_once(self, crops: Sequence[tuple[Image.Image, bool]]) -> list[str]:
        """read_lines() without a second look and with nothing dropped: for the game's furigana, which is
        read twice and compared instead (see scene.tracker)."""
        return [_joined(readings) for readings in self._first_readings(crops)]

    def _first_readings(self, crops: Sequence[tuple[Image.Image, bool]]) -> list[list[Reading]]:
        from .scene import lines

        return self._read_groups([[] if _too_small(crop) else lines.line_pieces(crop, vertical)
                                  for crop, vertical in crops])

    def _read_groups(self, groups: Sequence[Sequence[Image.Image]]) -> list[list[Reading]]:
        """The readings of each group of pieces, all read together."""
        pieces = [piece for group in groups for piece in group]
        if not pieces:
            return [[] for _ in groups]
        readings = iter(self._recognize(pieces))
        return [[next(readings) for _ in group] for group in groups]

    def _recognize(self, pieces: Sequence[Image.Image]) -> list[Reading]:
        with self._infer_lock:  # one model: never two readings at once
            model = self._ensure_model()
            readings: list[Reading] = []
            for start in range(0, len(pieces), BATCH_PIECES):
                readings.extend(self._read_batch(model, pieces[start:start + BATCH_PIECES]))
            return readings

    @staticmethod
    def _read_batch(model, batch: Sequence[Image.Image]) -> list[Reading]:
        try:
            hidden = model.encode(batch)
        except Exception as exc:  # the game took the card's memory, a driver error...
            if not model.on_gpu:
                raise
            log.warning("the graphics card failed, continuing on the CPU: %s", exc)
            model.use_cpu()
            hidden = model.encode(batch)
        return model.decode_scored(hidden)  # always on the CPU: its errors are not the card's
