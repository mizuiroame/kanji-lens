"""The Known words & kanji window."""

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from kanjilens.ui.known_dialog import KnownDialog


@pytest.fixture
def dialog(known):
    app = QApplication.instance() or QApplication([])
    window = KnownDialog(known)
    window.changes = []
    window.changed.connect(lambda: window.changes.append(1))
    yield window
    window.close()
    app.processEvents()


def _items(tab):
    return [tab.list.item(i).text() for i in range(tab.list.count())]


def test_adding_and_removing_a_word(dialog, known):
    dialog.words_tab.entry.setText(" 食べる ")
    dialog.words_tab.add_button.click()
    assert known.is_word_known("食べる") and "食べる" in _items(dialog.words_tab)
    assert dialog.words_tab.entry.text() == ""
    dialog.words_tab.list.setCurrentRow(_items(dialog.words_tab).index("食べる"))
    dialog.words_tab.remove_button.click()
    assert not known.is_word_known("食べる") and "食べる" not in _items(dialog.words_tab)
    assert len(dialog.changes) == 2


def test_empty_word_changes_nothing(dialog):
    dialog.words_tab.add_button.click()
    assert dialog.changes == []


def test_pasting_several_kanji_adds_each_once(dialog, known):
    dialog.kanji_tab.entry.setText("日本語と日々")
    dialog.kanji_tab.add_button.click()
    assert known.kanji() == {"日", "本", "語"}
    dialog.kanji_tab.list.setCurrentRow(0)
    dialog.kanji_tab.remove_button.click()
    assert len(known.kanji()) == 2


def test_filter_hides_the_rest(dialog, known):
    for word in ("食べる", "飲む"):
        known.add_word(word)
    dialog.refresh()
    dialog.words_tab.filter.setText("食")
    shown = [w for i, w in enumerate(_items(dialog.words_tab)) if not dialog.words_tab.list.item(i).isHidden()]
    assert shown == ["食べる"]


def test_import_a_list(dialog, known, tmp_path, monkeypatch):
    path = tmp_path / "words.txt"
    path.write_text("食べる\n日\n", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: told.append(a[-1]))
    dialog._import()
    assert known.is_word_known("食べる") and known.is_kanji_known("日")
    assert told == ["Added 1 words and 1 kanji."]


def test_import_of_an_unreadable_file_warns(dialog, tmp_path, monkeypatch):
    path = tmp_path / "bad.txt"
    path.write_bytes(b"\xff\xfe\xfa")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warned.append(a[1]))
    dialog._import()
    assert warned == ["Import failed"] and dialog.changes == []
