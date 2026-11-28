"""Manage known words and kanji: add, remove, import a list (e.g. Anki export)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..known import KnownStore
from ..text.chars import is_kanji


class _ListTab(QWidget):
    def __init__(self, placeholder: str) -> None:
        super().__init__()
        self.filter = QLineEdit(placeholderText="Filter…")
        self.list = QListWidget()
        self.entry = QLineEdit(placeholderText=placeholder)
        self.add_button = QPushButton("Add")
        self.remove_button = QPushButton("Remove selected")
        row = QHBoxLayout()
        row.addWidget(self.entry, 1)
        row.addWidget(self.add_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.filter)
        layout.addWidget(self.list, 1)
        layout.addLayout(row)
        layout.addWidget(self.remove_button)
        self.filter.textChanged.connect(self._apply_filter)

    def set_items(self, items) -> None:
        self.list.clear()
        self.list.addItems(sorted(items))
        self._apply_filter(self.filter.text())

    def _apply_filter(self, text: str) -> None:
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(bool(text) and text not in item.text())


class KnownDialog(QDialog):
    changed = Signal()

    def __init__(self, store: KnownStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Known words & kanji")
        self.resize(440, 560)
        self._store = store
        self.words_tab = _ListTab("Add a word in dictionary form, e.g. 食べる")
        self.kanji_tab = _ListTab("Add kanji — you can paste several: 日本語")
        tabs = QTabWidget()
        tabs.addTab(self.words_tab, "Words")
        tabs.addTab(self.kanji_tab, "Kanji")
        info = QLabel("Known words lose their furigana in every conjugation. Known kanji lose it wherever every kanji in the reading is known.")
        info.setWordWrap(True)
        info.setObjectName("caption")
        import_button = QPushButton("Import list…")
        import_button.setToolTip("Text/CSV/TSV file, one word or kanji per line (first column is used)")
        close_button = QPushButton("Close")
        close_button.setDefault(True)
        buttons = QHBoxLayout()
        buttons.addWidget(import_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(info)
        layout.addWidget(tabs, 1)
        layout.addLayout(buttons)

        self.words_tab.add_button.clicked.connect(self._add_word)
        self.words_tab.entry.returnPressed.connect(self._add_word)
        self.words_tab.remove_button.clicked.connect(self._remove_words)
        self.kanji_tab.add_button.clicked.connect(self._add_kanji)
        self.kanji_tab.entry.returnPressed.connect(self._add_kanji)
        self.kanji_tab.remove_button.clicked.connect(self._remove_kanji)
        import_button.clicked.connect(self._import)
        close_button.clicked.connect(self.accept)
        self.refresh()

    def refresh(self) -> None:
        self.words_tab.set_items(self._store.words())
        self.kanji_tab.set_items(self._store.kanji())

    def _add_word(self) -> None:
        text = self.words_tab.entry.text().strip()
        if not text:
            return
        self._store.add_word(text)
        self.words_tab.entry.clear()
        self._changed()

    def _add_kanji(self) -> None:
        chars = [ch for ch in self.kanji_tab.entry.text() if is_kanji(ch) and ch not in "々ヶヵ〆"]
        for ch in dict.fromkeys(chars):
            self._store.add_kanji(ch)
        self.kanji_tab.entry.clear()
        if chars:
            self._changed()

    def _remove_words(self) -> None:
        for item in self.words_tab.list.selectedItems():
            self._store.remove_word(item.text())
        self._changed()

    def _remove_kanji(self) -> None:
        for item in self.kanji_tab.list.selectedItems():
            self._store.remove_kanji(item.text())
        self._changed()

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import known words", str(Path.home()), "Text files (*.txt *.csv *.tsv);;All files (*)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8-sig") as fh:
                words, kanji = self._store.import_lines(fh)
        except (OSError, UnicodeDecodeError) as exc:
            QMessageBox.warning(self, "Import failed", f"Could not read the file:\n{exc}")
            return
        QMessageBox.information(self, "Imported", f"Added {words} words and {kanji} kanji.")
        self._changed()

    def _changed(self) -> None:
        self.refresh()
        self.changed.emit()
