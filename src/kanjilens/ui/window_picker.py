"""Choose the game window to read (or fall back to a screen area)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..capture import windows
from ..capture.windows import WindowInfo

AREA_CHOICE = "area"


class WindowPicker(QDialog):
    """``exec()`` returns Accepted; read ``choice``: a WindowInfo, AREA_CHOICE or None."""

    def __init__(self, remembered_title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Read text from…")
        self.resize(560, 420)
        self.choice: WindowInfo | str | None = None
        self._remembered = remembered_title
        intro = QLabel("Pick the game window. KanjiLens follows it if you move it; keep it visible (not minimised).")
        intro.setWordWrap(True)
        intro.setObjectName("caption")
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _: self._use_window())
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.populate)
        area = QPushButton("Select a screen area instead")
        area.clicked.connect(self._use_area)
        use = QPushButton("Read this window")
        use.setDefault(True)
        use.clicked.connect(self._use_window)
        buttons = QHBoxLayout()
        buttons.addWidget(refresh)
        buttons.addWidget(area)
        buttons.addStretch(1)
        buttons.addWidget(use)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.list, 1)
        layout.addLayout(buttons)
        if not windows.supported():
            intro.setText("Window tracking isn't available here (needs Windows, or X11 with xdotool). Select a screen area instead.")
            use.setEnabled(False)
        self.populate()

    def populate(self) -> None:
        self.list.clear()
        for info in windows.list_windows():
            item = QListWidgetItem(info.title)
            item.setData(Qt.ItemDataRole.UserRole, info)
            self.list.addItem(item)
            if self._remembered and info.title.startswith(self._remembered[:24]):
                self.list.setCurrentItem(item)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)

    def _use_window(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        self.choice = item.data(Qt.ItemDataRole.UserRole)
        self.accept()

    def _use_area(self) -> None:
        self.choice = AREA_CHOICE
        self.accept()
