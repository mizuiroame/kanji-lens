"""The game panel at work: a card for each line of the game, translated, with its grammar and words to study."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Collection
from typing import TYPE_CHECKING

from PIL import Image
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from ..annotate import word_at, word_spans
from ..config import PANEL_WIDTH_RANGE, Settings
from ..game_cards import CardDeck, LineCard, key_words, word_context
from ..reader import SentenceAnalysis
from ..scene.feed import TextFeed
from ..scene.layout import sentence_span, sentences
from ..study import Context
from ..text.align import glosses_of, meaning_span_in
from ..text.chars import is_japanese
from ..text.grammar_notes import GrammarNote
from . import detail_html, report_flow, word_menu
from .device_status import DeviceLabel
from .game_card_view import CardContent, GameCardView
from .game_panel import GamePanel
from .hover_popup import HoverCard
from .hover_session import snapshot
from .panel_dock import PanelDock, Win32Game
from .progress_panel import ProgressPanel
from .study_panel import StudyPanel
from .targets import WindowTarget
from .translations import text_translation

if TYPE_CHECKING:
    from .main_window import MainWindow

log = logging.getLogger(__name__)

STABLE_MS = 600  # a line still being typed is translated once it stops changing
MIN_MANUAL_CHARS = 2  # Translate also takes the short lines that following the game leaves out
NOTES_PER_CARD = 3
WORD_CARD_MS = 8000
MIN_PANEL_PT = 12
STATUS_MS = 4000
SCREEN_MARGIN = 24
RETRANSLATE_NEWEST = 12  # after a name is marked; the older cards have their Translate link
REFRESH_BATCH = 20  # cards drawn again at a time, so a click on a word never freezes the panel
RESTORE_BATCH = 4  # cards of the last session drawn at a time, between which the panel is painted
RESTORE_PAUSE_MS = 15
FEED_MEMORY = 400
DOCK_STATUS_MS = 8000
WORD_CARD_CHECK_MS = 200  # how often a word card checks the mouse is still over the panel


def _sentences_around(text: str, offset: int) -> tuple[list[str], int | None]:
    """The sentences of a text, as ``sentences`` gives them, and which one ``offset`` is in."""
    parts, which, start = [], None, 0
    while start < len(text):
        start, end = sentence_span(text, start)
        if text[start:end].strip():
            if start <= offset < end:
                which = len(parts)
            parts.append(text[start:end])
        start = end
    return parts, which


class _CardHost:
    """What the word menu needs, for the words of one card."""

    def __init__(self, session: PanelSession, card_id: int) -> None:
        self.session, self.card_id = session, card_id
        self.learning = session.window.learning

    def current_analysis(self) -> SentenceAnalysis | None:
        return self.session.analysis(self.card_id)

    def _lemma(self, index: int) -> str | None:
        analysis = self.current_analysis()
        return analysis.words[index].word.lemma if analysis and 0 <= index < len(analysis.words) else None

    def toggle_known(self, index: int) -> None:
        if (lemma := self._lemma(index)) is not None:
            self.learning.toggle_word(lemma)

    def study_word(self, index: int) -> None:
        self.session.study(self.card_id, index)

    def stop_studying(self, lemma: str) -> None:
        self.learning.stop_studying(lemma)

    def toggle_kanji(self, kanji: str) -> None:
        self.learning.toggle_kanji(kanji)

    def ask_name(self, text: str, start: int) -> None:
        reader = self.session.window.ctx.reader
        self.learning.ask_name(text, reader.name_candidates(text, start), self.session.panel)

    def forget_name(self, name: str) -> None:
        self.learning.forget_name(name)


class PanelSession(QObject):
    wordLookedUp = Signal(str, str, int)  # lemma, its sentence, where it starts: for Progress

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        ctx, s = window.ctx, window.ctx.settings
        self.deck = ctx.cards.deck()  # the cards of the last session, shown when the panel first opens
        self._restored = False
        self.feed = TextFeed()
        self.views: dict[int, GameCardView] = {}
        self._analyses: dict[int, tuple[SentenceAnalysis, tuple[GrammarNote, ...]]] = {}
        self._studying: dict[int, frozenset[str]] = {}
        self._feed_cards: dict[str, int] = {}  # a line of the game -> its card, also once edited or deleted
        self._waiting: set[int] = set()  # cards to translate once their text stops changing
        self._to_refresh: list[int] = []
        self._want_screen = False  # Translate was pressed: take everything the next scan finds
        self._started_hover = False  # closing the panel stops hover only if the panel started it
        self._stopping = False
        self._picture: tuple[int, bytes] | None = None  # the JPEG of the last frame, made once for its lines
        self._points = s.font_size
        self._focus: tuple[int, int] | None = None  # (card, where in its text) of the word hovered on the game
        self.study_panel = StudyPanel(ctx.study, ctx.known, ctx.reader, s.study_include_known, s.study_new_per_day)
        self.study_panel.stop()  # idle until the panel is open
        self.study_panel.knowRequested.connect(window.learning.know_word)
        self.study_panel.removeRequested.connect(window.learning.stop_studying)
        self.study_panel.changed.connect(self._update_study_count)
        self.progress_panel = ProgressPanel(ctx.progress, ctx.study, ctx.known, ctx.reader.jlpt_lists)
        self.progress_panel.studyRequested.connect(window.study_suggested)
        self.panel = GamePanel(self.study_panel, s.panel_follow, s.translate_hotkey, s.panel_layout, s.panel_side,
                               progress=self.progress_panel)
        self.panel.tabs.currentChanged.connect(lambda _: self.refresh_progress())
        self.devices = DeviceLabel(window.devices, self.panel)  # graphics card or CPU, as in the main window
        self.devices.setObjectName("caption")
        self.devices.setWordWrap(True)
        self.panel.layout().addWidget(self.devices)
        self.dock = PanelDock(self.panel)
        self.dock.statusChanged.connect(lambda message: self.panel.set_status(message, DOCK_STATUS_MS))
        self.panel.layoutChosen.connect(self._set_layout)
        self.panel.translateRequested.connect(self.translate)
        self.panel.clearRequested.connect(self._ask_clear)
        self.panel.followChanged.connect(lambda on: window.update_settings(panel_follow=on))
        self.panel.openMainRequested.connect(self._open_main)
        self.panel.closed.connect(self._on_closed)
        self.word_card = HoverCard()
        self._hide_word = QTimer(self, singleShot=True, interval=WORD_CARD_MS, timeout=self._hide_word_card)
        self._watch_word = QTimer(self, interval=WORD_CARD_CHECK_MS, timeout=self._check_word_card)
        self._stable = QTimer(self, singleShot=True, interval=STABLE_MS, timeout=self._translate_waiting)
        self._refresh_timer = QTimer(self, singleShot=True, interval=0, timeout=self._refresh_some)
        window.hover.card.set_keep_clear(self._panel_area)  # the hover card doesn't cover the cards
        self._connect(window)
        self._update_study_count()

    def _connect(self, window: MainWindow) -> None:
        hover = window.hover
        hover.textRead.connect(self._on_text_read)
        hover.scanned.connect(self._on_scanned)
        hover.stateChanged.connect(self._on_hover_state)
        hover.wordShown.connect(self._follow_hover)
        window.translations.translated.connect(self._on_translation)
        window.translations.failed.connect(lambda sentence, _: self._on_translation(sentence))
        window.learning.knownChanged.connect(self.refresh)
        window.learning.studyChanged.connect(self._on_study_changed)
        window.learning.namesChanged.connect(self._on_names_changed)

    @property
    def visible(self) -> bool:
        return self.panel.isVisible()

    # --- opening and closing ---------------------------------------------------------------
    def open(self) -> None:
        if not self._restored:
            self._restore()
        if not self.visible:
            self._place()
            self.panel.show()
            self.study_panel.start()
            self.study_panel.refresh()
            self.refresh_progress()
        self.panel.raise_()
        if not self.window.hover.active:
            self._start_hover()  # the main window makes way once a window is picked, see _on_hover_state
        else:
            self._make_way()
            self._dock()

    def _dock(self) -> None:
        """At the game's side, or floating when an area of the screen is read instead of a window."""
        target, s = self.window.hover.target, self.window.ctx.settings
        if isinstance(target, WindowTarget):
            self.dock.attach(Win32Game(target.handle), s.panel_layout, s.panel_side, s.panel_width)
        else:
            log.info("the panel floats: Hover reads %s, not a window", type(target).__name__)
            self.dock.detach()

    def apply_settings(self, s: Settings, changed: Collection[str]) -> None:
        """Changed in the settings window."""
        self.panel.set_follow(s.panel_follow)
        self.panel.set_hotkey(s.translate_hotkey)
        if {"study_include_known", "study_new_per_day"} & set(changed):
            self.study_panel.set_options(s.study_include_known, s.study_new_per_day)
        if "panel_width" in changed and self.visible:
            if self.dock.active:
                self.dock.set_width(s.panel_width)
            else:
                border = self.panel.frameGeometry().width() - self.panel.width()  # closing keeps the frame's
                self.panel.resize(s.panel_width - border, self.panel.height())
        if self.panel.layout_choice() != (s.panel_layout, s.panel_side):
            self.panel.set_layout_choice(s.panel_layout, s.panel_side)
            self.dock.set_layout(s.panel_layout, s.panel_side)

    def _panel_area(self) -> QRect | None:
        return self.panel.frameGeometry() if self.visible and not self.panel.isMinimized() else None

    def _set_layout(self, layout: str, side: str) -> None:
        self.window.update_settings(panel_layout=layout, panel_side=side)
        self.dock.set_layout(layout, side)

    def _make_way(self) -> None:
        """The panel takes the place of the main window while the game is played."""
        self.window.showMinimized()

    def _start_hover(self) -> None:
        self._started_hover = True
        self.window.toggle_hover()  # pick the game window

    def _place(self) -> None:
        """Floating at the right of the screen KanjiLens is on (docking to the game comes later)."""
        screen = (self.window.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        width = self.window.ctx.settings.panel_width
        self.panel.setGeometry(screen.right() - width - SCREEN_MARGIN, screen.top() + SCREEN_MARGIN,
                               width, screen.height() - 2 * SCREEN_MARGIN)

    def _on_closed(self) -> None:
        self._hide_word_card()
        self.study_panel.stop()
        self._want_screen = False
        if self._stopping:
            return
        docked_width = self.dock.width if self.dock.active else self.panel.frameGeometry().width()
        self.dock.detach()  # an arranged game goes back where it was
        low, high = PANEL_WIDTH_RANGE
        width = min(high, max(low, docked_width))
        if width != self.window.ctx.settings.panel_width:
            self.window.update_settings(panel_width=width)
        if self._started_hover:
            self.window.hover.stop()
        self._started_hover = False

    def _open_main(self) -> None:
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def stop(self) -> None:
        """The app is quitting."""
        self._stopping = True
        self.dock.detach()
        self.panel.close()
        self._hide_word_card()
        self.study_panel.stop()

    def _on_hover_state(self, active: bool) -> None:
        if active:
            self.feed.new_session()
            if self.visible:
                self._make_way()  # also after an area of the screen was chosen, which shows the main window again
                self._dock()
        else:
            self._want_screen = False
            self._started_hover = False
        if self.visible:
            self.panel.set_status("Reading the game" if active else "Hover is off — Translate starts it again", STATUS_MS)

    # --- lines of the game --------------------------------------------------------------------
    def _on_text_read(self, texts: tuple[str, ...]) -> None:
        result = self.feed.add(texts)  # always: it must know what was on screen
        if not self.visible or not self.panel.follow.isChecked():
            return
        for change in result.changes:
            card_id = self._feed_cards.pop(change.old, None) if change.old is not None else None
            if card_id is None:
                card_id = self._add(change.new, self.window.hover.frame_image()).id
            elif self.deck.card(card_id) is None:
                continue  # deleted: it stays deleted while it is typed further
            else:
                self._replace_text(card_id, change.new)
                self._waiting.add(card_id)
            self._feed_cards[change.new] = card_id
        if len(self._feed_cards) > FEED_MEMORY:
            self._feed_cards = {t: i for t, i in self._feed_cards.items() if self.deck.card(i) is not None}
        self._stable.start()

    def translate(self) -> None:
        """Make cards for everything on screen now, also what has been there for a while."""
        if not self.visible:
            self.open()  # it starts hover if it is off
        elif not self.window.hover.active:
            self._start_hover()
        if not self.window.hover.active:
            return  # no window picked (or an area is being chosen): no scan is coming
        self._want_screen = True
        self.panel.set_status("Reading the screen…")
        self.window.hover.read_now()

    def _on_scanned(self, texts: tuple[str, ...]) -> None:
        if not self._want_screen or not self.visible or not self.window.hover.active:
            return
        self._want_screen = False
        lines = [t for t in texts if len(t) >= MIN_MANUAL_CHARS and is_japanese(t)]
        if not lines:
            self.panel.set_status("No Japanese text on screen", STATUS_MS)
            return
        image = self.window.hover.frame_image()
        for text in lines:
            card = self.deck.find(text) or self._add(text, image, manual=True)
            self._request(card)
            view = self.views.get(card.id)
            if view is not None:
                view.flash()
                self.panel.show_card(view)
        self.panel.set_status(f"Translating {len(lines)} line{'s' * (len(lines) != 1)}…", STATUS_MS)

    def _jpeg(self, image: Image.Image | None) -> bytes | None:
        """The picture kept with a card: small, and made once for all the lines of a frame."""
        if image is None:
            return None
        if self._picture is None or self._picture[0] != id(image):
            self._picture = (id(image), snapshot(image))
        return self._picture[1]

    def _add(self, text: str, image: Image.Image | None, manual: bool = False) -> LineCard:
        if not self._restored:
            self._restore()  # the kept cards first, so the new one comes after them
        self.deck, card = self.deck.add(text, self._jpeg(image), manual)
        self._keep(self.window.ctx.cards.add, card)
        for card_id in set(self.views) - {c.id for c in self.deck.cards}:  # pushed out by the limit
            self._forget(card_id)
        self._make_view(card)
        self._waiting.add(card.id)
        self._render(card.id)
        return card

    def _make_view(self, card: LineCard) -> GameCardView:
        view = GameCardView(card.id)
        view.set_font_size(max(MIN_PANEL_PT, self._points))
        view.set_show_ruby(self.window.ctx.settings.show_furigana)
        view.set_show_jlpt(self.window.ctx.settings.show_jlpt_colors)
        view.wordClicked.connect(self._show_word)
        view.wordMenuRequested.connect(self._word_menu)
        view.studyRequested.connect(self.study)
        view.editRequested.connect(self._edit)
        view.readerRequested.connect(self._to_reader)
        view.reportRequested.connect(self.report)
        view.deleteRequested.connect(self.delete)
        view.translateRequested.connect(lambda card_id: self._request(self.deck.card(card_id)))
        self.views[card.id] = view
        self.panel.add_card(view)
        return view

    def _replace_text(self, card_id: int, text: str) -> None:
        self.deck = self.deck.replace_text(card_id, text)
        self._keep(self.window.ctx.cards.replace_text, card_id, text)
        self._analyses.pop(card_id, None)
        self._studying.pop(card_id, None)  # its words changed
        self._render(card_id)

    def delete(self, card_id: int) -> None:
        self.deck = self.deck.remove(card_id)
        self._keep(self.window.ctx.cards.remove, card_id)
        self._forget(card_id)

    def _ask_clear(self) -> None:
        if not self.deck.cards:
            return
        answer = QMessageBox.question(self.panel, "Clear the panel",
                                      "Remove every card, also those kept from earlier sessions? "
                                      "Words already in Study stay there.")
        if answer == QMessageBox.StandardButton.Yes:
            self.clear()

    def clear(self) -> None:
        """Every card goes, here and on disk."""
        self._hide_word_card()
        for card_id in list(self.views):
            self._forget(card_id, keep_view=True)
        self.panel.remove_all()
        self.deck = CardDeck((), self.deck.next_id)
        self._feed_cards.clear()
        self._keep(self.window.ctx.cards.clear)

    def _keep(self, write, *args) -> None:
        """On disk; without it the panel goes on, the cards are only not kept."""
        try:
            write(*args)
        except sqlite3.Error as error:
            log.warning("panel cards not kept: %s", error)
            self.panel.set_status("The cards can't be kept on disk this session", STATUS_MS)

    def _restore(self) -> None:
        """The cards of the last session: drawn a few at a time, the newest translated again."""
        self._restored = True
        for card in self.deck.cards:
            self._make_view(card)
        self._waiting |= set(sorted(self.views, reverse=True)[:RETRANSLATE_NEWEST])
        self._schedule_refresh(RESTORE_BATCH, RESTORE_PAUSE_MS)
        if self._waiting:
            self._stable.start()

    def _forget(self, card_id: int, keep_view: bool = False) -> None:
        view = self.views.pop(card_id, None)
        if view is not None and not keep_view:
            self.panel.remove_card(view)
        self._analyses.pop(card_id, None)
        self._studying.pop(card_id, None)
        self._waiting.discard(card_id)
        if self._focus is not None and self._focus[0] == card_id:
            self._focus = None

    # --- translation ---------------------------------------------------------------------------
    def _translate_waiting(self) -> None:
        for card_id in sorted(self._waiting, reverse=True):  # the newest first
            self._request(self.deck.card(card_id))
        self._waiting.clear()

    def _request(self, card: LineCard | None) -> None:
        if card is None:
            return
        self._waiting.discard(card.id)
        for sentence in sentences(card.text):
            self.window.translations.request(sentence)
        self._render(card.id)

    def _on_translation(self, sentence: str, _text: str = "") -> None:
        for card in self.deck.cards:
            if sentence in card.text and card.id in self.views:
                self._render(card.id)

    # --- what a card shows -----------------------------------------------------------------------
    def analysis(self, card_id: int) -> SentenceAnalysis | None:
        read = self._read(card_id)
        return read[0] if read is not None else None

    def _read(self, card_id: int) -> tuple[SentenceAnalysis, tuple[GrammarNote, ...]] | None:
        card = self.deck.card(card_id)
        if card is None:
            return None
        read = self._analyses.get(card_id)
        if read is None or read[0].text != card.text:
            reader = self.window.ctx.reader
            analysis = reader.analyze(card.text)
            read = (analysis, reader.grammar_notes(analysis, NOTES_PER_CARD))
            self._analyses[card_id] = read
        return read

    def _render(self, card_id: int) -> None:
        view, read = self.views.get(card_id), self._read(card_id)
        if view is None or read is None:
            return
        analysis, notes = read
        ctx = self.window.ctx
        translation, note = text_translation(self.window.translations, analysis.text)
        studying = self._studying.get(card_id, frozenset())
        study = key_words(analysis, ctx.known.is_word_known, lambda lemma: lemma not in studying and ctx.study.is_marked(lemma))
        focus, highlight = self._focus_in(card_id, analysis)
        view.show_content(CardContent(
            text=analysis.text,
            words=analysis.words,
            translation=translation if translation is not None else note,
            translated=translation is not None,
            notes=notes,
            study=tuple((i, analysis.words[i].word.lemma) for i in study),
            studying=studying,
            focus=focus,
            highlight=highlight if translation is not None else None,
        ))

    # --- the word hovered on the game ----------------------------------------------------------
    def _follow_hover(self, text: str, _index: int, start: int) -> None:
        """Show the card of the line under the mouse, with the word and what it became in English."""
        self._hide_word_card()
        if not self.visible:
            return
        found = self._card_with(text)
        if found is None:
            return
        card_id, offset = found
        focus, before = (card_id, offset + start), self._focus
        if focus != before:
            self._focus = focus
            if before is not None and before[0] != card_id:
                self._render(before[0])
            self._render(card_id)
        QTimer.singleShot(0, self, lambda: self._scroll_to(card_id))  # once the card has its new height

    def _scroll_to(self, card_id: int) -> None:
        view = self.views.get(card_id)
        if view is not None and self.visible:
            self.panel.show_hovered(view)

    def _card_with(self, text: str) -> tuple[int, int] | None:
        """The newest card of this line of the game, and where the line starts in it."""
        cards = [card for card in reversed(self.deck.cards) if card.id in self.views]
        exact = next((card for card in cards if card.text == text), None)
        if exact is not None:
            return exact.id, 0
        for card in cards:  # typed further, or corrected: the line as it is now is at the end
            if (offset := card.text.rfind(text)) >= 0:
                return card.id, offset
        return None

    def _focus_in(self, card_id: int, analysis: SentenceAnalysis) -> tuple[int | None, tuple[int, int] | None]:
        """The hovered word of this card, and where its meaning is in the card's translation."""
        if self._focus is None or self._focus[0] != card_id:
            return None, None
        index = word_at(word_spans(analysis.text, list(analysis.words)), self._focus[1])
        if index is None or not analysis.words[index].word.is_content:
            return None, None
        parts, which = _sentences_around(analysis.text, self._focus[1])
        if which is None:
            return index, None
        translated = [self.window.translations.state(part)[0] or "" for part in parts]  # as text_translation joins
        glosses = glosses_of(self.window.ctx.reader.detail(analysis.words[index].word).entries)
        return index, meaning_span_in(translated, which, glosses)

    def refresh(self) -> None:
        """Known words changed: read every card again, the newest first, a few at a time."""
        self._analyses.clear()
        self._schedule_refresh()

    def _schedule_refresh(self, batch: int = REFRESH_BATCH, pause_ms: int = 0) -> None:
        self._to_refresh = sorted(self.views, reverse=True)
        self._refresh_batch = batch
        self._refresh_timer.setInterval(pause_ms)
        self._refresh_timer.start()

    def _refresh_some(self) -> None:
        size = getattr(self, "_refresh_batch", REFRESH_BATCH)
        batch, self._to_refresh = self._to_refresh[:size], self._to_refresh[size:]
        for card_id in batch:
            self._render(card_id)
        if self._to_refresh:
            self._refresh_timer.start()

    def _on_names_changed(self) -> None:
        """The translations made with the old names were forgotten: ask again for those of the newest cards."""
        self.refresh()
        self._waiting |= set(sorted(self.views, reverse=True)[:RETRANSLATE_NEWEST])
        self._stable.start()

    def refresh_progress(self) -> None:
        """Redrawn only while it can be seen: the panel open on its Progress tab.

        Called by the main window when what is read, studied or known changes."""
        if self.visible and self.panel.tabs.currentWidget() is self.progress_panel:
            self.progress_panel.refresh()

    def _on_study_changed(self) -> None:
        if self.visible:
            self.study_panel.refresh()
        self._update_study_count()
        self._schedule_refresh()

    def _update_study_count(self) -> None:
        self.panel.set_study_count(self.study_panel.total())

    def set_text_percent(self, percent: int, base: int) -> None:
        self._points = max(MIN_PANEL_PT, round(base * percent / 100))
        for view in self.views.values():
            view.set_font_size(self._points)

    def set_show_ruby(self, enabled: bool) -> None:
        self.study_panel.set_show_ruby(enabled)
        for view in self.views.values():
            view.set_show_ruby(enabled)

    def set_show_jlpt(self, enabled: bool) -> None:
        for view in self.views.values():
            view.set_show_jlpt(enabled)

    # --- the words of a card ---------------------------------------------------------------------
    def study(self, card_id: int, index: int) -> None:
        card, analysis = self.deck.card(card_id), self.analysis(card_id)
        if card is None or analysis is None or not 0 <= index < len(analysis.words):
            return
        word = analysis.words[index].word
        if not word.is_content:
            return
        sentence, start = word_context(analysis, index)
        self._studying[card_id] = self._studying.get(card_id, frozenset()) | {word.lemma}
        context = Context(sentence, start, self.window.translations.translation(sentence), card.picture)
        self.window.learning.start_studying(word.lemma, context)
        self._render(card_id)

    def _show_word(self, card_id: int, index: int, point: QPoint) -> None:
        analysis = self.analysis(card_id)
        if analysis is None or not 0 <= index < len(analysis.words) or not analysis.words[index].word.explained:
            return
        ctx = self.window.ctx
        word = analysis.words[index].word
        detail = ctx.reader.detail(word)
        sentence, start = word_context(analysis, index)
        if word.is_content:  # a particle is no word looked up
            self.wordLookedUp.emit(word.lemma, sentence, start)
        translation = self.window.translations.translation(sentence)
        self.word_card.show_word(detail_html.hover_html(detail, ctx.known.is_word_known(word.lemma)),
                                 list(analysis.words), index, translation, "")
        self.word_card.show_near(point)
        self._hide_word.start()
        self._watch_word.start()
        QApplication.instance().installEventFilter(self)  # a click anywhere else closes it

    def _hide_word_card(self) -> None:
        self.word_card.hide()
        self._hide_word.stop()
        self._watch_word.stop()
        app = QApplication.instance()
        if app is not None:  # not from inside eventFilter: once it is done
            QTimer.singleShot(0, self, lambda: None if self.word_card.isVisible() else app.removeEventFilter(self))

    def _check_word_card(self) -> None:
        """The mouse went back to the game, whose clicks KanjiLens never sees: the card goes."""
        if not self.panel.frameGeometry().contains(QCursor.pos()):
            self._hide_word_card()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.MouseButtonPress and self.word_card.isVisible():
            self._hide_word_card()  # a click on a word shows it again right after
        return False

    def _word_menu(self, card_id: int, index: int, point: QPoint) -> None:
        self._hide_word_card()
        menu = word_menu.build(_CardHost(self, card_id), index, self.panel)
        if menu is not None:
            menu.exec(point)
            menu.deleteLater()

    def _edit(self, card_id: int) -> None:
        card = self.deck.card(card_id)
        if card is None:
            return
        text, ok = QInputDialog.getMultiLineText(self.panel, "Correct the line", "What the game says:", card.text)
        text = text.strip()
        if not ok or not text or text == card.text or self.deck.card(card_id) is None:  # it may have gone meanwhile
            return
        self._replace_text(card_id, text)
        self._request(self.deck.card(card_id))

    def report(self, card_id: int) -> None:
        card = self.deck.card(card_id)
        if card is not None:
            self.window.report_problem(report_flow.from_card(self.window, card))

    def _to_reader(self, card_id: int) -> None:
        card = self.deck.card(card_id)
        if card is not None:
            self.window.show_text(card.text)
            self._open_main()
