"""Known words and kanji, as a tab of the main window: add, remove, import a list (e.g. Anki export)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QStyledItemDelegate,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..known import KnownStore
from ..text.chars import is_kanji
from . import theme

LEVEL_ROLE = Qt.ItemDataRole.UserRole
LEVEL_MARGIN = 8
NO_LEVEL = 0  # looked up, but not in the JLPT lists
LevelOf = Callable[[str], int | None]


class _LevelDelegate(QStyledItemDelegate):
    """Writes the JLPT level at the right, in the colour of the legend."""

    def paint(self, painter: QPainter, option, index) -> None:
        super().paint(painter, option, index)
        level = index.data(LEVEL_ROLE)
        if level is None:
            return
        row = option.rect
        width = QFontMetrics(option.font).horizontalAdvance("● N5") + LEVEL_MARGIN
        area = QRect(row.right() - width, row.top(), width, row.height())
        painter.save()
        painter.setFont(option.font)
        painter.setPen(theme.jlpt_color(level or None))
        painter.drawText(area, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, f"● N{level}" if level else "● –")
        painter.restore()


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

    def set_items(self, items, level_of: LevelOf | None = None) -> None:
        self.list.clear()
        for text in sorted(items):
            item = QListWidgetItem(text)
            if level_of is not None:
                item.setData(LEVEL_ROLE, level_of(text) or NO_LEVEL)
            self.list.addItem(item)
        self._apply_filter(self.filter.text())

    def _apply_filter(self, text: str) -> None:
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(bool(text) and text not in item.text())


class KnownPanel(QWidget):
    changed = Signal()

    def __init__(self, store: KnownStore, level_of: LevelOf | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._store = store
        self._level_of = level_of
        self._show_levels = True
        self.words_tab = _ListTab("Add a word: 食べる")
        self.words_tab.list.setItemDelegate(_LevelDelegate(self.words_tab.list))
        self.words_tab.entry.setToolTip("In dictionary form")
        self.kanji_tab = _ListTab("Add kanji: 日本語")
        tabs = QTabWidget()
        tabs.addTab(self.words_tab, "Words")
        tabs.addTab(self.kanji_tab, "Kanji")
        info = QLabel("Known words lose their furigana in every conjugation. Known kanji lose it wherever every kanji in the reading is known.")
        info.setWordWrap(True)
        info.setObjectName("caption")
        import_button = QPushButton("Import list…")
        import_button.setToolTip("Text/CSV/TSV file, one word or kanji per line (first column is used)")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.addWidget(tabs, 1)
        layout.addWidget(info)
        layout.addWidget(import_button)

        self.words_tab.add_button.clicked.connect(self._add_word)
        self.words_tab.entry.returnPressed.connect(self._add_word)
        self.words_tab.remove_button.clicked.connect(self._remove_words)
        self.kanji_tab.add_button.clicked.connect(self._add_kanji)
        self.kanji_tab.entry.returnPressed.connect(self._add_kanji)
        self.kanji_tab.remove_button.clicked.connect(self._remove_kanji)
        import_button.clicked.connect(self._import)
        self.refresh()

    def refresh(self) -> None:
        self.words_tab.set_items(self._store.words(), self._level_of if self._show_levels else None)
        self.kanji_tab.set_items(self._store.kanji())

    def set_text_style(self, css: str) -> None:
        for tab in (self.words_tab, self.kanji_tab):
            for widget in (tab.list, tab.entry, tab.filter):
                widget.setStyleSheet(css)

    def set_show_levels(self, enabled: bool) -> None:
        self._show_levels = enabled
        self.refresh()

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
