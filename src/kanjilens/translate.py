"""Offline Japanese -> English sentence translation via Argos Translate (optional)."""

from __future__ import annotations

import logging
import threading

log = logging.getLogger(__name__)

SOURCE, TARGET = "ja", "en"
# Argos/CTranslate2 isn't safe to call from several threads at once; the UI's
# thread pool can easily do that while the mouse moves between sentences.
_LOCK = threading.Lock()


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


def translate(text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    _, translate_mod = _argos()
    with _LOCK:
        if not is_model_installed():
            raise TranslationUnavailable("ja->en model missing. Run: kanjilens setup --translation")
        return translate_mod.translate(text, SOURCE, TARGET)
