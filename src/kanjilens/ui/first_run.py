"""First start of the portable build: download what the installer script would have downloaded."""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable, Sequence
from typing import NamedTuple

from PySide6.QtCore import QLockFile, QObject, Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton, QVBoxLayout

from .. import paths

log = logging.getLogger(__name__)

TITLE = "KanjiLens: first start"
INTRO = "Downloading what KanjiLens needs (about 600 MB, only once). After this it works offline."
MIN_WIDTH_PX = 460


class Step(NamedTuple):
    label: str
    action: Callable[[], object]
    required: bool = True


def is_needed() -> bool:
    """Only the portable build: source installs get their data from ``kanjilens setup``."""
    return bool(getattr(sys, "frozen", False)) and not paths.dictionary_db().exists()


def _load_text_reader() -> None:
    from ..ocr import OcrEngine

    OcrEngine(use_gpu=False).warm_up()


def _install_translation() -> None:
    from .. import translate

    if not translate.is_model_installed():
        translate.install_model()


def _build_dictionary() -> None:
    from ..setup_data import run_setup

    run_setup(report=log.info)


def default_steps() -> tuple[Step, ...]:
    # The dictionary goes last: its file marks the setup as complete, so an interrupted one starts again.
    return (
        Step("Text reader (450 MB)", _load_text_reader),
        Step("Offline translation (100 MB)", _install_translation, required=False),
        Step("Dictionary (20 MB, then about a minute to build)", _build_dictionary),
    )


def run_steps(steps: Sequence[Step], on_step: Callable[[str], None]) -> tuple[str, ...]:
    """Run every step and return the labels of the optional ones that failed."""
    failed: list[str] = []
    for number, step in enumerate(steps, 1):
        on_step(f"{number} of {len(steps)}: {step.label}")
        try:
            step.action()
        except (Exception, SystemExit):  # some libraries exit when a download fails
            if step.required:
                raise
            log.exception("optional first-start step failed: %s", step.label)
            failed.append(step.label)
    return tuple(failed)


class _Signals(QObject):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)


class FirstRunDialog(QDialog):
    def __init__(self, steps: Sequence[Step]) -> None:
        super().__init__()
        self._steps = steps
        self._signals = _Signals()
        self._signals.progress.connect(self._on_progress)
        self._signals.done.connect(self._on_done)
        self._signals.failed.connect(self._on_failed)
        self.setWindowTitle(TITLE)
        self.setMinimumWidth(MIN_WIDTH_PX)
        self._build_layout()

    def _build_layout(self) -> None:
        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)  # it may show an error from the network
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.retry = QPushButton("Try again")
        self.retry.clicked.connect(self.start)
        self.cancel = QPushButton("Quit")
        self.cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.retry)
        buttons.addWidget(self.cancel)
        layout = QVBoxLayout(self)
        for widget in (intro, self.status, self.bar):
            layout.addWidget(widget)
        layout.addLayout(buttons)

    def start(self) -> None:
        self.retry.hide()
        self.bar.show()
        # A daemon thread, so that quitting doesn't wait for a download.
        threading.Thread(target=self._work, name="first-run", daemon=True).start()

    def _work(self) -> None:
        try:
            result = run_steps(self._steps, lambda text: self._emit(self._signals.progress, text))
        except (Exception, SystemExit) as exc:
            log.exception("first start failed")
            self._emit(self._signals.failed, str(exc) or exc.__class__.__name__)
        else:
            self._emit(self._signals.done, result)

    @staticmethod
    def _emit(signal, value: object) -> None:
        try:
            signal.emit(value)
        except RuntimeError:
            log.info("first start went on after its window was closed")

    def _on_progress(self, text: str) -> None:
        self.status.setText(text)

    def _on_done(self, failed: tuple[str, ...]) -> None:
        if failed:
            QMessageBox.warning(self, TITLE, "Not installed: " + ", ".join(failed) + ". The rest of KanjiLens works.")
        self.accept()

    def _on_failed(self, message: str) -> None:
        self.status.setText(f"It could not be completed. Check the internet connection and try again.\n\n{message}")
        self.bar.hide()
        self.retry.show()


def run() -> bool:
    """Show the setup; False when the app should quit instead of opening."""
    lock = QLockFile(str(paths.data_dir() / "first-run.lock"))
    if not lock.tryLock(0):
        QMessageBox.information(None, TITLE, "KanjiLens is already being set up in another window.")
        return False
    try:
        if not is_needed():  # another window finished it in the meantime
            return True
        dialog = FirstRunDialog(default_steps())
        dialog.start()
        return dialog.exec() == QDialog.DialogCode.Accepted
    finally:
        lock.unlock()
