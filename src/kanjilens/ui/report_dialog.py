"""Report a wrong reading or translation: what is wrong, what it should say, and exactly what goes to GitHub.

"Open on GitHub" keeps a copy in the reports folder, puts the picture of the game on the clipboard (a link
can't carry it: Ctrl+V in the issue attaches it) and opens the new issue already written. The user sends it."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

from PIL import Image
from PIL.ImageQt import ImageQt
from PySide6.QtCore import QRect, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .. import paths, report
from ..report import PROBLEMS, Report

log = logging.getLogger(__name__)

PREVIEW_WIDTH_PX, PREVIEW_HEIGHT_PX = 520, 240  # the picture of the game, at most
TITLE_BAR_PX = 40  # kept free above the dialog, which a screen's available area doesn't count
REPORTS = "reports"


def reports_folder() -> Path:
    return paths.data_dir() / REPORTS


class ReportDialog(QDialog):
    def __init__(self, found: Report, picture: Image.Image | None, parent: QWidget | None = None,
                 folder: Path | None = None, open_url: Callable[[str], object] | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Report a problem")
        self._report, self._picture = found, picture
        self._folder = folder or reports_folder()
        self._open_url = open_url or (lambda url: QDesktopServices.openUrl(QUrl(url)))
        self.saved: Path | None = None
        self.opened = False  # the browser took the link
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)  # over a game in full screen

        content = QWidget()  # scrolls on a screen too low for it; the buttons stay below
        layout = QVBoxLayout(content)
        layout.addWidget(QLabel("<b>What is wrong?</b>"))
        self._problems = QButtonGroup(self)
        for key, text in PROBLEMS.items():
            button = QRadioButton(text)
            button.setProperty("problem", key)
            self._problems.addButton(button)
            layout.addWidget(button)
        self._problems.buttonToggled.connect(lambda *_: self._refresh())
        layout.addWidget(QLabel("What should it say? (the right text, reading or translation)"))
        self.expected = QPlainTextEdit()
        self.expected.setFixedHeight(60)
        self.expected.textChanged.connect(self._refresh)
        layout.addWidget(self.expected)
        self.with_picture = QCheckBox("Include the picture of the game", checked=picture is not None,
                                      enabled=picture is not None)
        self.with_picture.toggled.connect(self._refresh)
        layout.addWidget(self.with_picture)
        self.with_title = QCheckBox(f"Include the game window's title: {found.game[:60]}", checked=bool(found.game),
                                    enabled=bool(found.game))
        self.with_title.toggled.connect(self._refresh)
        layout.addWidget(self.with_title)
        if picture is not None:
            shot = QLabel()
            shot.setPixmap(QPixmap.fromImage(_qimage(picture)).scaled(
                PREVIEW_WIDTH_PX, PREVIEW_HEIGHT_PX, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
            layout.addWidget(shot)
        layout.addWidget(QLabel("This is what the issue will say:"))
        self.preview = QPlainTextEdit(readOnly=True)
        layout.addWidget(self.preview, 1)
        note = QLabel("The issue is public on GitHub and needs a GitHub account. KanjiLens sends nothing itself: "
                      "your browser opens the issue written, and the picture is copied, so press <b>Ctrl+V</b> "
                      "in it to attach it. A copy is kept in the reports folder.", wordWrap=True)
        note.setObjectName("caption")
        self._content = content
        self._scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        self._scroll.setWidget(content)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the choices come first for the keyboard
        outer = QVBoxLayout(self)
        outer.addWidget(self._scroll, 1)
        outer.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        send = QPushButton("Open on GitHub", default=True)
        send.clicked.connect(self.send)
        buttons.addButton(send, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.set_problem(found.problem)

    def set_problem(self, key: str) -> None:
        for button in self._problems.buttons():
            if button.property("problem") == key:
                button.setChecked(True)

    def report(self) -> Report:
        checked = self._problems.checkedButton()
        problem = checked.property("problem") if checked is not None else "other"
        game = self._report.game if self.with_title.isChecked() else ""
        return self._report._replace(problem=problem, expected=self.expected.toPlainText().strip(), game=game)

    def _picture_sent(self) -> Image.Image | None:
        return self._picture if self.with_picture.isChecked() else None

    def _refresh(self) -> None:
        """Exactly the body that goes in the link: shortened, if the texts are too long for one."""
        found, has_picture = self.report(), self._picture_sent() is not None
        sent = report.fit(found, system=report.system(), picture=has_picture)
        self.preview.setPlainText(report.body(sent, system=report.system(), picture=has_picture))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.fit_into(self.screen().availableGeometry())
        self.raise_()
        self.activateWindow()  # the hotkey comes while the game has the focus

    def fit_into(self, screen: QRect) -> None:
        """As large as its content asks for, but whole inside ``screen`` (in Qt's pixels: fewer at 125 %)."""
        room = screen.adjusted(0, TITLE_BAR_PX, 0, 0)
        wanted, margins = self._content.sizeHint(), self.layout().contentsMargins()
        # What is around the content: the note, the buttons and the margins.
        around = self.layout().sizeHint().height() - self._scroll.sizeHint().height()
        width = wanted.width() + margins.left() + margins.right() + self._scroll.verticalScrollBar().sizeHint().width()
        self.resize(min(max(width, self.width()), room.width()), min(wanted.height() + around, room.height()))
        frame = self.geometry()
        self.move(self.pos().x() + max(room.left() - frame.left(), min(0, room.right() - frame.right())),
                  self.pos().y() + max(room.top() - frame.top(), min(0, room.bottom() - frame.bottom())))

    def send(self) -> None:
        """Keep a copy, copy the picture and open the issue; one failing doesn't stop the others."""
        found, picture = self.report(), self._picture_sent()
        try:
            self.saved = report.save(found, picture, self._folder, system=report.system())
        except OSError:
            log.exception("could not keep a copy of the report in %s", self._folder)
        if picture is not None:
            QGuiApplication.clipboard().setImage(_qimage(picture))
        url = report.issue_url(found, system=report.system(), picture=picture is not None)
        self.opened = self._open_url(url) is not False
        if not self.opened:
            log.warning("the browser did not open the report: %s", url)
        self.accept()


def _qimage(picture: Image.Image) -> QImage:
    return ImageQt(picture.convert("RGBA")).copy()  # its own pixels: the PIL image may go
