"""PanelDock: the game panel follows the game window, or shares the screen out with it."""

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QWidget

from kanjilens.ui.panel_dock import PanelDock
from kanjilens.ui.panel_geometry import GAP

SCREEN = QRect(0, 0, 1920, 1040)


GAME = QRect(100, 100, 1200, 700)


class FakeGame:
    def __init__(self, rect=GAME, can_resize=True):
        self.rect, self.kind, self.can_resize, self.moves = rect, "normal", can_resize, []
        self.foreground, self.maximized_again, self.handle = True, 0, 42

    def frame(self):
        return None if self.kind in {"minimized", "gone"} else QRect(self.rect)

    def state(self):
        return self.kind

    def move(self, rect):
        if self.kind == "maximized":
            self.kind, self.rect = "normal", QRect(200, 150, 1000, 600)  # restored first, as Windows does
            return False
        self.moves.append(QRect(rect))
        self.rect = QRect(rect if self.can_resize else QRect(rect.topLeft(), self.rect.size()))
        return True

    def resizable(self):
        return self.can_resize

    def is_foreground(self):
        return self.foreground

    def maximize(self):
        self.maximized_again += 1
        self.kind = "maximized"

    def title(self):
        return "Fake game"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def dock(qapp):
    panel = QWidget()
    panel.show()
    d = PanelDock(panel, screens=lambda: [SCREEN])
    d.messages = []
    d.statusChanged.connect(d.messages.append)
    yield d
    d.detach()
    panel.close()


def test_the_panel_goes_beside_the_game_and_follows_it(dock):
    game = FakeGame()
    dock.attach(game, "beside", "auto", 420)
    assert dock.panel.frameGeometry() == QRect(1300 + GAP, 100, 420, 700) and dock.panel.isVisible()
    game.rect = QRect(50, 120, 1200, 700)
    dock.update()
    assert dock.panel.frameGeometry().left() == 1250 + GAP and dock.panel.frameGeometry().top() == 120


def test_it_hides_while_the_game_is_minimised(dock):
    game = FakeGame()
    dock.attach(game, "beside", "auto", 420)
    game.kind = "minimized"
    dock.update()
    assert not dock.panel.isVisible()
    game.kind = "normal"
    dock.update()
    assert dock.panel.isVisible()


def test_a_closed_game_leaves_the_panel_where_it_is(dock):
    game = FakeGame()
    dock.attach(game, "beside", "auto", 420)
    where = dock.panel.frameGeometry()
    game.kind = "gone"
    dock.update()
    assert dock.panel.isVisible() and dock.panel.frameGeometry() == where and dock.messages[-1] == "Game window closed"
    assert not dock.active


def test_exclusive_fullscreen_is_told(dock):
    game = FakeGame(QRect(0, 0, 1920, 1080))
    game.kind = "exclusive"
    dock.attach(game, "beside", "auto", 420)
    assert "borderless" in dock.messages[-1]


def test_arranging_the_screen_moves_the_game_and_puts_it_back(dock):
    game = FakeGame(QRect(300, 200, 1280, 720))
    dock.attach(game, "arrange", "right", 420)
    assert game.moves and game.rect.right() < dock.panel.frameGeometry().left()
    assert dock.panel.frameGeometry() == QRect(1500, 0, 420, 1040)
    dock.update()  # nothing changed: nothing moves
    assert len(game.moves) == 1
    dock.detach()
    assert game.rect == QRect(300, 200, 1280, 720)  # where it was


def test_a_game_moved_by_the_user_after_arranging_is_followed(dock):
    game = FakeGame(QRect(300, 200, 1280, 720))
    dock.attach(game, "arrange", "right", 420)
    game.rect = QRect(10, 10, 800, 600)
    for _ in range(11):  # the time a game is given to get where it was put
        dock.update()
    assert dock.panel.frameGeometry().left() == 810 + GAP and len(game.moves) == 1


def test_changing_the_layout_on_the_way(dock):
    game = FakeGame(QRect(600, 200, 1280, 720))  # room at its left
    dock.attach(game, "arrange", "right", 420)
    dock.set_layout("beside", "left")
    assert game.rect == QRect(600, 200, 1280, 720)  # given back
    dock.set_layout("arrange", "left")
    assert dock.panel.frameGeometry().left() == 0 and game.rect.left() > 420


def test_logical_and_physical_pixels_go_both_ways(qapp):
    from kanjilens.capture.windows import Rect
    from kanjilens.ui.targets import logical_to_physical, physical_to_logical

    rect = QRect(100, 120, 640, 480)
    assert physical_to_logical(logical_to_physical(rect)) == rect
    assert logical_to_physical(physical_to_logical(Rect(10, 20, 300, 200))) == Rect(10, 20, 300, 200)


def test_a_game_closed_while_minimised_gives_the_panel_back(dock):
    game = FakeGame()
    dock.attach(game, "beside", "auto", 420)
    game.kind = "minimized"
    dock.update()
    game.kind = "gone"
    dock.update()
    assert dock.panel.isVisible() and dock.messages[-1] == "Game window closed"


def test_a_panel_the_user_moved_stays_until_the_game_moves(dock):
    game = FakeGame()
    dock.attach(game, "beside", "auto", 420)
    dock.panel.move(dock.panel.pos().x() - 300, dock.panel.pos().y() + 50)
    moved = dock.panel.frameGeometry()
    dock.update()
    assert dock.panel.frameGeometry() == moved
    game.rect = QRect(50, 120, 1200, 700)
    dock.update()
    assert dock.panel.frameGeometry().left() == 1250 + GAP


def test_a_maximised_game_is_restored_arranged_and_maximised_again(dock):
    game = FakeGame(QRect(0, 0, 1920, 1040))
    game.kind = "maximized"
    dock.attach(game, "arrange", "right", 420)
    assert game.kind == "normal" and not game.moves  # restored, not arranged yet
    dock.update()
    assert game.moves and game.rect.right() < 1500
    dock.detach()
    assert game.maximized_again == 1


def test_a_game_moved_by_the_user_after_arranging_is_not_moved_back(dock):
    game = FakeGame(QRect(300, 200, 1280, 720))
    dock.attach(game, "arrange", "right", 420)
    game.rect = QRect(10, 10, 800, 600)
    for _ in range(12):  # past the time it is given to get where it was put
        dock.update()
    dock.detach()
    assert game.rect == QRect(10, 10, 800, 600)


def test_exclusive_fullscreen_stays_told_while_the_panel_is_clicked(dock):
    game = FakeGame(QRect(0, 0, 1920, 1080))
    game.kind = "exclusive"
    dock.attach(game, "beside", "auto", 420)
    told = len(dock.messages)
    game.kind, game.foreground = "fullscreen", False  # the panel took the focus
    dock.update()
    assert len(dock.messages) == told  # no overlay over an exclusive game
    assert "borderless" in dock.messages[-1]


def test_over_the_edge_the_panel_is_raised_only_when_the_game_comes_to_the_front(dock, monkeypatch):
    raised = []
    monkeypatch.setattr(dock.panel, "raise_", lambda: raised.append(1))
    game = FakeGame(QRect(0, 0, 1920, 1040))
    game.kind = "fullscreen"
    dock.attach(game, "beside", "auto", 420)
    dock.update()
    dock.update()
    assert raised == [1]
    game.foreground = False
    dock.update()
    game.foreground = True
    dock.update()
    assert raised == [1, 1]


def test_a_note_is_kept_while_the_screen_is_arranged_and_removed_after(dock):
    from kanjilens import arranged

    game = FakeGame(QRect(300, 200, 1280, 720))
    dock.attach(game, "arrange", "right", 420)
    assert arranged._path().exists()
    dock.detach()
    assert not arranged._path().exists() and game.rect == QRect(300, 200, 1280, 720)


def test_the_note_goes_when_the_game_closes(dock):
    from kanjilens import arranged

    game = FakeGame(QRect(300, 200, 1280, 720))
    dock.attach(game, "arrange", "right", 420)
    game.kind = "gone"
    dock.update()
    assert not arranged._path().exists()


# --- beside, with only one screen and no room at the game's side: the screen is shared out --------------

def test_beside_a_maximised_game_on_the_only_screen_shares_the_screen_out(dock):
    game = FakeGame(QRect(0, 0, 1920, 1040))
    game.kind = "maximized"
    dock.attach(game, "beside", "auto", 420)
    dock.update()  # restored first, then arranged
    panel = dock.panel.frameGeometry()
    assert game.moves and game.rect.right() < panel.left() and panel == QRect(1500, 0, 420, 1040)
    dock.detach()
    assert game.maximized_again == 1  # as it was


def test_beside_a_window_too_wide_for_the_panel_shares_the_screen_out(dock):
    game = FakeGame(QRect(40, 30, 1800, 900))
    dock.attach(game, "beside", "left", 420)
    assert game.moves and game.rect.left() > dock.panel.frameGeometry().right()  # the side asked for
    dock.detach()
    assert game.rect == QRect(40, 30, 1800, 900)


def test_beside_with_a_second_screen_the_game_is_not_moved(qapp):
    panel = QWidget()
    panel.show()
    dock = PanelDock(panel, screens=lambda: [SCREEN, QRect(1920, 0, 1280, 1024)])
    game = FakeGame(QRect(0, 0, 1920, 1040))
    game.kind = "maximized"
    try:
        dock.attach(game, "beside", "auto", 420)
        dock.update()
        assert not game.moves and game.kind == "maximized" and panel.frameGeometry().left() == 1920
    finally:
        dock.detach()
        panel.close()


def test_beside_a_borderless_fullscreen_game_the_panel_goes_over_its_edge(dock):
    game = FakeGame(QRect(0, 0, 1920, 1040))
    game.kind = "fullscreen"  # such games don't take a smaller size
    dock.attach(game, "beside", "auto", 420)
    assert not game.moves and dock.panel.frameGeometry() == QRect(1500, 0, 420, 1040)


class StubbornGame(FakeGame):
    """Stays maximised whatever it is told."""

    def __init__(self, rect=SCREEN):
        super().__init__(rect)
        self.kind, self.restores = "maximized", 0

    def move(self, rect):
        self.restores += 1
        return False


def test_a_game_that_will_not_be_restored_is_left_maximised(dock):
    game = StubbornGame()
    dock.attach(game, "beside", "auto", 420)
    for _ in range(50):
        dock.update()
    assert game.restores <= 4 and dock.panel.frameGeometry() == QRect(1500, 0, 420, 1040)  # over its edge


def test_a_game_that_cannot_be_resized_nor_fits_is_not_moved(dock):
    game = FakeGame(QRect(0, 0, 1800, 1000), can_resize=False)
    dock.attach(game, "beside", "auto", 420)
    assert not game.moves


class RestoredBig(FakeGame):
    """Maximised; restored, it still fills nearly all the screen."""

    def __init__(self):
        super().__init__(QRect(0, 0, 1920, 1040))
        self.kind = "maximized"

    def move(self, rect):
        if self.kind == "maximized":
            self.kind, self.rect = "normal", QRect(0, 0, 1900, 1000)
            return False
        return super().move(rect)


def test_a_new_width_while_shared_rearranges_without_maximising_again(dock):
    game = RestoredBig()
    dock.attach(game, "beside", "auto", 420)
    dock.update()
    assert game.moves
    dock.set_width(500)
    assert game.maximized_again == 0 and dock.panel.frameGeometry() == QRect(1420, 0, 500, 1040)
    assert game.rect.right() < 1420
    dock.detach()
    assert game.maximized_again == 1


def test_a_new_width_does_not_move_a_game_the_user_moved(dock):
    game = FakeGame(QRect(0, 0, 1900, 1000))
    dock.attach(game, "beside", "auto", 420)
    moved = len(game.moves)
    game.rect = QRect(10, 10, 800, 600)  # the user put it elsewhere a moment ago
    dock.set_width(500)
    assert len(game.moves) == moved and game.rect == QRect(10, 10, 800, 600)


def test_a_game_given_up_on_is_not_asked_to_restore_again_on_a_new_width(dock):
    game = StubbornGame()
    dock.attach(game, "beside", "auto", 420)
    for _ in range(20):
        dock.update()
    asked = game.restores
    dock.set_width(500)
    for _ in range(20):
        dock.update()
    assert game.restores == asked and dock.panel.frameGeometry() == QRect(1420, 0, 500, 1040)


def test_a_maximised_game_minimised_meanwhile_is_asked_again_once_back(dock):
    game = StubbornGame()
    dock.attach(game, "beside", "auto", 420)
    dock.update()
    game.kind = "minimized"
    dock.update()
    game.kind = "maximized"
    dock.update()
    assert game.restores == 2
