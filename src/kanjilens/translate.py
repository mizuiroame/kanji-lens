"""Offline Japanese -> English sentence translation: CAT-Translate if it was downloaded, or else Argos (both optional)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import NamedTuple

from . import argos, cat_download, gpu
from .cat_translate import CatTranslator, NotTranslated

log = logging.getLogger(__name__)

SOURCE, TARGET = "ja", "en"
ARGOS = "argos:2"  # what kept translations are filed under: raise it when Argos starts answering differently
# Argos/CTranslate2 isn't safe to call from several threads at once; the UI's
# thread pool can easily do that while the mouse moves between sentences.
_LOCK = threading.Lock()


_use_gpu = True
_cat: CatTranslator | None = None
_cat_broken = False  # it could not run: don't wait for it again on each sentence
_argos_model: argos.ArgosTranslator | None = None


class TranslationUnavailable(RuntimeError):
    pass


def is_model_installed() -> bool:
    return argos.installed_folder() is not None


def install_model() -> None:
    """Download and install Argos' ja->en model (~120 MB). Needs internet once."""
    argos.install()


def configure(use_gpu: bool) -> None:
    global _use_gpu
    _use_gpu = use_gpu


def reset() -> None:
    """The models on disk changed."""
    global _cat, _cat_broken
    with _LOCK:
        _cat, _cat_broken = None, False


def device() -> str | None:
    """What translates, for people; None while CAT-Translate is installed but not loaded yet."""
    cat = _cat
    if _cat_broken:
        return "CPU (Argos)"  # CAT-Translate could not run: Argos translates
    if cat is not None and cat.device:
        return f"{gpu.nvidia_name()} (CUDA)" if cat.device == "cuda" else "CPU"
    return "CPU (Argos)" if cat_download.installed() is None else None


def warm_up() -> None:
    """Load CAT-Translate now, so the first sentence doesn't wait for it (4-6 s with the 3.3B).
    Not before it is needed: it takes up to 4 GB of the graphics card."""
    global _cat
    with _LOCK:
        model = None if _cat_broken else cat_download.installed()
        if model is None:
            return
        try:
            if _cat is None:
                _cat = CatTranslator(model, _use_gpu)
            _cat.load()
        except Exception:  # the first sentence tries again: the game may have taken the memory just now
            log.exception("%s could not be loaded ahead", model.title)
            _cat = None


class Translated(NamedTuple):
    text: str
    engine: str  # who made it (``cat:<model>`` or ``ARGOS``); "" when nobody did
    source: str  # the text that translator was given


def engine_for(text: str, spell_out: Callable[[], str] = lambda: "") -> tuple[str, str] | None:
    """(the translator that would go first, the text it would get), or None when there is none.

    Where a kept translation is looked for before asking for a new one. ``spell_out()`` gives the text with
    the names as they are read; it is only asked for when CAT-Translate would get it."""
    text = text.strip()
    if not text:
        return None
    model = None if _cat_broken else cat_download.installed()
    if model is not None:
        return f"cat:{model.name}", spell_out().strip() or text
    return (ARGOS, text) if is_model_installed() else None


def translate(text: str, spelled_out: str = "") -> str:
    """``spelled_out`` is the text with the names as they are read, which CAT-Translate needs."""
    return translate_with_engine(text, spelled_out).text


def translate_with_engine(text: str, spelled_out: str = "") -> Translated:
    """translate(), and which translator made it from what: so it can be kept for that translator."""
    text = text.strip()
    if not text:
        return Translated("", "", "")
    with _LOCK:
        cat_source = spelled_out.strip() or text
        done = _with_cat(cat_source)
        if done is not None:
            translated, model = done
            return Translated(translated, f"cat:{model}", cat_source)
        translated = _with_argos(text)
        return Translated(translated, ARGOS if translated else "", text)


def _with_cat(text: str) -> tuple[str, str] | None:
    """(the translation, the model's name); None when it isn't installed or could not translate this."""
    global _cat, _cat_broken
    model = None if _cat_broken else cat_download.installed()
    if model is None:
        return None
    try:
        if _cat is None or _cat.model != model:  # another one was installed meanwhile
            _cat = CatTranslator(model, _use_gpu)
        return _cat.translate(text), _cat.model.name
    except NotTranslated as exc:
        log.info("%s", exc)
    except Exception:  # noqa: BLE001 - whatever it is, there is another translator
        log.exception("%s can't be used", model.title)
        _cat, _cat_broken = None, True
    return None


def _with_argos(text: str) -> str:
    if not is_model_installed():
        if cat_download.installed() is not None and not _cat_broken:
            return ""  # CAT-Translate works, only not with this text
        if _cat_broken:
            raise TranslationUnavailable("CAT-Translate could not start (see kanjilens.log)")
        raise TranslationUnavailable("ja->en model missing. Run: kanjilens setup --translation")
    return _argos_translate(text)


def _argos_translate(text: str) -> str:
    global _argos_model
    folder = argos.installed_folder()
    if _argos_model is None or _argos_model.folder != folder:
        _argos_model = argos.ArgosTranslator(folder)
    try:
        return _argos_model.translate(text)
    except ImportError as exc:
        raise TranslationUnavailable(
            "Offline translation is not installed. Run: pip install 'kanjilens[translate]'") from exc
