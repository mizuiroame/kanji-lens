"""A game the screen was arranged for goes back where it was, also after KanjiLens was closed by force."""

import json

import pytest
from PySide6.QtCore import QRect

from kanjilens import arranged

ORIGINAL, ARRANGED = QRect(300, 200, 1280, 720), QRect(4, 4, 1500, 844)


class Game:
    def __init__(self, handle=7, title="Eden", rect=ARRANGED, kind="normal"):
        self.handle, self._title, self.rect, self.kind = handle, title, QRect(rect), kind
        self.maximized = 0

    def title(self):
        return self._title

    def state(self):
        return self.kind

    def frame(self):
        return None if self.kind in {"gone", "minimized"} else QRect(self.rect)

    def move(self, rect):
        self.rect = QRect(rect)
        return True

    def maximize(self):
        self.maximized += 1


@pytest.fixture
def note(tmp_path, monkeypatch):
    path = tmp_path / "arranged.json"
    monkeypatch.setattr(arranged, "_path", lambda: path)
    return path


def test_a_note_is_kept_while_the_screen_is_arranged(note):
    arranged.remember(Game(), ORIGINAL, ARRANGED, maximized=False)
    data = json.loads(note.read_text(encoding="utf-8"))
    assert data["handle"] == 7 and data["title"] == "Eden" and data["original"] == [300, 200, 1280, 720]
    arranged.forget()
    assert not note.exists()
    arranged.forget()  # nothing to forget is fine


def test_at_the_next_start_the_game_goes_back(note):
    arranged.remember(Game(), ORIGINAL, ARRANGED, maximized=False)
    game = Game()
    assert arranged.restore_left_over(lambda handle: game)
    assert game.rect == ORIGINAL and not note.exists()


def test_a_game_that_was_maximised_is_maximised_again(note):
    arranged.remember(Game(), ORIGINAL, ARRANGED, maximized=True)
    game = Game()
    assert arranged.restore_left_over(lambda handle: game)
    assert game.maximized == 1 and game.rect == ARRANGED


@pytest.mark.parametrize("game", [
    Game(kind="gone"),  # closed meanwhile
    Game(title="Notepad"),  # the handle now belongs to another window
    Game(rect=QRect(0, 0, 640, 480)),  # moved by the user since
    Game(kind="minimized"),
])
def test_anything_else_is_left_alone(note, game):
    arranged.remember(Game(), ORIGINAL, ARRANGED, maximized=False)
    before = QRect(game.rect)
    assert not arranged.restore_left_over(lambda handle: game)
    assert game.rect == before and not note.exists()


def test_no_note_or_a_broken_one(note):
    assert not arranged.restore_left_over(lambda handle: Game())
    note.write_text("{not json", encoding="utf-8")
    assert not arranged.restore_left_over(lambda handle: Game())
    assert not note.exists()
