"""Shared layout pieces for the three pages."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from . import theme
from .state import META_LABELS, meta_value
from .widgets import SegmentedControl, section_header, separator

INSPECTOR_WIDTH = 330


def spectrum_colors(spectra, key):
    """Viridis colours by *key*; returns (colours, values, (vmin, vmax) or None)."""
    import matplotlib as mpl
    v = np.array([meta_value(s, key) for s in spectra], float)
    if len(v) == 0:
        return [], v, None
    if key == "direction":           # categorical: charge / discharge / rest
        return [DIRECTION_COLORS.get(x, "#8E8E93") for x in v], v, (-1.0, 1.0)
    if len(v) == 1:
        return [theme.SERIES[0]], v, None
    cmap = mpl.colormaps["viridis"]
    if np.all(np.isfinite(v)) and np.ptp(v) > 0:
        t = (v - v.min()) / np.ptp(v)
        rng = (float(v.min()), float(v.max()))
    else:
        t = np.linspace(0, 1, len(v))
        rng = None
    return [cmap(0.05 + 0.9 * x) for x in t], v, rng


DIRECTION_COLORS = {1.0: "#007AFF", -1.0: "#FF9500", 0.0: "#8E8E93"}


def add_colorbar(fig, ax, key, rng):
    if rng is None:
        return
    if key == "direction":           # two or three fixed colours: a small legend, not a colour bar
        from matplotlib.lines import Line2D
        h = [Line2D([], [], color=c, lw=2, marker="o", ms=4, label=t)
             for c, t in ((DIRECTION_COLORS[1.0], "charge (I > 0)"), (DIRECTION_COLORS[-1.0], "discharge (I < 0)"),
                          (DIRECTION_COLORS[0.0], "rest"))]
        # a figure-level legend, so the page's own spectrum legend does not replace it
        fig.legend(handles=h, loc="lower right", bbox_to_anchor=(0.99, 0.01), bbox_transform=ax.transAxes,
                   fontsize=8, framealpha=0.85)
        return
    import matplotlib as mpl
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import LinearSegmentedColormap, Normalize
    base = mpl.colormaps["viridis"]
    cmap = LinearSegmentedColormap.from_list("v", base(np.linspace(0.05, 0.95, 256)))
    cb = fig.colorbar(ScalarMappable(Normalize(*rng), cmap), ax=ax, fraction=0.045, pad=0.02, aspect=30)
    cb.set_label(META_LABELS.get(key, key))
    cb.outline.set_visible(False)


def dot_icon(color, size=10) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    if isinstance(color, tuple):
        c = QColor.fromRgbF(*color[:3])
    else:
        c = QColor(color)
    p.setBrush(c)
    p.setPen(Qt.NoPen)
    p.drawEllipse(2, 2, size * 2 - 4, size * 2 - 4)
    p.end()
    return QIcon(pm)


class Page(QWidget):
    """Content area on the left, inspector on the right."""

    def __init__(self, state, view_labels=None):
        super().__init__()
        self.state = state
        self.setObjectName("page")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        content = QWidget()
        content.setObjectName("content")
        self.content = QVBoxLayout(content)
        self.content.setContentsMargins(16, 14, 12, 14)
        self.content.setSpacing(12)
        outer.addWidget(content, 1)
        self.views = None
        self.view_switch = None
        if view_labels:
            bar = QHBoxLayout()
            self.view_switch = SegmentedControl(view_labels)
            bar.addWidget(self.view_switch)
            bar.addStretch(1)
            self.view_bar = bar
            self.content.addLayout(bar)
            self.views = QStackedWidget()
            self.content.addWidget(self.views, 1)
            self.view_switch.currentChanged.connect(self.views.setCurrentIndex)
        # inspector: a scrolling settings column with a pinned action footer
        self.side = QWidget()
        self.side.setObjectName("inspectorColumn")
        side_lay = QHBoxLayout(self.side)
        side_lay.setContentsMargins(0, 0, 0, 0)
        side_lay.setSpacing(0)
        line = QFrame()
        line.setObjectName("separator")
        line.setFixedWidth(1)
        line.setMaximumHeight(16777215)
        line.setStyleSheet("")
        side_lay.addWidget(line)
        col = QWidget()
        col_lay = QVBoxLayout(col)
        col_lay.setContentsMargins(0, 0, 0, 0)
        col_lay.setSpacing(0)
        side_lay.addWidget(col)
        self.inspector_scroll = QScrollArea()
        self.inspector_scroll.setObjectName("inspector")
        self.inspector_scroll.setWidgetResizable(True)
        self.inspector_scroll.setFixedWidth(INSPECTOR_WIDTH)
        self.inspector_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("inspectorBody")
        body.setMaximumWidth(INSPECTOR_WIDTH - 4)
        self.inspector = QVBoxLayout(body)
        self.inspector.setContentsMargins(16, 14, 16, 16)
        self.inspector.setSpacing(8)
        self.inspector_scroll.setWidget(body)
        col_lay.addWidget(self.inspector_scroll, 1)
        # run buttons live here, always visible (not scrolled away below the settings)
        self.footer = QWidget()
        self.footer.setObjectName("inspectorFooter")
        self.footer.setFixedWidth(INSPECTOR_WIDTH)
        self.footer_lay = QVBoxLayout(self.footer)
        self.footer_lay.setContentsMargins(16, 10, 16, 12)
        self.footer_lay.setSpacing(6)
        self.footer.hide()
        col_lay.addWidget(self.footer)
        outer.addWidget(self.side)
        self._main_inspector = self.inspector
        self._first_section = True

    def begin_actions(self):
        """Widgets added from here on go to the pinned footer of the inspector."""
        self.footer.show()
        self.inspector = self.footer_lay

    def section(self, title):
        if title == "Run":                 # the run buttons are pinned below the settings
            self.begin_actions()
            return
        if not self._first_section:
            self.inspector.addSpacing(6)
            self.inspector.addWidget(separator())
        self._first_section = False
        self.inspector.addWidget(section_header(title))

    def finish_inspector(self):
        self.inspector = self._main_inspector
        self.inspector.addStretch(1)

    def view_page(self):
        w = QWidget()
        w.setObjectName("content")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.views.addWidget(w)
        return lay

    def refresh_theme(self):
        """Called after an appearance change: redraw everything."""
        self.redraw()

    def redraw(self):  # pragma: no cover - overridden
        pass


def num_text(v, digits=4):
    """Compact, never-truncated number text for editable fields: plain for
    0.01 <= |v| < 1e4, otherwise scientific with a short exponent (1e-4, 2.5e+6)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not np.isfinite(v):
        return str(v)
    if v == 0 or 1e-2 <= abs(v) < 1e4:
        return f"{v:.{digits}g}"
    m, e = f"{v:.{digits - 1}e}".split("e")
    m = m.rstrip("0").rstrip(".")
    return f"{m}e{int(e)}" if int(e) < 0 else f"{m}e+{int(e)}"


def fmt(v, digits=4):
    if v is None:
        return "—"
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not np.isfinite(v):
        return "—"
    return f"{v:.{digits}g}"


def expanding(w):
    w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    return w
