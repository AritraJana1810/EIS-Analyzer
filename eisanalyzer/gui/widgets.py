"""Reusable widgets: iOS-style switch, segmented control, cards, metric
tiles, plot cards (matplotlib) and a pandas table model."""
from __future__ import annotations

import os

os.environ.setdefault("QT_API", "pyside6")

import numpy as np
import pandas as pd
from PySide6.QtCore import (QAbstractTableModel, QEasingCurve, QModelIndex, QPropertyAnimation, QRectF, QSize, Qt,
                            Signal, Property)
from PySide6.QtGui import QColor, QPainter, QFont
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

import matplotlib

matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from . import theme  # noqa: E402

try:
    import qtawesome as qta
except Exception:  # pragma: no cover
    qta = None


def icon(name: str, color: str | None = None):
    if qta is None:
        from PySide6.QtGui import QIcon
        return QIcon()
    return qta.icon(name, color=color or theme.current()["text"])


# ---------------------------------------------------------------------------
class Switch(QAbstractButton):
    """iOS-style toggle switch with optional label on the right."""

    def __init__(self, text: str = "", checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self._label = text
        self._offset = 1.0 if checked else 0.0
        self.setChecked(checked)
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.InOutCubic)
        self.toggled.connect(self._animate)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def _get(self):
        return self._offset

    def _set(self, v):
        self._offset = v
        self.update()

    offset = Property(float, _get, _set)

    def _animate(self, on):
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def setText(self, t):  # noqa: N802
        self._label = t
        self.updateGeometry()
        self.update()

    def text(self):
        return self._label

    def sizeHint(self):
        fm = self.fontMetrics()
        w = 36 + (10 + fm.horizontalAdvance(self._label) if self._label else 0)
        return QSize(w, max(22, fm.height() + 4))

    def paintEvent(self, _):
        t = theme.current()
        if self._anim.state() != QPropertyAnimation.Running:
            # state may have been changed with signals blocked (no animation)
            self._offset = 1.0 if self.isChecked() else 0.0
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        h = 20
        y = (self.height() - h) / 2
        track = QRectF(0, y, 34, h)
        on = QColor(t["accent"])
        off = QColor(t["track_off"])
        c = QColor(int(off.red() + (on.red() - off.red()) * self._offset),
                   int(off.green() + (on.green() - off.green()) * self._offset),
                   int(off.blue() + (on.blue() - off.blue()) * self._offset))
        if not self.isEnabled():
            c.setAlpha(110)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(track, h / 2, h / 2)
        d = h - 4
        x = 2 + self._offset * (34 - d - 4)
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawEllipse(QRectF(x, y + 2.6, d, d))
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, y + 2, d, d))
        if self._label:
            p.setPen(QColor(t["text"] if self.isEnabled() else t["text3"]))
            p.setFont(self.font())
            p.drawText(QRectF(44, 0, self.width() - 44, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self._label)
        p.end()


# ---------------------------------------------------------------------------
class SegmentedControl(QFrame):
    currentChanged = Signal(int)

    def __init__(self, labels, parent=None, icons=None):
        super().__init__(parent)
        self.setObjectName("segmented")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = []
        for i, lab in enumerate(labels):
            b = QPushButton(lab)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            if icons and icons[i]:
                b.setIcon(icon(icons[i]))
            self.group.addButton(b, i)
            lay.addWidget(b)
            self.buttons.append(b)
        self.buttons[0].setChecked(True)
        self.group.idClicked.connect(self.currentChanged.emit)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)

    def currentIndex(self):
        return self.group.checkedId()

    def setCurrentIndex(self, i, emit=True):
        self.buttons[i].setChecked(True)
        if emit:
            self.currentChanged.emit(i)

    def currentText(self):
        return self.buttons[self.currentIndex()].text()


# ---------------------------------------------------------------------------
class Card(QFrame):
    def __init__(self, title: str | None = None, parent=None, margins=(14, 12, 14, 12)):
        super().__init__(parent)
        self.setObjectName("card")
        self.vbox = QVBoxLayout(self)
        self.vbox.setContentsMargins(*margins)
        self.vbox.setSpacing(8)
        self.header = QHBoxLayout()
        self.header.setSpacing(4)
        self.title_label = None
        if title is not None:
            self.title_label = QLabel(title)
            self.title_label.setObjectName("cardTitle")
            self.header.addWidget(self.title_label)
            self.header.addStretch(1)
            self.vbox.addLayout(self.header)

    def setTitle(self, t):  # noqa: N802
        if self.title_label:
            self.title_label.setText(t)


class MetricTile(QFrame):
    def __init__(self, caption: str, value: str = "—", parent=None):
        super().__init__(parent)
        self.setObjectName("tile")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 9)
        lay.setSpacing(1)
        self.cap = QLabel(caption)
        self._raw_caption = caption
        self.cap.setObjectName("tileCaption")
        f = self.cap.font()
        f.setPointSizeF(f.pointSizeF() * 0.92)
        self.cap.setFont(f)
        self.val = QLabel(value)
        self.val.setObjectName("tileValue")
        fv = self.val.font()
        fv.setPointSizeF(fv.pointSizeF() * 1.55)
        self.val.setFont(fv)
        self.val.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.cap)
        lay.addWidget(self.val)

    def set(self, value: str, tooltip: str | None = None, tone: str | None = None):
        """tone: "good" (green), "warn" (amber), "bad" (red) or None (neutral)."""
        from . import units
        self.cap.setText(units.unitize(self._raw_caption))
        self.val.setText(value)
        if tooltip:
            self.setToolTip(tooltip)
        if self.property("tone") != (tone or ""):
            self.setProperty("tone", tone or "")
            for w in (self, self.val):
                w.style().unpolish(w)
                w.style().polish(w)


def section_header(text: str) -> QLabel:
    lab = QLabel(text.upper())
    lab.setObjectName("sectionHeader")
    f = lab.font()
    f.setPointSizeF(f.pointSizeF() * 0.85)
    lab.setFont(f)
    return lab


def separator() -> QFrame:
    s = QFrame()
    s.setObjectName("separator")
    return s


def label(text: str, kind: str | None = None, wrap=False) -> QLabel:
    lab = QLabel(text)
    if kind:
        lab.setObjectName(kind)
    lab.setWordWrap(wrap)
    return lab


def primary_button(text: str, ic: str | None = None) -> QPushButton:
    b = QPushButton(text)
    b.setProperty("primary", True)
    b.setCursor(Qt.PointingHandCursor)
    if ic:
        b.setIcon(icon(ic, "#FFFFFF"))
        b.setProperty("icname", ic)
        b.setProperty("icwhite", True)
    return b


def button(text: str, ic: str | None = None) -> QPushButton:
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    if ic:
        b.setIcon(icon(ic))
        b.setProperty("icname", ic)
    return b


def link_button(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setProperty("flat", True)
    b.setCursor(Qt.PointingHandCursor)
    return b


# ---------------------------------------------------------------------------
def _file_stem(title):
    """'Nyquist fit · spectrum #1' -> 'Nyquist_fit_spectrum_1' (safe on every OS)."""
    import re
    return re.sub(r"[^A-Za-z0-9._-]+", "_", title).strip("_") or "plot"


class PlotCard(Card):
    """A card holding a matplotlib figure with home / zoom / pan / export
    buttons and an optional hover read-out."""

    def __init__(self, title: str, parent=None, min_height=260):
        super().__init__(title, parent, margins=(10, 10, 10, 6))
        # fixed screen resolution: never inherit a system matplotlibrc (which can e.g. set 200 dpi and
        # double every font); Qt scales the canvas itself on high-DPI displays
        self.fig = Figure(layout="constrained", dpi=100)
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setMinimumHeight(min_height)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._nav = NavigationToolbar2QT(self.canvas, self)
        self._nav.hide()
        self.btns = {}
        for key, ic, tip in (("home", "ph.arrow-counter-clockwise", "Reset view"),
                             ("zoom", "ph.magnifying-glass-plus", "Zoom to rectangle"),
                             ("pan", "ph.hand", "Pan"),
                             ("excel", "ph.table", "Export plotted data to Excel (.xlsx)…"),
                             ("save", "ph.image", "Export figure (PNG, SVG, PDF, TIFF)…")):
            b = QPushButton()
            b.setObjectName("iconButton")
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.setIconSize(QSize(16, 16))
            b.setCheckable(key in ("zoom", "pan"))
            self.btns[key] = (b, ic)
            self.header.addWidget(b)
        self.btns["home"][0].clicked.connect(self._home)
        self.btns["zoom"][0].clicked.connect(self._zoom)
        self.btns["pan"][0].clicked.connect(self._pan)
        self.btns["save"][0].clicked.connect(self.export)
        self.btns["excel"][0].clicked.connect(self.export_excel)
        # optional: callable returning {sheet: DataFrame}; otherwise data are read from the figure
        self.data_provider = None
        self.info_provider = None
        self.area_fn = None   # optional: returns the area (cm2) to use for unit labels of this card
        self.vbox.addWidget(self.canvas, 1)
        self._hover = []
        self._annot = None
        self.canvas.mpl_connect("motion_notify_event", self._on_move)
        self.refresh_icons()

    def refresh_icons(self):
        for b, ic in self.btns.values():
            b.setIcon(icon(ic, theme.current()["text2"]))

    # navigation
    def _home(self):
        self._nav.home()

    def _zoom(self):
        if self.btns["pan"][0].isChecked():
            self.btns["pan"][0].setChecked(False)
            self._nav.pan()
        self._nav.zoom()

    def _pan(self):
        if self.btns["zoom"][0].isChecked():
            self.btns["zoom"][0].setChecked(False)
            self._nav.zoom()
        self._nav.pan()

    def export(self):
        name = _file_stem(self.title_label.text() if self.title_label else "figure")
        fn, _ = QFileDialog.getSaveFileName(self, "Export figure", name + ".png",
                                            "PNG image (*.png);;SVG vector (*.svg);;PDF (*.pdf);;TIFF (*.tif)")
        if fn:
            self.fig.savefig(fn, dpi=300, facecolor="white" if theme.current()["name"] == "light" else self.fig.get_facecolor())

    def export_frames(self) -> dict:
        from ..export import figure_to_frames
        if self.data_provider is not None:
            frames = self.data_provider()
            if frames:
                return frames
        return figure_to_frames(self.fig)

    def export_excel(self):
        from ..export import write_excel
        from PySide6.QtWidgets import QMessageBox
        from . import units
        area = self._unit_area()
        frames = units.unit_frames(self.export_frames(), area)
        if not frames:
            QMessageBox.information(self, "Nothing to export", "This plot does not contain any data yet.")
            return
        name = _file_stem(self.title_label.text() if self.title_label else "plot")
        fn, _ = QFileDialog.getSaveFileName(self, "Export plot data", name + ".xlsx", "Excel workbook (*.xlsx)")
        if fn:
            if not fn.lower().endswith(".xlsx"):
                fn += ".xlsx"
            info = {"plot": self.title_label.text() if self.title_label else ""}
            if area:
                info["impedance normalisation"] = "Z x electrode area (Ohm cm2)"
            if self.info_provider is not None:
                info.update(self.info_provider())
            write_excel(fn, frames, info)

    # drawing helpers
    def new(self, nrows=1, ncols=1, **kw):
        import matplotlib as mpl
        mpl.rcParams.update(theme.mpl_rc(theme.current()))
        self.fig.clear()
        self.fig.set_facecolor(theme.current()["card"])
        self._hover = []
        self._annot = None
        if nrows == 0:
            return None
        return self.fig.subplots(nrows, ncols, **kw)

    def placeholder(self, text: str):
        self.new(0)
        t = theme.current()
        self.fig.text(0.5, 0.5, text, ha="center", va="center", color=t["text3"], fontsize=11, wrap=True)
        self.canvas.draw_idle()

    def _unit_area(self):
        from . import units
        return self.area_fn() if self.area_fn is not None else units.AREA

    def draw(self):
        from . import units
        units.relabel_figure(self.fig, self._unit_area())
        self.canvas.draw_idle()

    # hover read-out
    def add_hover(self, ax, x, y, labels):
        self._hover.append((ax, np.asarray(x, float), np.asarray(y, float), list(labels)))

    def _on_move(self, ev):
        if not self._hover or ev.inaxes is None or self._nav.mode:
            return
        best = None
        for ax, x, y, labs in self._hover:
            if ax is not ev.inaxes or len(x) == 0:
                continue
            pts = ax.transData.transform(np.c_[x, y])
            d = np.hypot(pts[:, 0] - ev.x, pts[:, 1] - ev.y)
            i = int(np.nanargmin(d))
            if d[i] < 12 and (best is None or d[i] < best[0]):
                best = (d[i], ax, x[i], y[i], labs[i])
        if self._annot is not None and (best is None or self._annot.axes is not best[1]):
            self._annot.remove()
            self._annot = None
            self.canvas.draw_idle()
        if best is None:
            return
        _, ax, xi, yi, lab = best
        t = theme.current()
        if self._annot is None:
            self._annot = ax.annotate("", xy=(0, 0), xytext=(12, 12), textcoords="offset points", fontsize=8.5,
                                      color=t["text"], zorder=100,
                                      bbox=dict(boxstyle="round,pad=0.45", fc=t["card"], ec=t["border"], lw=0.8))
        from . import units
        self._annot.xy = (xi, yi)
        self._annot.set_text(units.unitize(lab, self._unit_area()))
        self.canvas.draw_idle()


# ---------------------------------------------------------------------------
class PandasModel(QAbstractTableModel):
    def __init__(self, df: pd.DataFrame | None = None, parent=None):
        super().__init__(parent)
        self._df = df if df is not None else pd.DataFrame()

    row_warn = None   # optional callable(row Series) -> True to highlight that row in amber

    def set_df(self, df):
        self.beginResetModel()
        self._df = df.reset_index(drop=True)
        self.endResetModel()

    def df(self):
        return self._df

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self._df)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else self._df.shape[1]

    def data(self, idx, role=Qt.DisplayRole):
        if not idx.isValid():
            return None
        v = self._df.iat[idx.row(), idx.column()]
        if role == Qt.DisplayRole:
            if isinstance(v, (float, np.floating)):
                return "—" if not np.isfinite(v) else f"{v:.5g}"
            if isinstance(v, (bool, np.bool_)):
                return "yes" if v else "no"       # unambiguous (✓ / ✗ marks were easy to misread)
            return str(v)
        if role == Qt.BackgroundRole and self.row_warn is not None:
            try:
                if self.row_warn(self._df.iloc[idx.row()]):
                    from PySide6.QtGui import QColor
                    return QColor(255, 149, 0, 48)          # amber: needs attention
            except Exception:  # noqa: BLE001
                return None
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignRight | Qt.AlignVCenter) if isinstance(v, (int, float, np.number)) else int(Qt.AlignLeft | Qt.AlignVCenter)
        return None

    def headerData(self, s, o, role=Qt.DisplayRole):  # noqa: N802
        if role == Qt.DisplayRole:
            from . import units
            return units.unitize(str(self._df.columns[s])) if o == Qt.Horizontal else str(s + 1)
        return None


def small_font(widget, factor=0.9):
    f: QFont = widget.font()
    f.setPointSizeF(f.pointSizeF() * factor)
    widget.setFont(f)
    return widget
