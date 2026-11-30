"""The Known words tab."""

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from kanjilens.ui.known_panel import KnownPanel


@pytest.fixture
def panel(known):
    app = QApplication.instance() or QApplication([])
    window = KnownPanel(known)
    window.changes = []
    window.changed.connect(lambda: window.changes.append(1))
    yield window
    window.close()
    app.processEvents()


def _items(tab):
    return [tab.list.item(i).text() for i in range(tab.list.count())]


def test_adding_and_removing_a_word(panel, known):
    panel.words_tab.entry.setText(" 食べる ")
    panel.words_tab.add_button.click()
    assert known.is_word_known("食べる") and "食べる" in _items(panel.words_tab)
    assert panel.words_tab.entry.text() == ""
    panel.words_tab.list.setCurrentRow(_items(panel.words_tab).index("食べる"))
    panel.words_tab.remove_button.click()
    assert not known.is_word_known("食べる") and "食べる" not in _items(panel.words_tab)
    assert len(panel.changes) == 2


def test_empty_word_changes_nothing(panel):
    panel.words_tab.add_button.click()
    assert panel.changes == []


def test_pasting_several_kanji_adds_each_once(panel, known):
    panel.kanji_tab.entry.setText("日本語と日々")
    panel.kanji_tab.add_button.click()
    assert known.kanji() == {"日", "本", "語"}
    panel.kanji_tab.list.setCurrentRow(0)
    panel.kanji_tab.remove_button.click()
    assert len(known.kanji()) == 2


def test_filter_hides_the_rest(panel, known):
    for word in ("食べる", "飲む"):
        known.add_word(word)
    panel.refresh()
    panel.words_tab.filter.setText("食")
    shown = [w for i, w in enumerate(_items(panel.words_tab)) if not panel.words_tab.list.item(i).isHidden()]
    assert shown == ["食べる"]


def test_import_a_list(panel, known, tmp_path, monkeypatch):
    path = tmp_path / "words.txt"
    path.write_text("食べる\n日\n", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: told.append(a[-1]))
    panel._import()
    assert known.is_word_known("食べる") and known.is_kanji_known("日")
    assert told == ["Added 1 words and 1 kanji."]


def test_import_of_an_unreadable_file_warns(panel, tmp_path, monkeypatch):
    path = tmp_path / "bad.txt"
    path.write_bytes(b"\xff\xfe\xfa")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warned.append(a[1]))
    panel._import()
    assert warned == ["Import failed"] and panel.changes == []
