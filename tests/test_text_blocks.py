"""TextBlocks: the text size of each part of the window, kept in the settings."""

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from kanjilens.config import Settings
from kanjilens.ui.text_blocks import TextBlocks
from kanjilens.ui.text_size import DEFAULT_PERCENT


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def blocks(qapp):
    state = {"settings": Settings(text_percent={"reader": 120})}
    messages, applied = [], []

    def save(percents):
        state["settings"] = state["settings"].with_changes(text_percent=percents)

    b = TextBlocks(lambda: state["settings"], save, lambda text, ms=0: messages.append(text))
    b.state, b.messages, b.applied = state, messages, applied
    b.reader, b.log = QLabel(), QLabel()
    b.register("reader", lambda percent, base: applied.append(("reader", percent, base)), b.reader)
    b.register("log", lambda percent, base: applied.append(("log", percent, base)), b.log)
    return b


def test_sizes_come_from_the_settings(blocks):
    assert blocks.percent("reader") == 120 and blocks.percent("log") == DEFAULT_PERCENT
    blocks.apply_all()
    assert blocks.applied == [("reader", 120, 26), ("log", DEFAULT_PERCENT, 26)]


def test_a_step_is_saved_applied_and_told(blocks):
    blocks.stepper("log")(+1)
    percent = blocks.percent("log")
    assert percent > DEFAULT_PERCENT and blocks.state["settings"].text_percent == {"reader": 120, "log": percent}
    assert blocks.applied == [("log", percent, 26)] and blocks.messages == [f"Text size: {percent}%"]


def test_block_of_a_widget_and_the_default(blocks):
    assert blocks.block_of(blocks.log) == "log" and blocks.block_of(QLabel()) is None
    assert blocks.current(None) == "reader"


def test_a_block_registered_twice_is_a_mistake(blocks):
    with pytest.raises(ValueError):
        blocks.register("log", lambda percent, base: None)
