"""Japanese OCR via manga-ocr (optional dependency, loaded lazily), on an NVIDIA GPU when there is one."""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Sequence

from PIL import Image

from .ocr_prep import split_lines

log = logging.getLogger(__name__)

_WHITESPACE = re.compile(r"\s+")
BATCH_PIECES = 16  # pieces read at once; bounds the video memory taken from the game (~1 GB)
MAX_TOKENS = 300  # as manga-ocr does
MIN_CROP_PX = 4
MODEL_NAME = "kha-white/manga-ocr-base"


class OcrUnavailable(RuntimeError):
    pass


def is_available() -> bool:
    try:
        import manga_ocr  # noqa: F401
    except ImportError:
        return False
    return True


def _is_gpu_error(exc: Exception) -> bool:
    """Out of video memory, or a driver/GPU the installed PyTorch can't use."""
    text = str(exc)
    return "out of memory" in text or "CUDA" in text or "cuda" in text


def _too_small(image: Image.Image) -> bool:
    return image.width < MIN_CROP_PX or image.height < MIN_CROP_PX


def _on_disk() -> str | None:
    """The downloaded copy of the model. Loading it by name instead asks Hugging Face about
    every file first, one by one: ~2 s, and nothing works without internet."""
    try:
        from huggingface_hub import snapshot_download

        return snapshot_download(MODEL_NAME, local_files_only=True)
    except (ImportError, OSError):  # not downloaded yet (LocalEntryNotFoundError is an OSError)
        return None


class OcrEngine:
    """Wraps MangaOcr. The model (~450 MB) downloads on first use, then is cached."""

    def __init__(self, use_gpu: bool = True) -> None:
        self._use_gpu = use_gpu
        self._model = None
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()

    def _ensure_model(self, download: bool = True):
        with self._lock:
            if self._model is None:
                try:
                    from manga_ocr import MangaOcr
                except ImportError as exc:
                    raise OcrUnavailable(
                        "OCR is not installed. Run: pip install 'kanjilens[ocr]'"
                    ) from exc
                log.info("loading manga-ocr model (first run downloads it)")
                self._model = self._load(MangaOcr, download)
                log.info("text reader running on %s", self.device)
            return self._model

    def _load(self, factory, download: bool = True):
        try:
            return self._create(factory, not self._use_gpu, download)
        except Exception as exc:
            if not self._use_gpu or not _is_gpu_error(exc):
                raise
            log.warning("the GPU can't be used, reading on the CPU: %s", exc)
            self._use_gpu = False
            return self._create(factory, True, download)

    @staticmethod
    def _create(factory, force_cpu: bool, download: bool = True):
        folder = _on_disk()
        if folder is not None:
            try:
                return factory(folder, force_cpu=force_cpu)
            except OSError as exc:  # a file is missing or damaged
                if not download:
                    raise OcrUnavailable(f"the text reader on disk can't be loaded: {exc}") from exc
                log.warning("the text reader on disk can't be loaded, downloading it again: %s", exc)
        if not download:
            raise OcrUnavailable("the text reader isn't downloaded yet")
        return factory(MODEL_NAME, force_cpu=force_cpu)

    def is_cached(self) -> bool:
        """Downloaded: it can be loaded without internet."""
        return _on_disk() is not None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    @property
    def device(self) -> str:
        """What the model runs on, for people: "NVIDIA GeForce RTX 4070" or "CPU"."""
        kind = getattr(getattr(getattr(self._model, "model", None), "device", None), "type", "cpu")
        if kind == "cuda":
            import torch

            return torch.cuda.get_device_name()
        return kind.upper()

    def warm_up(self, download: bool = True) -> None:
        """``download=False``: only from disk, for loading it ahead without anybody waiting."""
        self._ensure_model(download)

    def read(self, image: Image.Image) -> str:
        if _too_small(image):
            return ""
        self._ensure_model()
        pieces = split_lines(image) or [image]
        return "".join(self._recognize(pieces))

    def read_line(self, crop: Image.Image, vertical: bool = False) -> str:
        """Read one detected line (see scene.lines for why it's chunked)."""
        return self.read_lines([(crop, vertical)])[0]

    def read_lines(self, crops: Sequence[tuple[Image.Image, bool]]) -> list[str]:
        """Read several ``(crop, vertical)`` lines together: much faster than one by one on a GPU."""
        from .scene.lines import line_pieces

        groups = [[] if _too_small(crop) else line_pieces(crop, vertical) for crop, vertical in crops]
        pieces = [piece for group in groups for piece in group]
        if not pieces:
            return [""] * len(groups)
        texts = iter(self._recognize(pieces))
        return ["".join(next(texts) for _ in group) for group in groups]

    def _recognize(self, pieces: Sequence[Image.Image]) -> list[str]:
        with self._infer_lock:  # one MangaOcr instance: never run two inferences at once
            try:
                return self._infer(self._ensure_model(), pieces)
            except RuntimeError as exc:
                if self.device == "CPU" or not _is_gpu_error(exc):
                    raise
                log.warning("GPU failed, continuing on the CPU: %s", exc)
            # Outside the except block: the error keeps the GPU model alive through its traceback.
            return self._infer(self._reload_on_cpu(), pieces)

    def _reload_on_cpu(self):
        """A fresh copy: after a driver error even moving the old one off the GPU can fail."""
        import gc

        import torch
        from manga_ocr import MangaOcr

        with self._lock:
            self._use_gpu = False
            self._model = None
            self._model = self._create(MangaOcr, True)
        try:
            gc.collect()
            torch.cuda.empty_cache()  # give the memory back to the game
        except RuntimeError as exc:
            log.info("could not release video memory: %s", exc)
        return self._model

    @staticmethod
    def _infer(model, pieces: Sequence[Image.Image]) -> list[str]:
        from manga_ocr.ocr import post_process

        texts: list[str] = []
        for start in range(0, len(pieces), BATCH_PIECES):
            images = [piece.convert("L").convert("RGB") for piece in pieces[start : start + BATCH_PIECES]]
            pixels = model.processor(images, return_tensors="pt").pixel_values.to(model.model.device)
            tokens = model.model.generate(pixels, max_length=MAX_TOKENS).cpu()
            decoded = model.tokenizer.batch_decode(tokens, skip_special_tokens=True)
            texts.extend(_WHITESPACE.sub("", post_process(text)) for text in decoded)
        return texts
