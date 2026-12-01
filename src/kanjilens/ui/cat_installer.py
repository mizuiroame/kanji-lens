"""Get the better translation (CAT-Translate): what it is, its size, and the download."""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from .. import cat_download, cat_translate
from ..cat_download import CatModel, DownloadCancelled
from .workers import Background

BAR_STEPS = 1000


def gigabytes(size: int) -> str:
    return f"{size / 1e9:.1f} GB"


class CatInstaller(QWidget):
    installed = Signal()
    _progressed = Signal(object, object)  # bytes don't fit in Qt's int

    def __init__(self, background: Background, use_gpu: bool) -> None:
        super().__init__()
        self._background, self._use_gpu = background, use_gpu
        self._model: CatModel | None = None
        self._cancel = threading.Event()
        self.text = QLabel(wordWrap=True)
        self.text.setObjectName("caption")
        self.text.setTextFormat(Qt.TextFormat.PlainText)  # it may show an error from the network
        self.start_button = QPushButton("Get a better translation…")
        self.start_button.clicked.connect(self.ask)
        self.download_button = QPushButton("Download")
        self.download_button.clicked.connect(self.download)
        self.later_button = QPushButton("Not now")
        self.later_button.clicked.connect(self.show_state)
        self.stop_button = QPushButton("Stop")
        self.stop_button.clicked.connect(self._cancel.set)
        self.bar = QProgressBar(maximum=BAR_STEPS, textVisible=False)
        buttons = QHBoxLayout()
        for button in (self.start_button, self.download_button, self.later_button, self.stop_button):
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.text)
        layout.addWidget(self.bar)
        layout.addLayout(buttons)
        self._progressed.connect(self._on_progress)
        self.show_state()

    def stop(self) -> None:
        """The window is closing; the download goes on from there next time."""
        self._cancel.set()

    def _show(self, text: str, *visible: QWidget) -> None:
        self.text.setText(text)
        self.text.setVisible(bool(text))
        for widget in (self.start_button, self.download_button, self.later_button, self.stop_button, self.bar):
            widget.setVisible(widget in visible)

    def show_state(self) -> None:
        model = cat_download.installed()
        if model is not None:
            self._show(f"Translating with {model.title}")
        else:
            self._show("", self.start_button)

    def ask(self) -> None:
        self._show("Checking the graphics card…")
        self._background.run(lambda: cat_translate.recommended(self._use_gpu), self._offer, self._on_probe_error)

    def _offer(self, model: CatModel) -> None:
        self._model = model
        self._show(f"{model.title} translates dialogue much better than the basic translation. It is a "
                   f"{gigabytes(model.size)} download, only once, and it works offline.", self.download_button, self.later_button)

    def download(self) -> None:
        model = self._model
        if model is None:
            return
        self._cancel.clear()
        self.bar.setValue(0)
        self._show(f"Downloading {model.title}…", self.bar, self.stop_button)
        self._background.run(lambda: self._install(model), self._on_done, self._on_error)

    def _install(self, model: CatModel) -> bool:
        shown = -1

        def report(done: int, total: int) -> None:
            nonlocal shown
            step = done * BAR_STEPS // total
            if step != shown:
                shown = step
                self._progressed.emit(done, total)

        try:
            cat_download.install(model, report, self._cancel)
        except DownloadCancelled:
            return False
        return True

    def _on_progress(self, done: int, total: int) -> None:
        if self._model is not None and not self.bar.isHidden():
            self.bar.setValue(done * BAR_STEPS // total)
            self.text.setText(f"Downloading {self._model.title}: {gigabytes(done)} of {gigabytes(total)}")

    def _on_done(self, finished: bool) -> None:
        self.show_state()
        if finished:
            self.installed.emit()

    def _on_probe_error(self, message: str) -> None:
        self._show(f"The graphics card could not be checked: {message}", self.start_button)

    def _on_error(self, message: str) -> None:
        self._show(f"It could not be downloaded: {message}", self.start_button)
