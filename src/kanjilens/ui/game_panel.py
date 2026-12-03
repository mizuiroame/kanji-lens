"""The game panel window: the cards of the game's lines, Study, Progress, and the Translate button.

Only shows and tells: PanelSession decides what happens."""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..capture import window_frame
from . import theme
from .game_card_view import GameCardView

TITLE = "KanjiLens — game"
EMPTY = "The lines of the game appear here as cards.\nPress Translate to read what is on screen now."
TRANSLATIONS_TAB = "Translations"
STUDY_TAB = "Study"
PROGRESS_TAB = "Progress"
MIN_HEIGHT = 360
GREEN = "#3f9b62"
GREEN_HOVER = "#4cae71"


def panel_css() -> str:
    return f"""
    QFrame#gameCard {{ background: {theme.INK_RAISED}; border: 1px solid {theme.INK_LINE}; border-radius: 12px; }}
    QFrame#gameCard[flash="true"] {{ border-color: {theme.RUBY}; }}
    QLabel#cardTranslation {{ background: transparent; font-size: 12pt; }}
    QLabel#cardTranslation[pending="true"] {{ color: {theme.PAPER_DIM}; font-size: 10pt; }}
    QLabel#cardNotes {{ background: transparent; color: {theme.PAPER}; font-size: 9.5pt; }}
    QPushButton#studyWord {{ border-radius: 14px; padding: 4px 12px; }}
    QToolButton#cardAction {{ color: {theme.PAPER_DIM}; padding: 2px 8px; font-size: 9pt; }}
    QToolButton#cardAction:hover {{ color: {theme.PAPER}; }}
    QPushButton#translate {{ background: {GREEN}; border: none; border-radius: 10px; color: white;
                            font-size: 14pt; font-weight: 600; padding: 12px; }}
    QPushButton#translate:hover {{ background: {GREEN_HOVER}; }}
    QLabel#panelEmpty {{ color: {theme.PAPER_DIM}; }}
    """


class GamePanel(QWidget):
    translateRequested = Signal()
    followChanged = Signal(bool)
    openMainRequested = Signal()
    layoutChosen = Signal(str, str)  # beside | arrange, auto | left | right
    clearRequested = Signal()
    closed = Signal()

    def __init__(self, study: QWidget, follow: bool, hotkey: str, layout: str = "beside", side: str = "auto",
                 progress: QWidget | None = None) -> None:
        super().__init__(None, Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)  # the game keeps the keyboard
        self.setWindowTitle(TITLE)
        self.setWindowIcon(theme.app_icon())
        self.setMinimumHeight(MIN_HEIGHT)
        self.setStyleSheet(panel_css())
        self.cards = QWidget()
        self.cards_layout = QVBoxLayout(self.cards)
        self.cards_layout.setContentsMargins(8, 8, 8, 8)
        self.cards_layout.setSpacing(10)
        self.cards_layout.addStretch(1)  # the cards stay at the bottom, the newest last, like a chat
        self.empty = QLabel(EMPTY, alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.empty.setObjectName("panelEmpty")
        self.cards_layout.addWidget(self.empty)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.cards)
        self.scroll.verticalScrollBar().rangeChanged.connect(self._follow_bottom)
        self._stick_to_bottom = True
        self._scrolling = False  # moved by KanjiLens, not by the user
        self._left_for_hover = False  # away from the newest card only to show the hovered one
        self.scroll.verticalScrollBar().valueChanged.connect(self._on_scrolled)
        self.study = study
        self.tabs = QTabWidget()
        self.tabs.addTab(self.scroll, TRANSLATIONS_TAB)
        self.tabs.addTab(study, STUDY_TAB)
        if progress is not None:
            self.tabs.addTab(progress, PROGRESS_TAB)
        self.follow = QCheckBox("Follow the game", checked=follow,
                                toolTip="A card for each new line; off: only when Translate is pressed")
        self.follow.toggled.connect(self.followChanged)
        self.open_main = QPushButton("Open KanjiLens", clicked=self.openMainRequested)
        self.layout_button = self._layout_menu(layout, side)
        top = QHBoxLayout()
        top.addWidget(self.follow)
        top.addStretch(1)
        self.clear_button = QToolButton(text="Clear", toolTip="Remove every card, also those kept from earlier",
                                        autoRaise=True, clicked=self.clearRequested)
        top.addWidget(self.clear_button)
        top.addWidget(self.layout_button)
        top.addWidget(self.open_main)
        self.translate = QPushButton(clicked=self.translateRequested)
        self.set_hotkey(hotkey)
        self.translate.setObjectName("translate")
        self.translate.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status = QLabel("Ready")
        self.status.setObjectName("caption")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.tabs, 1)
        layout.addLayout(top)
        layout.addWidget(self.translate)
        layout.addWidget(self.status)
        self._clear_status = QTimer(self, singleShot=True, timeout=lambda: self.status.setText("Ready"))
        self.tabs.currentChanged.connect(lambda _: self._update_activation())

    def layout_choice(self) -> tuple[str, str]:
        return self._layouts.checkedAction().data(), self._sides.checkedAction().data()

    def set_layout_choice(self, layout: str, side: str) -> None:
        """Shown as chosen, without asking to move anything (the caller does)."""
        for group, value in ((self._layouts, layout), (self._sides, side)):
            for action in group.actions():
                action.setChecked(action.data() == value)

    def set_follow(self, follow: bool) -> None:
        self.follow.blockSignals(True)
        self.follow.setChecked(follow)
        self.follow.blockSignals(False)

    def set_hotkey(self, hotkey: str) -> None:
        self.translate.setText(f"Translate   {hotkey_text(hotkey)}" if hotkey else "Translate")

    def _layout_menu(self, layout: str, side: str) -> QToolButton:
        button = QToolButton(text="Layout", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup,
                             toolTip="Beside the game, or the screen shared out with it")
        menu = QMenu(button)
        self._layouts, self._sides = QActionGroup(menu), QActionGroup(menu)
        for value, text in (("beside", "Beside the game"), ("arrange", "Arrange the screen (moves the game)")):
            menu.addAction(self._choice(self._layouts, value, text, value == layout))
        menu.addSeparator()
        for value, text in (("auto", "Side: where there is room"), ("left", "Side: left"), ("right", "Side: right")):
            menu.addAction(self._choice(self._sides, value, text, value == side))
        button.setMenu(menu)
        return button

    def _choice(self, group: QActionGroup, value: str, text: str, checked: bool) -> QAction:
        action = QAction(text, group, checkable=True, checked=checked)
        action.setData(value)
        action.triggered.connect(lambda: self.layoutChosen.emit(self._layouts.checkedAction().data(),
                                                                self._sides.checkedAction().data()))
        return action

    def _update_activation(self) -> None:
        """Clicking the cards leaves the keyboard to the game; Study needs it for its answers."""
        if sys.platform != "win32" or not self.isVisible():
            return
        cards = self.tabs.currentWidget() is self.scroll
        window_frame.set_no_activate(int(self.winId()), cards)
        if not cards:
            self.activateWindow()  # the answers are typed: no second click to get the keyboard

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._update_activation()

    # --- cards ---------------------------------------------------------------------
    def add_card(self, view: GameCardView) -> None:
        if self._left_for_hover:  # a new line: back to it
            self._stick_to_bottom, self._left_for_hover = True, False
        self.empty.hide()
        self.cards_layout.addWidget(view)

    def remove_all(self) -> None:
        """Every card goes: the panel is empty again."""
        views = [self.cards_layout.itemAt(i).widget() for i in range(self.cards_layout.count())]
        for view in views:
            if isinstance(view, GameCardView):
                self.remove_card(view)
        self.empty.show()

    def remove_card(self, view: GameCardView) -> None:
        self.cards_layout.removeWidget(view)
        view.deleteLater()
        self.empty.setVisible(self.cards_layout.count() <= 2)  # the stretch and the empty label

    def show_card(self, view: GameCardView) -> None:
        self.tabs.setCurrentWidget(self.scroll)
        QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(view))

    def show_hovered(self, view: GameCardView) -> None:
        """The card of the line under the mouse on the game, unless Study is open."""
        if self.tabs.currentWidget() is not self.scroll:
            return
        self._scrolling = True
        try:
            self.scroll.ensureWidgetVisible(view, 0, 8)
        finally:
            self._scrolling = False
        bar = self.scroll.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 4
        self._stick_to_bottom, self._left_for_hover = at_bottom, not at_bottom

    def _on_scrolled(self, value: int) -> None:
        if self._scrolling:
            return
        self._left_for_hover = False
        bar = self.scroll.verticalScrollBar()
        self._stick_to_bottom = value >= bar.maximum() - 4  # the user scrolled back: leave them there

    def _follow_bottom(self, _minimum: int, maximum: int) -> None:
        if self._stick_to_bottom:
            self.scroll.verticalScrollBar().setValue(maximum)

    # --- status --------------------------------------------------------------------
    def set_status(self, text: str, timeout_ms: int = 0) -> None:
        self.status.setText(text)
        if timeout_ms:
            self._clear_status.start(timeout_ms)
        else:
            self._clear_status.stop()

    def set_study_count(self, total: int) -> None:
        self.tabs.setTabText(self.tabs.indexOf(self.study), f"{STUDY_TAB} ({total})" if total else STUDY_TAB)

    def closeEvent(self, event) -> None:
        super().closeEvent(event)
        self.closed.emit()


def hotkey_text(hotkey: str) -> str:
    """<ctrl>+<alt>+t -> Ctrl+Alt+T"""
    return "+".join(part.strip("<>").capitalize() if len(part) > 1 else part.upper() for part in hotkey.split("+"))
