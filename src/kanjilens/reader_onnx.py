"""manga-ocr on ONNX Runtime: no PyTorch, and any graphics card through DirectML.

The image encoder (ViT) runs on the graphics card when there is one; the 2-layer text decoder always runs on
the CPU, where its tiny steps are faster. Text is identical to manga-ocr's (same model, same beam search)."""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
from PIL import Image

from . import gpu, reader_beam

log = logging.getLogger(__name__)

ENCODER, CROSS, STEP, VOCAB = "encoder_model.onnx", "decoder_cross.onnx", "decoder_step.onnx", "vocab.txt"
FILES = (ENCODER, CROSS, STEP, VOCAB)
SIZE = 224
SPECIAL = 5  # [PAD] [UNK] [CLS] [SEP] [MASK]
LAYER_KV = ("0", "1")
DML, CPU = "DmlExecutionProvider", "CPUExecutionProvider"
_DOTS = re.compile("[・.]{2,}")


def post_process(text: str) -> str:
    """As manga-ocr does: no spaces, … as dots, full-width letters and digits."""
    import jaconv

    text = "".join(text.split()).replace("…", "...")
    text = _DOTS.sub(lambda m: (m.end() - m.start()) * ".", text)
    return jaconv.h2z(text, ascii=True, digit=True)


def pixels(images: Sequence[Image.Image]) -> np.ndarray:
    """What the encoder takes: grey as RGB, 224x224, scaled to [-1, 1] (ViTImageProcessor's numbers)."""
    out = np.empty((len(images), 3, SIZE, SIZE), dtype=np.float32)
    for i, image in enumerate(images):
        rgb = image.convert("L").convert("RGB").resize((SIZE, SIZE), Image.Resampling.BILINEAR)
        out[i] = (np.asarray(rgb, dtype=np.float32).transpose(2, 0, 1) / 255.0 - 0.5) / 0.5
    return out


def make_session(ort, path: Path | str, providers: list[str]):
    """An ONNX Runtime session on these providers, set up as DirectML needs it when it is one of them."""
    options = ort.SessionOptions()
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")  # idle threads must not spin
    if DML not in providers:
        return ort.InferenceSession(str(path), options, providers=providers)
    options.enable_mem_pattern = False  # what DirectML requires
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    card = gpu.best()  # else DirectML takes the first card: on a laptop, often the one built into the processor
    given = [{"device_id": str(card.index)} if p == DML and card is not None else {} for p in providers]
    return ort.InferenceSession(str(path), options, providers=providers, provider_options=given)


class OnnxReader:
    def __init__(self, folder: Path, use_gpu: bool = True, runtime=None) -> None:
        """``runtime``: onnxruntime, or a stand-in in tests."""
        if runtime is None:
            import onnxruntime as runtime
        self._ort, self._folder = runtime, folder
        self.vocab = (folder / VOCAB).read_text(encoding="utf-8").splitlines()
        gpu = use_gpu and DML in runtime.get_available_providers()
        if use_gpu and not gpu and sys.platform == "win32":
            log.warning("ONNX Runtime without DirectML: reading on the CPU (install onnxruntime-directml)")
        self.encoder = make_session(runtime, folder / ENCODER, [DML, CPU] if gpu else [CPU])
        self.on_gpu = gpu and DML in self.encoder.get_providers()
        self.cross = make_session(runtime, folder / CROSS, [CPU])
        self.step = make_session(runtime, folder / STEP, [CPU])

    @property
    def device(self) -> str:
        return f"{gpu.card_name()} (DirectML)" if self.on_gpu else "CPU"

    def use_cpu(self) -> None:
        """After an error of the graphics card. If even the CPU session can't be made, that error is raised."""
        encoder = make_session(self._ort, self._folder / ENCODER, [CPU])
        self.encoder, self.on_gpu = encoder, False

    def recognize(self, images: Sequence[Image.Image]) -> list[str]:
        return self.decode(self.encode(images))

    def encode(self, images: Sequence[Image.Image]) -> np.ndarray:
        """The only part on the graphics card."""
        return self.encoder.run(None, {"pixel_values": pixels(images)})[0]

    def decode(self, hidden: np.ndarray) -> list[str]:
        return [reading.text for reading in self.decode_scored(hidden)]

    def decode_scored(self, hidden: np.ndarray) -> list[reader_beam.Reading]:
        """The text of each encoded picture, and how sure of it the search is."""
        rows = np.repeat(hidden, reader_beam.BEAMS, axis=0)
        cross = dict(zip(("ck0", "cv0", "ck1", "cv1"), self.cross.run(None, {"encoder_hidden": rows}), strict=True))
        empty = np.zeros((len(rows), 12, 0, 64), dtype=np.float32)
        answers = reader_beam.search_scored(self._stepper(cross, empty), _reorder, len(hidden))
        return [reader_beam.Reading(post_process("".join(self.vocab[i] for i in a.ids if i >= SPECIAL)), a.score)
                for a in answers]

    def _stepper(self, cross: dict[str, np.ndarray], empty: np.ndarray) -> Callable:
        def step(tokens: np.ndarray, position: int, cache):
            past = cache or (empty,) * 4
            feed = {"token": tokens, "position": np.array(position, dtype=np.int64), **cross,
                    **dict(zip(("pk0", "pv0", "pk1", "pv1"), past, strict=True))}
            out = self.step.run(None, feed)
            return out[0].astype(np.float64), tuple(out[1:])

        return step


def _reorder(cache, rows: np.ndarray):
    return tuple(np.ascontiguousarray(c[rows]) for c in cache)


def is_complete(folder: Path) -> bool:
    return all((folder / name).is_file() for name in FILES)
