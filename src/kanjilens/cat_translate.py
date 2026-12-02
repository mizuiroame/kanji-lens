"""CAT-Translate (CyberAgent): a small language model that translates ja -> en, run with CTranslate2.

Not safe to call from several threads at once; ``translate`` holds the lock.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from .cat_download import LARGE, SMALL, CatModel, model_dir
from .text.chars import is_japanese

log = logging.getLogger(__name__)

PROMPT = "Translate the following Japanese text into English.\n\n"
USER, ASSISTANT, END = "<|user|>", "<|assistant|>", "</s>"
_MARKUP = re.compile(r"<\|[^|<>]*\|>|</?s>|<(?:unk|pad|sep|mask|cls)>")  # in the game's text it would be taken for the prompt's
MAX_CHARS = 2000
MAX_JAPANESE_SHARE = 0.35  # of the letters: a quoted word is fine, half a sentence left as it was isn't
MAX_NEW_TOKENS = 400
TOKENS_PER_TOKEN = 4  # a translation much longer than its source is the model going round in circles
MIN_NEW_TOKENS = 48
LARGE_FROM_MB = 9500  # cards sold as 10 GB or more
GAME_MARGIN_MB = 1000  # of video memory left free for the game
CUDA_TYPES = ("int8_float16", "int8_float32", "int8")  # old cards lack the first


class NotTranslated(RuntimeError):
    """The model didn't give a usable translation."""


def _cuda_memory() -> tuple[int, int] | None:
    """(free, total) video memory in MB; None without a usable NVIDIA card."""
    try:
        import torch  # also makes its CUDA libraries available to CTranslate2
        if not torch.cuda.is_available():
            return None
        free, total = torch.cuda.mem_get_info()
    except Exception as exc:  # noqa: BLE001 - any driver problem means the CPU
        log.info("no GPU for the translation: %s", exc)
        return None
    return free // 2**20, total // 2**20


def recommended(use_gpu: bool = True) -> CatModel:
    memory = _cuda_memory() if use_gpu else None
    return LARGE if memory is not None and memory[1] >= LARGE_FROM_MB else SMALL


def build_tokens(processor, text: str) -> list[str]:
    return [USER, *processor.encode(PROMPT + _without_markup(text), out_type=str), END, ASSISTANT]


def _without_markup(text: str) -> str:
    while (shorter := _MARKUP.sub("", text)) != text:  # what is left may join into more of it
        text = shorter
    return text


def _is_mostly_japanese(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha() and ch != "ー"]
    japanese = sum(is_japanese(ch) for ch in letters)
    return bool(letters) and japanese / len(letters) > MAX_JAPANESE_SHARE


def clean(output: str, source: str) -> str:
    """The translation without an echo of the prompt or the source."""
    echoes = {PROMPT.strip(), source.strip()}
    text = "\n".join(line for line in output.splitlines() if line.strip() and line.strip() not in echoes).strip()
    if not text or _is_mostly_japanese(text):
        raise NotTranslated(f"no usable translation of {source!r}: {output!r}")
    return text


class CatTranslator:
    def __init__(self, model: CatModel, use_gpu: bool = True, folder: Path | None = None) -> None:
        self.model = model
        self._folder = folder or model_dir(model)
        self._use_gpu = use_gpu
        self._generator = None
        self._processor = None
        self.device = ""

    def load(self) -> None:
        """Done on the first translation, or ahead of it."""
        if self._generator is not None:
            return
        import sentencepiece

        memory = _cuda_memory() if self._use_gpu else None
        self._processor = sentencepiece.SentencePieceProcessor(model_file=str(self._folder / "tokenizer.model"))
        if memory is not None and memory[0] >= self.model.gpu_mb + GAME_MARGIN_MB:
            try:
                self._generator = self._open("cuda")
            except (RuntimeError, ValueError) as exc:
                log.warning("the GPU can't be used for the translation: %s", exc)
        elif memory is not None:
            log.info("only %d MB of video memory free: translating on the CPU", memory[0])
        if self._generator is None:
            self._generator = self._open("cpu")
        log.info("%s running on %s", self.model.title, self.device)

    def _open(self, device: str):
        import ctranslate2

        kind = "int8"
        if device == "cuda":
            supported = ctranslate2.get_supported_compute_types("cuda")
            kind = next((t for t in CUDA_TYPES if t in supported), "default")
        generator = ctranslate2.Generator(str(self._folder), device=device, compute_type=kind)
        self.device = device
        return generator

    def translate(self, text: str) -> str:
        if len(text) > MAX_CHARS:
            raise NotTranslated(f"{len(text)} characters are too many")
        self.load()
        tokens = build_tokens(self._processor, text)
        try:
            output = self._generate(tokens)
        except RuntimeError as exc:
            if self.device != "cuda":
                raise
            log.warning("the GPU failed, translating on the CPU: %s", exc)  # the game took the memory
            self._generator = None  # its memory first
            self._generator = self._open("cpu")
            output = self._generate(tokens)
        return clean(output, text)

    def _generate(self, tokens: list[str]) -> str:
        longest = min(MAX_NEW_TOKENS, max(MIN_NEW_TOKENS, TOKENS_PER_TOKEN * len(tokens)))
        result = self._generator.generate_batch([tokens], max_length=longest, sampling_topk=1,
                                                include_prompt_in_result=False, end_token=END)[0]
        return self._processor.decode(result.sequences_ids[0]).strip()
