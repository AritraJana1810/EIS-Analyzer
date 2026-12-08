"""Colours, fonts, Qt style sheet and matplotlib style for the desktop app.

Colours follow the light/dark system palettes used by macOS (system blue
accent, grouped backgrounds, separators)."""
from __future__ import annotations

import sys

from PySide6.QtGui import QFont, QFontDatabase

LIGHT = dict(
    name="light",
    bg="#F5F5F7", sidebar="#EBEBEF", card="#FFFFFF", border="#E2E2E7", text="#1D1D1F", text2="#6E6E73",
    text3="#AEAEB2", accent="#007AFF", accent_hover="#0068DB", accent_text="#FFFFFF", control="#FFFFFF",
    control_border="#D1D1D6", selection="#DCEBFF", selection_text="#1D1D1F", seg_bg="#E3E3E8",
    seg_checked="#FFFFFF", danger="#FF3B30", success="#28A745", warning="#C77700", grid="#ECECF0",
    track_off="#D1D1D6", header_bg="#F7F7F9", scroll="#C7C7CC",
)
DARK = dict(
    name="dark",
    bg="#1C1C1E", sidebar="#242426", card="#2C2C2E", border="#3A3A3C", text="#F5F5F7", text2="#A1A1A6",
    text3="#636366", accent="#0A84FF", accent_hover="#409CFF", accent_text="#FFFFFF", control="#3A3A3C",
    control_border="#4A4A4D", selection="#0B4A8F", selection_text="#FFFFFF", seg_bg="#3A3A3C",
    seg_checked="#636366", danger="#FF453A", success="#32D74B", warning="#FFD60A", grid="#3A3A3C",
    track_off="#48484A", header_bg="#323234", scroll="#545458",
)

# categorical series colours (system colours)
SERIES = ["#007AFF", "#FF9500", "#34C759", "#FF2D55", "#AF52DE", "#5AC8FA", "#FFCC00", "#A2845E"]

_current = dict(LIGHT)


def current() -> dict:
    return _current


def set_theme(name: str) -> dict:
    _current.clear()
    _current.update(DARK if name == "dark" else LIGHT)
    return _current


def ui_font_family() -> str:
    fams = set(QFontDatabase.families())
    for f in (".AppleSystemUIFont", "SF Pro Text", "SF Pro", "Segoe UI Variable Text", "Segoe UI",
              "Inter", "Helvetica Neue", "Arial"):
        if f in fams:
            return f
    return QFont().defaultFamily()


def mono_font_family() -> str:
    fams = set(QFontDatabase.families())
    for f in ("SF Mono", "Menlo", "Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono"):
        if f in fams:
            return f
    return "monospace"


def base_point_size() -> float:
    return 13.0 if sys.platform == "darwin" else 9.5


def _check_path() -> str:
    import os
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "check.png").replace("\\", "/")


def stylesheet(t: dict) -> str:
    fam = ui_font_family()
    mono = mono_font_family()
    return f"""
* {{ font-family: "{fam}"; }}
QMainWindow, QDialog {{ background: {t['bg']}; }}
QWidget {{ color: {t['text']}; }}
QWidget#page, QWidget#content {{ background: {t['bg']}; }}
QToolTip {{ background: {t['card']}; color: {t['text']}; border: 1px solid {t['border']};
           border-radius: 6px; padding: 5px 7px; }}

/* ---------- toolbar ---------- */
QToolBar {{ background: {t['bg']}; border: none; border-bottom: 1px solid {t['border']};
           padding: 6px 10px; spacing: 6px; }}
QToolButton {{ background: transparent; border: none; border-radius: 7px; padding: 5px 8px;
              color: {t['text']}; }}
QToolButton:hover {{ background: {t['seg_bg']}; }}
QToolButton:checked {{ background: {t['seg_bg']}; }}

/* ---------- sidebar ---------- */
QWidget#sidebar {{ background: {t['sidebar']}; border-right: 1px solid {t['border']}; }}
QLabel#sectionHeader {{ color: {t['text2']}; font-weight: 600; letter-spacing: 0.4px;
                        padding-top: 6px; }}
QLabel#appTitle {{ font-weight: 700; }}
QLabel#secondary {{ color: {t['text2']}; }}
QLabel#tertiary {{ color: {t['text3']}; }}
QLabel#error {{ color: {t['danger']}; }}
QLabel#ok {{ color: {t['success']}; }}
QLabel#warning {{ color: {t['warning']}; }}

QListWidget {{ background: transparent; border: none; outline: 0; }}
QListWidget::item {{ padding: 4px 6px; border-radius: 6px; margin: 1px 0px; }}
QListWidget::item:selected {{ background: {t['selection']}; color: {t['selection_text']}; }}
QListWidget::item:hover:!selected {{ background: {t['seg_bg']}; }}
QListWidget::indicator, QTableWidget::indicator {{ width: 14px; height: 14px; border-radius: 4px;
        border: 1.5px solid {t['control_border']}; background: {t['control']}; }}
QListWidget::indicator:checked, QTableWidget::indicator:checked {{ background: {t['accent']}; border-color: {t['accent']};
        image: url("{_check_path()}"); }}

/* ---------- cards ---------- */
QFrame#card {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 12px; }}
QLabel#cardTitle {{ font-weight: 600; }}
QFrame#tile {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 10px; }}
QLabel#tileCaption {{ color: {t['text2']}; }}
QLabel#tileValue {{ font-weight: 600; }}
QFrame#tile[tone="good"] {{ border: 1px solid {t['success']}; }}
QFrame#tile[tone="good"] QLabel#tileValue {{ color: {t['success']}; }}
QFrame#tile[tone="warn"] {{ border: 1px solid {t['warning']}; }}
QFrame#tile[tone="warn"] QLabel#tileValue {{ color: {t['warning']}; }}
QFrame#tile[tone="bad"] {{ border: 1px solid {t['danger']}; }}
QFrame#tile[tone="bad"] QLabel#tileValue {{ color: {t['danger']}; }}
QFrame#emptyState {{ background: {t['card']}; border: 2px dashed {t['control_border']}; border-radius: 18px; }}

/* ---------- inspector ---------- */
QScrollArea#inspector, QWidget#inspectorBody, QWidget#inspectorColumn {{ background: {t['bg']}; border: none; }}
QWidget#inspectorFooter {{ background: {t['bg']}; border-top: 1px solid {t['border']}; }}
QWidget#inspectorColumn {{ border-left: 1px solid {t['border']}; }}
QFrame#separator {{ background: {t['border']}; max-height: 1px; min-height: 1px; border: none; }}

/* ---------- controls ---------- */
QPushButton {{ background: {t['control']}; border: 1px solid {t['control_border']}; border-radius: 7px;
              padding: 5px 12px; min-height: 18px; }}
QPushButton:hover {{ border-color: {t['text3']}; }}
QPushButton:pressed {{ background: {t['seg_bg']}; }}
QPushButton:disabled {{ color: {t['text3']}; }}
QPushButton[primary="true"] {{ background: {t['accent']}; color: {t['accent_text']}; border: 1px solid {t['accent']};
                               font-weight: 600; }}
QPushButton[primary="true"]:hover {{ background: {t['accent_hover']}; border-color: {t['accent_hover']}; }}
QPushButton[primary="true"]:disabled {{ background: {t['track_off']}; border-color: {t['track_off']}; }}
QPushButton[flat="true"] {{ background: transparent; border: none; color: {t['accent']}; padding: 3px 4px; }}
QPushButton[flat="true"]:hover {{ text-decoration: underline; }}
QPushButton#iconButton {{ background: transparent; border: none; padding: 3px; border-radius: 6px; }}
QPushButton#iconButton:hover {{ background: {t['seg_bg']}; }}
QPushButton#iconButton:checked {{ background: {t['selection']}; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {t['control']}; border: 1px solid {t['control_border']};
        border-radius: 7px; padding: 4px 8px; min-height: 18px; selection-background-color: {t['accent']}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 2px solid {t['accent']}; padding: 3px 7px; }}
QLineEdit#mono {{ font-family: "{mono}"; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 8px;
        selection-background-color: {t['accent']}; selection-color: white; padding: 4px; outline: 0; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0px; border: none; }}

/* ---------- segmented control ---------- */
QFrame#segmented {{ background: {t['seg_bg']}; border-radius: 8px; }}
QFrame#segmented QPushButton {{ background: transparent; border: none; border-radius: 6px; padding: 4px 12px;
        color: {t['text']}; min-height: 16px; }}
QFrame#segmented QPushButton:checked {{ background: {t['seg_checked']}; font-weight: 600; }}
QFrame#segmented QPushButton:hover:!checked {{ color: {t['text2']}; }}

/* ---------- tables ---------- */
QTableView, QTableWidget {{ background: {t['card']}; border: none; gridline-color: {t['grid']};
        selection-background-color: {t['selection']}; selection-color: {t['selection_text']};
        alternate-background-color: {t['header_bg']}; }}
QHeaderView::section {{ background: {t['header_bg']}; color: {t['text2']}; border: none;
        border-bottom: 1px solid {t['border']}; padding: 5px 6px; font-weight: 600; }}
QTableCornerButton::section {{ background: {t['header_bg']}; border: none; }}

/* ---------- scrollbars ---------- */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t['scroll']}; border-radius: 3px; min-height: 30px; margin: 0 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['scroll']}; border-radius: 3px; min-width: 30px; margin: 2px 0; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* ---------- misc ---------- */
QProgressBar {{ background: {t['seg_bg']}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {t['accent']}; border-radius: 3px; }}
QStatusBar {{ background: {t['bg']}; color: {t['text2']}; border-top: 1px solid {t['border']}; }}
QSplitter::handle {{ background: transparent; }}
QTextBrowser {{ background: {t['card']}; border: none; padding: 16px; }}
QMenu {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 5px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t['accent']}; color: white; }}
"""


def mpl_rc(t: dict) -> dict:
    return {
        "font.family": "sans-serif",
        "font.sans-serif": ["SF Pro Text", "Segoe UI", "Inter", "Helvetica Neue", "Arial", "DejaVu Sans"],
        "font.size": 9.5,
        "figure.dpi": 100,
        "axes.facecolor": t["card"],
        "figure.facecolor": t["card"],
        "savefig.facecolor": "white",
        "axes.edgecolor": t["text3"],
        "axes.labelcolor": t["text"],
        "axes.titlecolor": t["text"],
        "axes.titlesize": 10,
        "axes.titleweight": "semibold",
        "axes.labelsize": 9.5,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.axisbelow": True,
        "axes.prop_cycle": __import__("cycler").cycler(color=SERIES),
        "grid.color": t["grid"],
        "grid.linewidth": 0.8,
        "xtick.color": t["text2"],
        "ytick.color": t["text2"],
        "xtick.labelcolor": t["text2"],
        "ytick.labelcolor": t["text2"],
        "text.color": t["text"],
        "legend.frameon": False,
        "legend.fontsize": 8.5,
        "lines.linewidth": 1.6,
        "lines.markersize": 4,
        "mathtext.default": "regular",
    }
