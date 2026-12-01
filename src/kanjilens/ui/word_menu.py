"""The menu of a word in the reader (right click)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QMenu

from ..annotate import word_spans
from ..text.chars import kanji_in

if TYPE_CHECKING:
    from .main_window import MainWindow


def build(window: "MainWindow", index: int) -> QMenu | None:
    analysis = window.current_analysis()
    if analysis is None or not 0 <= index < len(analysis.words):
        return None
    word = analysis.words[index].word
    if not word.is_content:
        return None
    ctx, text = window.ctx, analysis.text
    start = word_spans(text, list(analysis.words))[index][0]

    def if_same_text(action: Callable[[int], None]) -> Callable[[], None]:
        return lambda: action(index) if window.current_analysis().text == text else None  # hover may have changed it

    menu = QMenu(window)
    known = ctx.known.is_word_known(word.lemma)
    menu.addAction(f"{'Unmark' if known else 'I know'} {word.lemma}  (K)", if_same_text(window.toggle_known))
    if ctx.study.is_marked(word.lemma):
        menu.addAction(f"Stop studying {word.lemma}", lambda: window.stop_studying(word.lemma))
    else:
        menu.addAction(f"Study {word.lemma}  (S)", if_same_text(window.study_word))
    for kanji in kanji_in(word.surface):
        label = f"Forget kanji {kanji}" if ctx.known.is_kanji_known(kanji) else f"I know kanji {kanji}"
        menu.addAction(label, lambda k=kanji: window.toggle_kanji(k))
    menu.addSeparator()
    name = word.head.surface
    if ctx.reader.names.reading(name) is None:
        menu.addAction("It's a name…", lambda: window.ask_name(text, start))
    else:
        menu.addAction(f"Change how {name} is read…", lambda: window.ask_name(text, start))
        menu.addAction(f"{name} isn't a name", lambda: window.forget_name(name))
    menu.addSeparator()
    menu.addAction("Copy word", lambda: QGuiApplication.clipboard().setText(word.lemma))
    menu.addAction("Copy sentence", lambda: QGuiApplication.clipboard().setText(analysis.text))
    return menu
