"""Ask for a name and how it is read."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from ..names import MAX_NAME_CHARS, MAX_READING_CHARS, is_name, to_reading
from ..text.chars import to_romaji

NOT_IN_TEXT = "That isn't in this text."
NO_READING = "Write how it is read, in kana or in our alphabet (utsugi)."
MIN_WIDTH = 360


class NameDialog(QDialog):
    """``exec()`` returns Accepted; read ``name`` and ``reading`` (hiragana)."""

    def __init__(self, text: str, candidates: Sequence[tuple[str, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("It's a name")
        self.setMinimumWidth(MIN_WIDTH)
        self._text = text
        self._readings = dict(candidates)
        self.name_box = QComboBox(editable=True)
        self.name_box.addItems(list(self._readings))  # for when the word is only a part of the name
        self.name_box.lineEdit().setMaxLength(MAX_NAME_CHARS)
        self.reading_edit = QLineEdit(self._readings.get(self.name_box.currentText(), ""))
        self.reading_edit.setMaxLength(MAX_READING_CHARS)
        self.note = QLabel()
        self.note.setObjectName("caption")
        self.note.setWordWrap(True)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form = QFormLayout()
        form.addRow("Name", self.name_box)
        form.addRow("Read as", self.reading_edit)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.note)
        layout.addWidget(self.buttons)
        self.name_box.currentTextChanged.connect(self._on_name)
        self.reading_edit.textChanged.connect(self._check)
        self._check()
        self.reading_edit.setFocus()
        self.reading_edit.selectAll()

    @property
    def name(self) -> str:
        return self.name_box.currentText().strip()

    @property
    def reading(self) -> str:
        return to_reading(self.reading_edit.text())

    def _on_name(self, name: str) -> None:
        if name in self._readings:
            self.reading_edit.setText(self._readings[name])
        self._check()

    def _check(self) -> None:
        present, reading = is_name(self.name) and self.name in self._text, self.reading
        self.note.setText(NOT_IN_TEXT if not present else f"{reading} — {to_romaji(reading)}" if reading else NO_READING)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(present and bool(reading))
