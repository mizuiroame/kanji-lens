"""Where the game panel goes: beside the game, on the next screen, over its edge; or the screen shared out."""

from PySide6.QtCore import QRect

from kanjilens.ui.panel_geometry import GAP, MIN_HEIGHT, arrange, place

SCREEN = QRect(0, 0, 1920, 1040)  # available area of one screen
RIGHT_SCREEN = QRect(1920, 0, 1920, 1040)
WIDTH = 420


def test_beside_the_game_on_the_side_with_room():
    game = QRect(100, 100, 1200, 700)
    spot = place(game, [SCREEN], WIDTH, "auto", "normal")
    assert spot.mode == "docked" and spot.rect == QRect(1300 + GAP, 100, WIDTH, 700)
    left = place(QRect(700, 100, 1100, 700), [SCREEN], WIDTH, "auto", "normal")
    assert left.rect == QRect(700 - GAP - WIDTH, 100, WIDTH, 700)


def test_a_side_chosen_by_the_user():
    game = QRect(500, 100, 900, 700)
    assert place(game, [SCREEN], WIDTH, "left", "normal").rect.right() == 500 - GAP - 1
    assert place(game, [SCREEN], WIDTH, "right", "normal").rect.left() == 1400 + GAP


def test_height_follows_the_game_but_stays_usable_and_on_screen():
    short = place(QRect(100, 900, 1200, 100), [SCREEN], WIDTH, "auto", "normal").rect
    assert short.height() == MIN_HEIGHT and short.bottom() <= SCREEN.bottom()


def test_no_room_beside_it_goes_to_the_next_screen():
    game = QRect(0, 0, 1920, 1040)
    spot = place(game, [SCREEN, RIGHT_SCREEN], WIDTH, "auto", "maximized")
    assert spot.mode == "other_screen" and spot.rect.left() == RIGHT_SCREEN.left() and RIGHT_SCREEN.contains(spot.rect)


def test_no_room_and_one_screen_goes_over_the_game_edge():
    spot = place(QRect(0, 0, 1920, 1040), [SCREEN], WIDTH, "auto", "fullscreen")
    assert spot.mode == "overlay" and spot.rect == QRect(1920 - WIDTH, 0, WIDTH, 1040)
    assert place(QRect(0, 0, 1920, 1040), [SCREEN], WIDTH, "left", "maximized").rect.left() == 0


def test_never_over_a_game_in_exclusive_fullscreen():
    assert place(QRect(0, 0, 1920, 1080), [SCREEN], WIDTH, "auto", "exclusive").mode == "floating"
    assert place(QRect(0, 0, 1920, 1080), [SCREEN, RIGHT_SCREEN], WIDTH, "auto", "exclusive").mode == "other_screen"


def test_arranging_the_screen_keeps_the_shape_of_the_game():
    game, panel = arrange(SCREEN, QRect(300, 200, 1280, 720), WIDTH, "right", resizable=True)
    assert panel == QRect(SCREEN.right() - WIDTH + 1, 0, WIDTH, 1040)
    assert game.right() < panel.left() and abs(game.width() / game.height() - 1280 / 720) < 0.01
    assert game.width() == 1920 - WIDTH - 2 * GAP or game.height() == 1040 - 2 * GAP  # as big as it fits


def test_arranging_on_the_left_and_a_game_that_cannot_be_resized():
    game, panel = arrange(SCREEN, QRect(300, 200, 800, 600), WIDTH, "left", resizable=False)
    assert panel.left() == 0 and game.size() == QRect(0, 0, 800, 600).size() and game.left() > panel.right()
    area = QRect(WIDTH, 0, 1920 - WIDTH, 1040)
    assert abs(game.center().x() - area.center().x()) <= 1  # centred in what is left
