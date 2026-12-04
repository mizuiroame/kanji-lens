"""Visual language: sumi-ink night reading room with a vermilion seal accent.

Designed to sit next to a game: dark, low-glare surfaces; warm paper-white
text; JLPT levels shown as a quiet underline ramp (easy = cool, hard = warm).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon

ASSETS = Path(__file__).resolve().parent.parent / "assets"

INK = "#14141a"  # window background
INK_RAISED = "#1d1d26"  # panels
INK_LINE = "#2c2c3a"  # hairlines
PAPER = "#ece5d3"  # primary text
PAPER_DIM = "#9a9384"  # secondary text / known words
RUBY = "#e9b872"  # furigana
SEAL = "#d9472b"  # vermilion accent: selection, primary action
SEAL_SOFT = "#d9472b33"

# N5 -> N1: teal to vermilion, matched lightness so none shouts.
JLPT_COLORS: dict[int, str] = {
    5: "#5fb3a1",
    4: "#6c9fd4",
    3: "#a08ad8",
    2: "#d68fb0",
    1: "#e06d55",
}
UNLEVELED = "#7d7d92"

_JP_FONT_CANDIDATES = [
    "Noto Serif CJK JP",
    "Noto Serif JP",
    "Source Han Serif JP",
    "Yu Mincho",
    "Noto Sans CJK JP",
    "Noto Sans JP",
    "Yu Gothic UI",
    "Meiryo",
]
# Lists and text boxes: without naming one, Windows picks a pixelated font for the Japanese in them.
_JP_UI_FONT_CANDIDATES = ["Noto Sans JP", "Noto Sans CJK JP", "Yu Gothic UI", "Meiryo", "Yu Gothic"]
JAPANESE_LIST_SCALE = 0.7  # of the reader's size
JAPANESE_LIST_MIN_PT = 14
BASE_PT = 10.5
_UI_FONT_CANDIDATES = ["Inter", "Noto Sans", "Segoe UI", "Cantarell", "DejaVu Sans"]


def _first_available(candidates: list[str]) -> str:
    families = set(QFontDatabase.families())
    return next((name for name in candidates if name in families), "")


def japanese_font(point_size: int) -> QFont:
    """Mincho-style serif reads like a game script; falls back to any JP font."""
    font = QFont(_first_available(_JP_FONT_CANDIDATES))
    font.setPointSize(point_size)
    return font


def app_icon() -> QIcon:
    return QIcon(str(ASSETS / "kanjilens.ico"))


def ui_font_family() -> str:
    return _first_available(_UI_FONT_CANDIDATES) or "sans-serif"


def japanese_css(reader_points: int, percent: int = 100) -> str:
    """Style for Japanese in lists and text boxes, big enough to tell the strokes of a kanji."""
    points = max(JAPANESE_LIST_MIN_PT, round(reader_points * JAPANESE_LIST_SCALE)) * percent / 100
    return f"font-family: {_css_families()}; font-size: {points:.1f}pt;"


def _css_families() -> str:
    names = [ui_font_family(), _first_available(_JP_UI_FONT_CANDIDATES)]
    return ", ".join(f'"{name}"' for name in names if name)


def jlpt_color(level: int | None) -> QColor:
    return QColor(JLPT_COLORS.get(level, UNLEVELED) if level else UNLEVELED)


def stylesheet() -> str:
    return f"""
    QWidget {{ background: {INK}; color: {PAPER}; font-family: {_css_families()}; font-size: {BASE_PT}pt; }}
    QMainWindow::separator {{ background: {INK_LINE}; width: 1px; height: 1px; }}
    QToolBar {{ background: {INK}; border: none; border-bottom: 1px solid {INK_LINE}; padding: 6px 10px; spacing: 6px; }}
    QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 6px 12px; color: {PAPER}; }}
    QToolButton:hover {{ background: {INK_RAISED}; border-color: {INK_LINE}; }}
    QToolButton:pressed {{ background: {SEAL_SOFT}; }}
    QToolButton:checked {{ border-color: {SEAL}; color: {RUBY}; }}
    QToolButton#primary {{ background: {SEAL}; color: #fff7ec; font-weight: 600; }}
    QToolButton#primary:hover {{ background: #e65a3d; }}
    QPlainTextEdit, QLineEdit, QTextBrowser, QListWidget {{
        background: {INK_RAISED}; border: 1px solid {INK_LINE}; border-radius: 8px; padding: 8px;
        selection-background-color: {SEAL};
    }}
    QPlainTextEdit:focus, QLineEdit:focus, QListWidget:focus {{ border-color: {SEAL}; }}
    QPushButton {{ background: {INK_RAISED}; border: 1px solid {INK_LINE}; border-radius: 6px; padding: 6px 14px; }}
    QPushButton:hover {{ border-color: {PAPER_DIM}; }}
    QPushButton:pressed {{ background: {SEAL_SOFT}; }}
    QPushButton:default {{ border-color: {SEAL}; }}
    QLabel#caption {{ color: {PAPER_DIM}; font-size: 9pt; }}
    QLabel#heading {{ color: {RUBY}; font-size: 15pt; font-weight: 600; padding-bottom: 6px; }}
    QLabel#problem {{ color: {SEAL}; }}
    QSpinBox, QDoubleSpinBox, QComboBox {{
        background: {INK_RAISED}; border: 1px solid {INK_LINE}; border-radius: 6px; padding: 4px 8px;
    }}
    QStatusBar {{ color: {PAPER_DIM}; border-top: 1px solid {INK_LINE}; }}
    QTabWidget::pane {{ border: none; }}
    QTabBar::tab {{ background: transparent; color: {PAPER_DIM}; padding: 8px 14px; border-bottom: 2px solid transparent; }}
    QTabBar::tab:selected {{ color: {PAPER}; border-bottom-color: {SEAL}; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; }}
    QScrollBar::handle:vertical {{ background: {INK_LINE}; border-radius: 5px; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QMenu {{ background: {INK_RAISED}; border: 1px solid {INK_LINE}; padding: 4px; }}
    QMenu::item {{ padding: 6px 18px; border-radius: 4px; }}
    QMenu::item:selected {{ background: {SEAL}; }}
    QSplitter::handle {{ background: {INK_LINE}; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; }}
    QRadioButton::indicator {{ width: 12px; height: 12px; border-radius: 8px; border: 2px solid {PAPER_DIM}; }}
    QRadioButton::indicator:checked {{ background: {SEAL}; border-color: {SEAL}; }}
    QRadioButton::indicator:hover {{ border-color: {PAPER}; }}
    """
