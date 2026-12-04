"""Keeps the game panel at the game's side, or shares the screen out between them ("arrange").

The game's window is looked at every FOLLOW_MS: cheap (a few Win32 calls), and it works for every game."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Protocol

from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

from .. import arranged as arranged_note
from ..capture import window_frame
from .panel_geometry import GAP, arrange, place
from .targets import logical_to_physical, physical_to_logical

FOLLOW_MS = 100
SETTLE_TICKS = 10  # the game moves on its own time: wait this long for it to take the place it was given
BESIDE, ARRANGE = "beside", "arrange"
GAME_CLOSED = "Game window closed"
EXCLUSIVE = ("The game seems to be in exclusive fullscreen, where nothing can be shown over it: "
             "set it to borderless or windowed to have the panel beside it")
MOVED_TOLERANCE = 3  # pixels
# Beside a window filling the only screen the panel would cover the game: such a window is given a smaller
# place instead. Not a borderless fullscreen game: those keep the screen's size whatever they are told.
SHARABLE = {window_frame.NORMAL, window_frame.MAXIMIZED}

log = logging.getLogger(__name__)


class GameWindow(Protocol):
    def frame(self) -> QRect | None: ...  # logical pixels; None while minimised or gone
    def state(self) -> str: ...
    def move(self, rect: QRect) -> bool: ...  # False: not now (a maximised game is restored first)
    def resizable(self) -> bool: ...
    def is_foreground(self) -> bool: ...
    def maximize(self) -> None: ...
    def title(self) -> str: ...


class Win32Game:
    """The game's window, in the logical pixels Qt places its windows in."""

    def __init__(self, handle: int) -> None:
        self.handle = handle

    def frame(self) -> QRect | None:
        physical = window_frame.frame(self.handle)
        return physical_to_logical(physical) if physical is not None else None

    def state(self) -> str:
        return window_frame.state(self.handle)

    def move(self, rect: QRect) -> bool:
        return window_frame.move(self.handle, logical_to_physical(rect))

    def resizable(self) -> bool:
        return window_frame.resizable(self.handle)

    def is_foreground(self) -> bool:
        return window_frame.is_foreground(self.handle)

    def maximize(self) -> None:
        window_frame.maximize(self.handle)

    def title(self) -> str:
        return window_frame.title(self.handle)


def available_screens() -> list[QRect]:
    return [screen.availableGeometry() for screen in QGuiApplication.screens()]


def _near(a: QRect | None, b: QRect | None) -> bool:
    if a is None or b is None:
        return a is b
    return all(abs(x - y) <= MOVED_TOLERANCE for x, y in
               ((a.left(), b.left()), (a.top(), b.top()), (a.width(), b.width()), (a.height(), b.height())))


class PanelDock(QObject):
    statusChanged = Signal(str)

    def __init__(self, panel: QWidget, screens: Callable[[], list[QRect]] = available_screens) -> None:
        super().__init__(panel)
        self.panel = panel
        self._screens = screens
        self._game: GameWindow | None = None
        self._layout, self._side, self._width = BESIDE, "auto", 420
        self._timer = QTimer(self, interval=FOLLOW_MS, timeout=self.update)
        self._reset()

    def _reset(self) -> None:
        self._original: QRect | None = None  # where the game was before arranging
        self._share = False  # beside, but no room: arranged like ARRANGE (a maximised game is restored first)
        self._restoring = 0  # ticks since a maximised game was asked to restore
        self._was_maximized = False
        self._arranged: tuple[QRect, QRect] | None = None  # (game, panel) as arranged
        self._settling = 0  # ticks left for the game to get where it was put
        self._last: QRect | None = None  # where we put the panel
        self._last_game: QRect | None = None
        self._paused = False  # the user put the panel somewhere else: wait until the game moves
        self._hidden = False  # by us, while the game is minimised
        self._exclusive = False
        self._foreground = False
        self._said = ""

    @property
    def active(self) -> bool:
        return self._game is not None

    @property
    def width(self) -> int:
        return self._width

    def attach(self, game: GameWindow, layout: str, side: str, width: int) -> None:
        self.detach()
        self._game, self._layout, self._side, self._width = game, layout, side, width
        log.info("panel at the game's side (%s, %s): the game is %s at %s, screens %s", layout, side,
                 game.state(), game.frame(), self._screens())
        self._timer.start()
        self.update()

    def set_width(self, width: int) -> None:
        """Kept where it is: an arranged game is arranged again in place (giving it back first would maximise
        and restore it again); otherwise the panel takes the new width where it follows the game."""
        self._width = width
        game = self._game
        if game is None:
            return
        arranged, original = self._arranged, self._original
        if (arranged is not None and original is not None and game.state() == window_frame.NORMAL
                and _near(game.frame(), arranged[0])):
            self._place_arranged(game, original)
            return
        self._paused = False
        self.update()

    def set_layout(self, layout: str, side: str) -> None:
        if self._game is None:
            self._layout, self._side = layout, side
            return
        self.attach(self._game, layout, side, self._width)  # gives an arranged game back first

    def detach(self) -> None:
        """The panel is closing: a game still where it was arranged goes back where it was."""
        self._timer.stop()
        game, original, arranged, was_maximized = self._game, self._original, self._arranged, self._was_maximized
        if self._hidden:
            self.panel.show()
        self._game = None
        self._reset()
        if original is not None:
            arranged_note.forget()  # given back below, or the user's place now
        if game is None or original is None or arranged is None:
            return  # never arranged, or moved by the user since: leave it where it is
        if game.state() in {window_frame.GONE, window_frame.MINIMIZED} or not _near(game.frame(), arranged[0]):
            return
        if was_maximized:
            game.maximize()
        else:
            game.move(original)

    def update(self) -> None:
        game = self._game
        if game is None:
            return
        kind = game.state()
        if kind == window_frame.GONE:
            self._game_closed()
            return
        if kind in {window_frame.MINIMIZED, window_frame.EXCLUSIVE} and self._original is None:
            self._restoring, self._was_maximized = 0, False  # a maximised game is asked again once back
        if kind == window_frame.MINIMIZED:
            if self.panel.isVisible():
                self._hidden = True
                self.panel.hide()
            return
        if self._hidden:
            self._hidden = False
            self.panel.show()
        frame = game.frame()
        if frame is not None and QGuiApplication.mouseButtons() == Qt.MouseButton.NoButton:  # not while dragged
            self._follow(game, frame, self._steady(game, kind))

    def _game_closed(self) -> None:
        self._timer.stop()
        if self._hidden:
            self.panel.show()  # it was hidden with the game: it must not stay lost
        if self._original is not None:
            arranged_note.forget()
        self._game = None
        self._reset()
        self._tell(GAME_CLOSED)

    def _steady(self, game: GameWindow, kind: str) -> str:
        """Exclusive fullscreen is only told while the game is in front: clicking the panel must not change it."""
        if kind == window_frame.EXCLUSIVE:
            self._exclusive = True
        elif self._exclusive and not game.is_foreground():
            return window_frame.EXCLUSIVE
        else:
            self._exclusive = False
        return kind

    def _follow(self, game: GameWindow, frame: QRect, kind: str) -> None:
        if (self._layout == ARRANGE or self._share) and kind != window_frame.EXCLUSIVE and self._original is None:
            self._arrange(game, frame, kind)
            return
        if self._arranged is not None:
            if _near(frame, self._arranged[0]):
                if self._settling:  # it got there: keep the place it really took, for after a crash
                    self._settling = 0
                    self._arranged = (QRect(frame), self._arranged[1])
                    arranged_note.remember(game, self._original, frame, self._was_maximized)
                return  # as arranged
            if self._settling > 0:
                self._settling -= 1
                return  # still getting there
            log.info("the game is at %s, not where it was arranged %s: the panel follows it instead",
                     frame, self._arranged[0])
            self._arranged = None  # moved since, or it can't be resized: follow it like any game
        if self._user_moved_panel(frame):
            return
        spot = place(frame, self._screens(), self._width, self._side, kind)
        if spot.mode == "overlay" and kind in SHARABLE and self._original is None and self._fits(game, frame):
            log.info("no room beside the game and no other screen: the screen is shared out")
            self._share = True
            self._arrange(game, frame, kind)  # once: a game the user puts back afterwards is left there
            return
        self._tell(EXCLUSIVE if kind == window_frame.EXCLUSIVE else "")
        if spot.rect is not None:
            self._put(spot.rect)
        foreground = game.is_foreground()
        if spot.mode == "overlay" and foreground and not self._foreground:
            self.panel.raise_()  # over the game it came back to, not over every other window
        self._foreground = foreground

    def _user_moved_panel(self, frame: QRect) -> bool:
        """A width of the user's is kept; a panel put somewhere else stays there until the game moves."""
        game_moved = not _near(frame, self._last_game)
        self._last_game = QRect(frame)
        if game_moved:
            self._paused = False
        outer = self.panel.frameGeometry()
        if self._last is None or outer == self._last:
            return self._paused
        if outer.width() != self._last.width():
            self._width = outer.width()
        if (outer.topLeft() != self._last.topLeft() or outer.height() != self._last.height()) and not game_moved:
            self._paused = True
            self._last = QRect(outer)
        return self._paused

    def _screen_of(self, frame: QRect) -> QRect:
        screens = self._screens()
        return next((s for s in screens if s.contains(frame.center())), screens[0])

    def _fits(self, game: GameWindow, frame: QRect) -> bool:
        """A game that can't be made smaller is only moved if it fits beside the panel."""
        return game.resizable() or frame.width() <= self._screen_of(frame).width() - self._width - 2 * GAP

    def _arrange(self, game: GameWindow, frame: QRect, kind: str) -> None:
        if kind == window_frame.MAXIMIZED:
            self._was_maximized = True
            if self._restoring == 0:
                game.move(frame)  # restores it; it is arranged once it is
            self._restoring += 1
            if self._restoring > SETTLE_TICKS:  # it stays maximised: leave it so, the panel goes over its edge
                log.info("the game stays maximised: it is left so")
                self._original, self._was_maximized, self._share = QRect(frame), False, False
            return
        self._restoring = 0
        self._original = QRect(frame)
        self._place_arranged(game, frame)

    def _place_arranged(self, game: GameWindow, frame: QRect) -> None:
        game_rect, panel_rect = arrange(self._screen_of(frame), frame, self._width, self._side, game.resizable())
        moved = game.move(game_rect)
        log.info("screen arranged: game %s -> %s (moved: %s), panel %s", frame, game_rect, moved, panel_rect)
        self._put(panel_rect)
        self._arranged, self._settling = (game_rect, panel_rect), SETTLE_TICKS
        arranged_note.remember(game, self._original, game_rect, self._was_maximized)  # in case KanjiLens dies

    def _put(self, rect: QRect) -> None:
        """The whole window there, its title bar included."""
        outer, inner = self.panel.frameGeometry(), self.panel.geometry()
        self._last = QRect(rect)
        if outer == rect:
            return
        self.panel.setGeometry(rect.adjusted(inner.left() - outer.left(), inner.top() - outer.top(),
                                             inner.right() - outer.right(), inner.bottom() - outer.bottom()))

    def _tell(self, message: str) -> None:
        if message != self._said:
            self._said = message
            if message:
                self.statusChanged.emit(message)
