"""The Progress tab: today at a glance, the last two weeks, how much of each JLPT level you have, and the
words you keep looking up (one click puts them in Study, with the sentence they were last looked up in)."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ..known import KnownStore
from ..progress import Day, ProgressStore, coverage
from ..study import StudyStore
from . import theme

DAYS_SHOWN = 14
CHART_HEIGHT = 150
BAR_GAP = 2  # px of surface between bars, at the least
BAR_SHARE = 0.6  # of its day's room: thin bars
BAR_MAX_PX = 26
BAR_RADIUS = 4
LABEL_ROOM = 18  # under the bars, for "today"
TOP_ROOM = 18  # over them, for the busiest day's number
METER_HEIGHT = 8
LEVELS = (5, 4, 3, 2, 1)
NO_WORDS = "Words you look up three times or more in a month appear here, to add to Study in one click."


def percent(share: float | None) -> str:
    return "–" if share is None else f"{round(share * 100)}%"


def _section(title: str) -> QLabel:
    label = QLabel(title)
    label.setObjectName("section")
    label.setStyleSheet(f"color:{theme.PAPER}; font-weight:600; margin-top:14px;")
    return label


def _caption(text: str = "") -> QLabel:
    label = QLabel(text, wordWrap=True)
    label.setObjectName("caption")
    return label


class Tile(QFrame):
    """A number and what it counts."""

    def __init__(self, caption: str) -> None:
        super().__init__()
        self.setStyleSheet(f"Tile {{ background:{theme.INK_RAISED}; border-radius:6px; }} "
                           "Tile QLabel { background:transparent; }")
        self.value = QLabel("0")
        self.value.setStyleSheet(f"color:{theme.PAPER}; font-size:20pt; font-weight:600;")
        name = _caption(caption)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(0)
        layout.addWidget(self.value)
        layout.addWidget(name)

    def text(self) -> str:
        return self.value.text()


class DaysChart(QWidget):
    """Lines read a day: one bar a day, today in the accent colour; the rest of the day on hover."""

    def __init__(self) -> None:
        super().__init__()
        self.days: list[Day] = []
        self.setMinimumHeight(CHART_HEIGHT)
        self.setMouseTracking(True)

    def set_days(self, days: list[Day]) -> None:
        self.days = days
        self.update()

    def _bars(self) -> list[QRectF]:
        if not self.days:
            return []
        width = self.width() / len(self.days)
        room = self.height() - LABEL_ROOM - TOP_ROOM
        most = max(1, max(d.lines for d in self.days))
        bars = []
        for i, day in enumerate(self.days):
            height = room * day.lines / most if day.lines else 0
            bar_width = max(1.0, min(BAR_MAX_PX, width * BAR_SHARE, width - BAR_GAP))
            x = i * width + (width - bar_width) / 2
            bars.append(QRectF(x, TOP_ROOM + room - height, bar_width, height))
        return bars

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        baseline = self.height() - LABEL_ROOM
        painter.setPen(QColor(theme.INK_LINE))
        painter.drawLine(0, baseline, self.width(), baseline)
        bars = self._bars()
        busiest = max(range(len(bars)), key=lambda i: self.days[i].lines, default=None)
        for i, bar in enumerate(bars):
            if bar.height() <= 0:
                continue
            today = i == len(bars) - 1
            color = QColor(theme.SEAL if today else theme.PAPER_DIM)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(bar, BAR_RADIUS, BAR_RADIUS)
            painter.drawRect(QRectF(bar.x(), bar.y() + min(BAR_RADIUS, bar.height() / 2), bar.width(),
                                    bar.height() - min(BAR_RADIUS, bar.height() / 2)))  # square at the baseline
        painter.setPen(QColor(theme.PAPER_DIM))
        if busiest is not None and self.days[busiest].lines:
            bar = bars[busiest]
            painter.drawText(QRectF(bar.x() - 20, bar.y() - TOP_ROOM, bar.width() + 40, TOP_ROOM),
                             Qt.AlignmentFlag.AlignCenter, str(self.days[busiest].lines))
        if bars:
            last = bars[-1]
            painter.drawText(QRectF(last.x() - 30, baseline, last.width() + 30, LABEL_ROOM),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "today")
        painter.end()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self.days:
            return
        index = min(len(self.days) - 1, max(0, int(event.position().x() * len(self.days) / max(1, self.width()))))
        day = self.days[index]
        QToolTip.showText(event.globalPosition().toPoint() + QPoint(12, 12),
                          f"{day.date:%a %d %b}\n{day.lines} lines read, {percent(day.understood)} of their words "
                          f"known\n{day.lookups} looked up · {day.added} added to Study · {day.reviews} reviews", self)


class Meter(QWidget):
    """How much of a JLPT level you have."""

    def __init__(self, level: int) -> None:
        super().__init__()
        self.level, self.have, self.total = level, 0, 0
        self.setFixedHeight(METER_HEIGHT)
        self.setMinimumWidth(120)

    def set_value(self, have: int, total: int) -> None:
        self.have, self.total = have, total
        self.setToolTip(f"N{self.level}: you know {have} of its {total} words")
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        track = QRectF(0, 0, self.width(), self.height())
        painter.setBrush(QColor(theme.INK_LINE))
        painter.drawRoundedRect(track, METER_HEIGHT / 2, METER_HEIGHT / 2)
        if self.total and self.have:
            share = self.have / self.total
            painter.setBrush(theme.jlpt_color(self.level))
            painter.drawRoundedRect(QRectF(0, 0, max(METER_HEIGHT, self.width() * share), self.height()),
                                    METER_HEIGHT / 2, METER_HEIGHT / 2)
        painter.end()


class ProgressPanel(QWidget):
    studyRequested = Signal(str, str, int)  # lemma, sentence, where it starts

    def __init__(self, progress: ProgressStore, study: StudyStore, known: KnownStore,
                 jlpt_lists: Callable[[], dict[int, set[str]]]) -> None:
        super().__init__()
        self._progress, self._study, self._known, self._jlpt_lists = progress, study, known, jlpt_lists
        self.suggestion_buttons: list[QPushButton] = []

        self.tiles = {key: Tile(name) for key, name in (
            ("lines", "lines read"), ("understood", "of their words known"), ("lookups", "words looked up"),
            ("added", "added to Study"), ("reviews", "reviews"))}
        tiles = QHBoxLayout()
        for tile in self.tiles.values():
            tiles.addWidget(tile)

        self.chart = DaysChart()
        self.trend = _caption()

        self.meters = {level: Meter(level) for level in LEVELS}
        self.meter_counts = {level: _caption() for level in LEVELS}
        meters = QGridLayout()
        meters.setColumnStretch(1, 1)
        for row, level in enumerate(LEVELS):
            name = QLabel(f"N{level}")
            name.setStyleSheet(f"color:{theme.PAPER};")
            meters.addWidget(name, row, 0)
            meters.addWidget(self.meters[level], row, 1, Qt.AlignmentFlag.AlignVCenter)
            meters.addWidget(self.meter_counts[level], row, 2)

        self.suggestions = QVBoxLayout()
        self.no_suggestions = _caption(NO_WORDS)

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.addWidget(_section("Today"))
        layout.addLayout(tiles)
        layout.addWidget(_section(f"Lines read, the last {DAYS_SHOWN} days"))
        layout.addWidget(self.chart)
        layout.addWidget(self.trend)
        layout.addWidget(_section("JLPT words you have"))
        layout.addWidget(_caption("Your known words, and the Study words you remember well."))
        layout.addLayout(meters)
        layout.addWidget(_section("Looked up often"))
        layout.addWidget(self.no_suggestions)
        layout.addLayout(self.suggestions)
        layout.addStretch(1)
        scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        scroll.setWidget(body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

    def refresh(self) -> None:
        days = self._progress.days(DAYS_SHOWN)
        today = days[-1]
        for key, value in (("lines", today.lines), ("lookups", today.lookups), ("added", today.added),
                           ("reviews", today.reviews)):
            self.tiles[key].value.setText(str(value))
        self.tiles["understood"].value.setText(percent(today.understood))
        self.chart.set_days(days)
        self.trend.setText(self._trend(days))
        known = set(self._known.words())
        have = known | self._study.learned_lemmas()
        for level, (got, total) in coverage(self._jlpt_lists(), have).items():
            if level in self.meters:
                self.meters[level].set_value(got, total)
                self.meter_counts[level].setText(f"{got} / {total}")
        self._fill_suggestions(known)

    @staticmethod
    def _trend(days: list[Day]) -> str:
        def share(week: list[Day]) -> float | None:
            words = sum(d.words for d in week)
            return sum((d.understood or 0) * d.words for d in week) / words if words else None

        this, before = share(days[-7:]), share(days[-14:-7])
        if this is None:
            return "Read something in a game and it shows here: how many lines, and how much of them you knew."
        text = f"This week you knew {percent(this)} of the words you read"
        return text + (f" ({percent(before)} the week before)." if before is not None else ".")

    def _fill_suggestions(self, known: set[str]) -> None:
        while self.suggestions.count():
            item = self.suggestions.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.suggestion_buttons = []
        studied = set(self._study.lemmas())
        often = self._progress.often_looked_up(leave_out=known | studied)
        self.no_suggestions.setVisible(not often)
        for item in often:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            word = QLabel(item.lemma)
            word.setFont(theme.japanese_font(16))
            line.addWidget(word)
            line.addWidget(_caption(f"looked up {item.times} times"), 1)
            button = QPushButton("+ Study")
            button.setProperty("lemma", item.lemma)
            button.setToolTip(f"Study it with the sentence: {item.sentence}" if item.sentence else "Study it")
            button.clicked.connect(lambda _=False, o=item: self.studyRequested.emit(o.lemma, o.sentence, o.start))
            line.addWidget(button)
            self.suggestions.addWidget(row)
            self.suggestion_buttons.append(button)
