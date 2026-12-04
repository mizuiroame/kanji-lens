"""Argos Translate's Japanese -> English model, run directly with CTranslate2 and SentencePiece.

The argostranslate package splits sentences with stanza, which needs PyTorch; here they are split by
scene.layout.sentences (。！？ and line breaks), and each is translated with argostranslate's options.
A sentence that comes out with Japanese left in it is translated once more, without unknown words; one the
model answers with nothing gets its next answer."""

from __future__ import annotations

import logging
import re
import shutil
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path

from . import cat_download, paths
from .cat_download import RemoteFile
from .text.chars import is_kana

log = logging.getLogger(__name__)

PACKAGE_URL = "https://argos-net.com/v1/translate-ja_en-1_1.argosmodel"
PACKAGE = RemoteFile("translate-ja_en-1_1.argosmodel", "", 117155716,
                     "623e3477959a815eb0a5ef53e09079ae8f1f9d3bbcd230473baf28c03fb83335")
FOLDER = "argos-ja_en"
LEGACY = Path.home() / ".local" / "share" / "argos-translate" / "packages" / "ja_en"  # where argostranslate put it
SKIPPED = ("stanza/",)  # stanza's sentence splitter: PyTorch only, not needed
BEAM_SIZE, LENGTH_PENALTY, BATCH_TOKENS = 4, 0.2, 32  # argostranslate's settings
_ENGLISH = re.compile(r"[A-Za-z0-9]")
# What the model says of short lines it doesn't know: the buttons of the web pages it learnt from.
_WEB_PAGE_WORDS = {"home", "close", "comment", "contact", "contact us"}


def _has_japanese_left(english: str) -> bool:
    """Kana, 、。 or 「」『』: pieces of the source put where the model had no word ("sしたpted").
    Not kanji or symbols, which may be a name or the game's own ♪; nor ・, used as a bullet."""
    return any(ch in "、。「」『』" or (is_kana(ch) and ch != "・") for ch in english)


def _complete(folder: Path) -> bool:
    return (folder / "model" / "model.bin").is_file() and (folder / "sentencepiece.model").is_file()


def installed_folder() -> Path | None:
    return next((f for f in (cat_download.models_dir() / FOLDER, LEGACY) if _complete(f)), None)


def install(progress: Callable[[int, int], None] = lambda done, total: None,
            cancel: threading.Event | None = None) -> None:
    """Download it (~120 MB, once) and unpack what is needed."""
    if installed_folder() is not None:
        return
    with cat_download.download_lock():
        _install(progress, cancel or threading.Event())


def _install(progress: Callable[[int, int], None], cancel: threading.Event) -> None:
    target = cat_download.models_dir() / FOLDER
    archive = paths.downloads_dir() / PACKAGE.asset
    archive.parent.mkdir(parents=True, exist_ok=True)
    cat_download.fetch(PACKAGE_URL, archive, PACKAGE, lambda got: progress(got, PACKAGE.size), cancel)
    staging = target.with_name(target.name + ".part")
    shutil.rmtree(staging, ignore_errors=True)
    with zipfile.ZipFile(archive) as package:
        for member in package.infolist():
            name = member.filename.split("/", 1)[1] if "/" in member.filename else ""
            if not name or member.is_dir() or name.startswith(SKIPPED) or ".." in Path(name).parts:
                continue
            dest = staging / name
            if not dest.resolve().is_relative_to(staging.resolve()):
                continue  # C:/..., /..., anything that would land outside
            dest.parent.mkdir(parents=True, exist_ok=True)
            with package.open(member) as source, open(dest, "wb") as out:
                shutil.copyfileobj(source, out, 1 << 20)
    old = target.with_name(target.name + ".old")
    shutil.rmtree(old, ignore_errors=True)
    if target.exists():
        target.rename(old)  # an unfinished delete must not leave half a model where it is looked for
    staging.rename(target)
    shutil.rmtree(old, ignore_errors=True)
    archive.unlink()
    log.info("Argos ja->en installed")


def _says_something(english: str) -> bool:
    return bool(_ENGLISH.search(english)) and english.strip(" .!?").lower() not in _WEB_PAGE_WORDS


class ArgosTranslator:
    """Not thread-safe: translate.py calls it under its lock."""

    def __init__(self, folder: Path) -> None:
        self.folder = self._folder = folder
        self._translator = None
        self._pieces = None

    def _load(self) -> None:
        import ctranslate2
        import sentencepiece

        self._pieces = sentencepiece.SentencePieceProcessor(model_file=str(self._folder / "sentencepiece.model"))
        self._translator = ctranslate2.Translator(str(self._folder / "model"), device="cpu", compute_type="auto",
                                                  inter_threads=1, intra_threads=0)

    def translate(self, text: str) -> str:
        """Sentence by sentence, as argostranslate did: the model was trained on single sentences."""
        from .scene.layout import sentences

        return " ".join(filter(None, (self._sentence(s) for s in sentences(text) or [text])))

    def _sentence(self, text: str) -> str:
        if self._translator is None:
            self._load()
        tokens = self._pieces.encode(text, out_type=str)
        english = self._answer(tokens, text)
        if _has_japanese_left(english):
            english = self._answer(tokens, text, disable_unk=True)
        return english

    def _answer(self, tokens: list[str], text: str, **options: bool) -> str:
        """The model's translation of the sentence ``text``, given as ``tokens``."""
        best = self._hypotheses(tokens, 1, **options)[0]
        if best or not any(ch.isalnum() for ch in text):
            return best
        # The model ranks saying nothing first for some short exclamations (平気よ！): take its next answer.
        return next(filter(_says_something, self._hypotheses(tokens, BEAM_SIZE, **options)), "")

    def _hypotheses(self, tokens: list[str], count: int, **options: bool) -> list[str]:
        """The model's ``count`` best translations of one sentence, best first."""
        result = self._translator.translate_batch(
            [tokens], replace_unknowns=True, max_batch_size=BATCH_TOKENS, batch_type="tokens",
            beam_size=BEAM_SIZE, num_hypotheses=count, length_penalty=LENGTH_PENALTY, return_scores=True, **options)
        decoded = (self._pieces.decode_pieces(h).replace("▁", " ").replace("_", " ") for h in result[0].hypotheses)
        return [value.strip() for value in decoded]
