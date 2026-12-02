"""Offline Japanese -> English sentence translation: CAT-Translate if it was downloaded, or else Argos (both optional)."""

from __future__ import annotations

import logging
import threading

from . import cat_download
from .cat_translate import CatTranslator, NotTranslated

log = logging.getLogger(__name__)

SOURCE, TARGET = "ja", "en"
# Argos/CTranslate2 isn't safe to call from several threads at once; the UI's
# thread pool can easily do that while the mouse moves between sentences.
_LOCK = threading.Lock()


_use_gpu = True
_cat: CatTranslator | None = None
_cat_broken = False  # it could not run: don't wait for it again on each sentence


class TranslationUnavailable(RuntimeError):
    pass


def _argos():
    try:
        import argostranslate.package as package
        import argostranslate.translate as translate
    except ImportError as exc:
        raise TranslationUnavailable(
            "Offline translation is not installed. Run: pip install 'kanjilens[translate]'"
        ) from exc
    return package, translate


def is_model_installed() -> bool:
    try:
        package, _ = _argos()
    except TranslationUnavailable:
        return False
    return any(p.from_code == SOURCE and p.to_code == TARGET for p in package.get_installed_packages())


def install_model() -> None:
    """Download and install the ja->en model (~100 MB). Needs internet once."""
    package, _ = _argos()
    package.update_package_index()
    candidates = [p for p in package.get_available_packages() if p.from_code == SOURCE and p.to_code == TARGET]
    if not candidates:
        raise TranslationUnavailable("no ja->en model found in the Argos package index")
    package.install_from_path(candidates[0].download())


def configure(use_gpu: bool) -> None:
    global _use_gpu
    _use_gpu = use_gpu


def reset() -> None:
    """The models on disk changed."""
    global _cat, _cat_broken
    with _LOCK:
        _cat, _cat_broken = None, False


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


def translate(text: str, spelled_out: str = "") -> str:
    """``spelled_out`` is the text with the names as they are read, which CAT-Translate needs."""
    text = text.strip()
    if not text:
        return ""
    with _LOCK:
        translated = _with_cat(spelled_out.strip() or text)
        return _with_argos(text) if translated is None else translated


def _with_cat(text: str) -> str | None:
    """None when it isn't installed or could not translate this."""
    global _cat, _cat_broken
    model = None if _cat_broken else cat_download.installed()
    if model is None:
        return None
    try:
        if _cat is None:
            _cat = CatTranslator(model, _use_gpu)
        return _cat.translate(text)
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
        _argos()  # says how to install it
        raise TranslationUnavailable("ja->en model missing. Run: kanjilens setup --translation")
    _, translate_mod = _argos()
    return translate_mod.translate(text, SOURCE, TARGET)
