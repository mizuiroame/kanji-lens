"""The settings window: what used to be only in settings.json."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import (
    MAX_NEW_PER_DAY,
    PANEL_WIDTH_RANGE,
    PORT_RANGE,
    RETENTION_RANGE,
    Settings,
)
from ..hotkey import KEY_CHOICES, hotkey_problems, join_combo, split_combo

TITLE = "KanjiLens settings"
MIN_WIDTH_PX = 560
OFF = "Off"
FOLDER_LIST_PX = 110
MODIFIERS = (("ctrl", "Ctrl"), ("alt", "Alt"), ("shift", "Shift"))
HOTKEYS = (  # Settings field, what it does; in the order they are learnt
    ("hover_hotkey", "Hover on and off"),
    ("translate_hotkey", "Translate the screen (game panel)"),
    ("known_hotkey", "I know this word (again: undo)"),
    ("unknown_hotkey", "I don't know this word"),
    ("study_hotkey", "Study this word"),
    ("hotkey", "Capture the screen"),
    ("live_hotkey", "Live panel on and off"),
    ("report_hotkey", "Report a wrong reading or translation"),
)
LAYOUTS = (("beside", "Beside the game"), ("arrange", "Share the screen out (moves the game)"))
SIDES = (("auto", "Where there is room"), ("left", "Left"), ("right", "Right"))
FIRST_VOICE_ID, FIRST_VOICE = "", "The first Japanese voice"
NOT_INSTALLED = "(a voice no longer installed)"


def _note(text: str) -> QLabel:
    label = QLabel(text, wordWrap=True)
    label.setObjectName("caption")
    return label


def _choices(items: tuple[tuple[str, str], ...], current: str) -> QComboBox:
    box = QComboBox()
    for value, text in items:
        box.addItem(text, value)
    if box.findData(current) < 0:
        box.addItem(current, current)  # kept as it was
    box.setCurrentIndex(max(0, box.findData(current)))
    return box


class HotkeyEdit(QWidget):
    """Modifier boxes and a key: typing the combo would be read differently by each keyboard layout."""

    def __init__(self, combo: str) -> None:
        super().__init__()
        self.boxes = {name: QCheckBox(text) for name, text in MODIFIERS}
        self.key = QComboBox()
        self.key.addItem(OFF, "")
        for key in KEY_CHOICES:
            self.key.addItem(key.upper(), key)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for box in self.boxes.values():
            layout.addWidget(box)
        layout.addWidget(self.key, 1)
        self.key.currentIndexChanged.connect(self._enable)
        self.set_value(combo)

    def set_value(self, combo: str) -> None:
        self._given = combo
        modifiers, key = split_combo(combo)
        for name, box in self.boxes.items():
            box.setChecked(name in modifiers)
        if key and self.key.findData(key) < 0:  # written by hand in settings.json (space, esc…): kept
            self.key.addItem(key.upper() if len(key) == 1 else key.capitalize(), key)
        self.key.setCurrentIndex(max(0, self.key.findData(key)))
        self._enable()
        self._shown = self._chosen()

    def value(self) -> str:
        """As it was given while it shows the same: a hand-written combo isn't rewritten unasked."""
        chosen = self._chosen()
        return self._given if chosen == self._shown else chosen

    def _chosen(self) -> str:
        key = self.key.currentData()
        if not key:
            return ""
        return join_combo((name for name, box in self.boxes.items() if box.isChecked()), key)

    def _enable(self) -> None:
        for box in self.boxes.values():
            box.setEnabled(bool(self.key.currentData()))


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent: QWidget | None = None,
                 voices: Sequence[tuple[str, str]] = (), listen: Callable[[str], None] | None = None) -> None:
        """``voices``: (id, name) of the Japanese voices of Windows; ``listen(id)`` says a sample with one."""
        super().__init__(parent)
        self._voices, self._listen = tuple(voices), listen
        self.setWindowTitle(TITLE)
        self.setMinimumWidth(MIN_WIDTH_PX)
        self._base = settings
        tabs = QTabWidget()
        tabs.addTab(self._general(settings), "General")
        tabs.addTab(self._hotkeys(settings), "Hotkeys")
        tabs.addTab(self._panel(settings), "Game panel")
        tabs.addTab(self._study(settings), "Study")
        self.problem = QLabel(wordWrap=True)
        self.problem.setObjectName("problem")
        self.problem.setTextFormat(Qt.TextFormat.PlainText)
        self.problem.hide()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs, 1)
        layout.addWidget(self.problem)
        layout.addWidget(buttons)

    # --- pages ---------------------------------------------------------------------------------
    def _general(self, s: Settings) -> QWidget:
        self.use_gpu = QCheckBox("Read text on the graphics card when there is one", checked=s.use_gpu)
        self.preload = QCheckBox("Load the text reader as soon as KanjiLens opens", checked=s.preload_reader)
        self.check_updates = QCheckBox("Tell me when there is a new version (asks GitHub once a day)",
                                       checked=s.check_updates)
        self.watch = QCheckBox("Open new screenshots on their own", checked=s.watch_screenshots)
        self.folders = QListWidget()
        self.folders.setMaximumHeight(FOLDER_LIST_PX)
        self.folders.addItems(list(s.screenshot_dirs))
        add = QPushButton("Add folder…", clicked=self._add_folder)
        remove = QPushButton("Remove", clicked=lambda: self.folders.takeItem(self.folders.currentRow()))
        folder_buttons = QHBoxLayout()
        folder_buttons.addWidget(add)
        folder_buttons.addWidget(remove)
        folder_buttons.addStretch(1)
        page = QWidget()
        layout = QVBoxLayout(page)
        for widget in (self.use_gpu, _note("Takes effect the next time KanjiLens starts."), self.preload,
                       self.check_updates, self.watch, QLabel("Screenshot folders"), self.folders):
            layout.addWidget(widget)
        layout.addLayout(folder_buttons)
        layout.addWidget(_note("With no folder, Steam's screenshot folders are found on their own."))
        layout.addLayout(self._websocket_row(s))
        layout.addWidget(_note("For a texthooker page or Yomitan's search page: connect it to "
                               "ws://localhost:<port>. Only this computer can connect (web pages open in your browser can too)."))
        layout.addStretch(1)
        return page

    def _websocket_row(self, s: Settings) -> QHBoxLayout:
        self.websocket = QCheckBox("Send the lines read to other apps (websocket), port", checked=s.websocket)
        self.port_box = QSpinBox(minimum=PORT_RANGE[0], maximum=PORT_RANGE[1], value=s.websocket_port)
        self.port_box.setEnabled(s.websocket)
        self.websocket.toggled.connect(self.port_box.setEnabled)
        row = QHBoxLayout()
        row.addWidget(self.websocket)
        row.addWidget(self.port_box)
        row.addStretch(1)
        return row

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Screenshot folder")
        if folder and not self.folders.findItems(folder, Qt.MatchFlag.MatchExactly):
            self.folders.addItem(folder)

    def _hotkeys(self, s: Settings) -> QWidget:
        self.hotkey_edits = {name: HotkeyEdit(getattr(s, name)) for name, _ in HOTKEYS}
        page = QWidget()
        form = QFormLayout(page)
        for name, text in HOTKEYS:
            form.addRow(text, self.hotkey_edits[name])
        form.addRow(_note("They work while the game has the keyboard. Off: no hotkey."))
        return page

    def _panel(self, s: Settings) -> QWidget:
        self.follow = QCheckBox("A card for each new line (off: only when Translate is pressed)", checked=s.panel_follow)
        self.layout_box = _choices(LAYOUTS, s.panel_layout)
        self.side_box = _choices(SIDES, s.panel_side)
        self.width_box = QSpinBox(minimum=PANEL_WIDTH_RANGE[0], maximum=PANEL_WIDTH_RANGE[1], value=s.panel_width,
                                  suffix=" px", singleStep=20)
        page = QWidget()
        form = QFormLayout(page)
        form.addRow(self.follow)
        form.addRow("Place", self.layout_box)
        form.addRow("Side", self.side_box)
        form.addRow("Width", self.width_box)
        return page

    def _study(self, s: Settings) -> QWidget:
        self.new_per_day = QSpinBox(minimum=0, maximum=MAX_NEW_PER_DAY, value=s.study_new_per_day)
        self.include_known = QCheckBox("Also review the words marked as known", checked=s.study_include_known)
        self.retention = QDoubleSpinBox(minimum=RETENTION_RANGE[0], maximum=RETENTION_RANGE[1], singleStep=0.01,
                                        decimals=2, value=s.study_retention)
        self.anki_auto = QCheckBox("Send each new word to Anki too, when it is open with AnkiConnect",
                                   checked=s.anki_auto_send)
        self.game_voice = QCheckBox("Keep the game's voice with each word added", checked=s.game_voice)
        page = QWidget()
        form = QFormLayout(page)
        form.addRow("New words a day", self.new_per_day)
        form.addRow(self.include_known)
        form.addRow("Remembered", self.retention)
        form.addRow(_note("How likely you should be to remember a word when it comes back. "
                          "Higher: it comes back sooner, and there are more reviews a day."))
        form.addRow(self.anki_auto)
        form.addRow("Voice of the words", self._voice_row(s.speech_voice))
        form.addRow(self.game_voice)
        form.addRow(_note("While hover is on, the last seconds of sound stay in memory; only the line of a word "
                          "you add is kept, with the word. Nothing else is recorded."))
        return page

    def _voice_row(self, current: str) -> QWidget:
        self.voice_box = _choices(((FIRST_VOICE_ID, FIRST_VOICE), *self._voices), current)
        if current and current not in dict(self._voices):  # uninstalled meanwhile: kept, it may come back
            self.voice_box.setItemText(self.voice_box.findData(current), NOT_INSTALLED)
        self.listen_button = QPushButton("Listen", toolTip="Say a few words with this voice")
        self.listen_button.clicked.connect(lambda: self._listen(self.voice_box.currentData()))
        self.voice_box.currentIndexChanged.connect(self._enable_listen)
        self._enable_listen()
        row = QWidget(toolTip="Windows says the word with its answer in Study (S). More voices: Windows "
                              "Settings → Time & language → Speech → Add voices (free)")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.voice_box, 1)
        layout.addWidget(self.listen_button)
        return row

    def _enable_listen(self) -> None:
        """Not for a voice no longer installed: Windows would say it with another one."""
        chosen = self.voice_box.currentData()
        installed = chosen == FIRST_VOICE_ID or chosen in dict(self._voices)
        self.listen_button.setEnabled(bool(self._voices) and self._listen is not None and installed)

    # --- result ------------------------------------------------------------------------------------
    def set_hotkey(self, name: str, combo: str) -> None:
        self.hotkey_edits[name].set_value(combo)

    def settings(self) -> Settings:
        return self._base.with_changes(
            use_gpu=self.use_gpu.isChecked(),
            preload_reader=self.preload.isChecked(),
            check_updates=self.check_updates.isChecked(),
            watch_screenshots=self.watch.isChecked(),
            screenshot_dirs=tuple(self.folders.item(i).text() for i in range(self.folders.count())),
            panel_follow=self.follow.isChecked(),
            panel_layout=self.layout_box.currentData(),
            panel_side=self.side_box.currentData(),
            panel_width=self.width_box.value(),
            study_new_per_day=self.new_per_day.value(),
            study_include_known=self.include_known.isChecked(),
            study_retention=round(self.retention.value(), 2),
            anki_auto_send=self.anki_auto.isChecked(),
            game_voice=self.game_voice.isChecked(),
            speech_voice=self.voice_box.currentData(),
            websocket=self.websocket.isChecked(),
            websocket_port=self.port_box.value(),
            **{name: edit.value() for name, edit in self.hotkey_edits.items()},
        )

    def accept(self) -> None:
        combos = {name: edit.value() for name, edit in self.hotkey_edits.items()}
        changed = [name for name, combo in combos.items() if combo != getattr(self._base, name)]
        problems = hotkey_problems(combos, changed)
        if problems:
            self.problem.setText("\n".join(problems))
            self.problem.show()
            return
        super().accept()
