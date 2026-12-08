"""Main window: toolbar, sidebar (files, channel, spectra), pages."""
from __future__ import annotations

import os

import numpy as np
from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QColor, QGuiApplication, QKeySequence, QPalette
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressBar,
                               QSizePolicy, QStackedWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from .. import __version__
from .. import io as eio
from .units import write_excel
from . import theme
from .common import dot_icon, spectrum_colors
from .page_data import DataPage, spectra_long
from .page_drt import DRTPage
from .page_fit import FitPage
from .page_kk import KKPage
from .page_cycling import CyclingPage
from .page_compare import ComparePage
from .state import CHANNEL_SHORT, AppState, Task, direction_options, run_task
from .widgets import SegmentedControl, Switch, button, icon, label, primary_button, section_header

FILE_FILTER = "EIS data or project (*.mpr *.mpt *.csv *.txt *.eisproj);;BioLogic binary (*.mpr);;EC-Lab text (*.mpt);;All files (*)"


def resource_path(*parts):
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, *parts)


class Sidebar(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        st = win.state
        self.setObjectName("sidebar")
        self.setFixedWidth(272)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 10)
        lay.setSpacing(7)

        # files
        row = QHBoxLayout()
        row.addWidget(section_header("Files"))
        row.addStretch(1)
        add = QToolButton()
        add.setIcon(icon("ph.plus"))
        add.setToolTip("Open files…")
        add.clicked.connect(win.open_files)
        self.add_btn = add
        row.addWidget(add)
        lay.addLayout(row)
        self.files = QListWidget()
        self.files.setMaximumHeight(96)
        self.files.setTextElideMode(Qt.ElideMiddle)
        self.files.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.files.setContextMenuPolicy(Qt.CustomContextMenu)
        self.files.customContextMenuRequested.connect(self._file_menu)
        self.files.currentTextChanged.connect(lambda t: t and t != st.active and st.set_active(t))
        lay.addWidget(self.files)
        self.hint = label("Open a BioLogic file to begin: File ▸ Open, the + button, or drag files onto the window.",
                          "tertiary", wrap=True)
        lay.addWidget(self.hint)
        outer = lay
        self.body = QWidget()             # everything below appears once a file is open
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)
        outer.addWidget(self.body, 1)
        outer.addStretch(0)

        # channel
        lay.addWidget(section_header("Impedance channel"))
        self.channel = SegmentedControl(["WE", "CE", "Cell"])
        self.channel.setToolTip("WE: Ewe/I (working vs reference)\nCE: Ece/I (counter vs reference)\n"
                                "Cell: (Ewe − Ece)/I = Z_WE + Z_CE")
        self.channel.currentChanged.connect(self._channel)
        lay.addWidget(self.channel)
        self.chan_note = label("", "warning", wrap=True)
        self.chan_note.hide()
        lay.addWidget(self.chan_note)

        # spectra
        lay.addWidget(section_header("Spectra"))
        g = QHBoxLayout()
        g.addWidget(label("Split by", "secondary"))
        self.split = QComboBox()
        self.split.currentIndexChanged.connect(self._split)
        g.addWidget(self.split, 1)
        lay.addLayout(g)
        g = QHBoxLayout()
        g.addWidget(label("Select by", "secondary"))
        self.select_by = QComboBox()
        self.select_by.currentIndexChanged.connect(self._sel_by)
        g.addWidget(self.select_by, 1)
        lay.addLayout(g)
        self.sw_all = Switch("All cycles", True)
        self.sw_all.toggled.connect(self._apply_sel)
        lay.addWidget(self.sw_all)
        self.sel_edit = QLineEdit("")
        self._typed_sel = "1"
        self.sel_edit.setPlaceholderText("all spectra")
        self.sel_edit.setToolTip("Cycles to show:\n  5\n  1,3,7\n  10-20\n  1-179:10  (every 10th)\n  last")
        self.sel_edit.setEnabled(False)
        self.sel_edit.returnPressed.connect(self._apply_sel)
        self.sel_edit.editingFinished.connect(self._apply_sel)
        lay.addWidget(self.sel_edit)
        # filter
        lay.addWidget(section_header("Frequency filter and area"))
        g = QHBoxLayout()
        self.fmin = QLineEdit()
        self.fmin.setPlaceholderText("f min (Hz)")
        self.fmax = QLineEdit()
        self.fmax.setPlaceholderText("f max (Hz)")
        for w in (self.fmin, self.fmax):
            w.editingFinished.connect(self._filter)
            g.addWidget(w)
        lay.addLayout(g)
        self.sw_ind = Switch("Drop inductive points (−Z″ < 0)")
        self.sw_ind.toggled.connect(self._filter)
        lay.addWidget(self.sw_ind)
        g = QHBoxLayout()
        g.addWidget(label("Electrode area", "secondary"))
        self.area = QLineEdit()
        self.area.setPlaceholderText("cm² · empty = Ω")
        self.area.setToolTip("Electrode area of this file's cell. When set, all impedances, fits and DRTs are "
                             "shown area-normalised (Ω·cm²; capacitances per cm²).")
        self.area.editingFinished.connect(self._area)
        g.addWidget(self.area, 1)
        lay.addLayout(g)
        lay.addWidget(section_header("Selected spectra"))
        self.sel_msg = label("", "secondary", wrap=True)
        lay.addWidget(self.sel_msg)
        self.list = QListWidget()
        self.list.setUniformItemSizes(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(self._current)
        lay.addWidget(self.list, 1)

        st.filesChanged.connect(self.on_files)
        st.spectraChanged.connect(self.on_spectra)
        st.currentChanged.connect(self.on_current)
        self._busy = False
        self._controls = [self.channel, self.split, self.select_by, self.sw_all, self.sel_edit, self.fmin, self.fmax,
                          self.sw_ind, self.area]
        self._enable(False)

    def _enable(self, on):
        for w in self._controls:
            w.setEnabled(on)
        if on:
            self.sel_edit.setEnabled(not self.sw_all.isChecked())

    # ---------------- state -> widgets
    def on_files(self):
        st = self.win.state
        self.files.blockSignals(True)
        self.files.clear()
        for n in st.files:
            it = QListWidgetItem(icon("ph.file-text", theme.current()["text2"]), n)
            it.setToolTip(st.paths.get(n, n))
            self.files.addItem(it)
            if n == st.active:
                self.files.setCurrentItem(it)
        self.files.blockSignals(False)
        # the list is only as tall as its files (up to 5 rows, then it scrolls)
        rows = max(1, min(self.files.count(), 5))
        rh = self.files.sizeHintForRow(0) if self.files.count() else 24
        self.files.setFixedHeight(rows * (rh + 2) + 6)
        self.files.setVisible(bool(st.files))
        self.hint.setVisible(not st.files)
        self.body.setVisible(bool(st.files))

    def on_spectra(self):
        st = self.win.state
        self._busy = True
        ef = st.ef
        self._enable(ef is not None)
        a = st.areas.get(st.active)
        if self.area.text() != (f"{a:g}" if a else ""):
            self.area.setText(f"{a:g}" if a else "")
        note = ef.channel_notes().get(st.channel, "") if ef is not None else ""
        self.chan_note.setText("⚠ " + note if note else "")
        self.chan_note.setVisible(bool(note))
        chans = ef.available_channels() if ef is not None else []
        for b, full in zip(self.channel.buttons, ["WE (Ewe/I)", "CE (Ece/I)", "Cell (WE-CE)"]):
            b.setEnabled(full in chans)
            if full == st.channel:
                b.setChecked(True)
        self.split.blockSignals(True)
        self.split.clear()
        opts = ["auto", "sweep"] + (ef.counters() if ef is not None else [])
        for o in opts:
            self.split.addItem({"auto": "Auto", "sweep": "Frequency sweep"}.get(o, f"“{o}” changes"), o)
        self.split.setCurrentIndex(max(self.split.findData(st.split_method), 0))
        self.split.blockSignals(False)
        self.select_by.blockSignals(True)
        self.select_by.clear()
        self.select_by.addItem("Spectrum # (1…N)", "index")
        if st.spectra_all:
            for k, t in direction_options(st.spectra_all):
                self.select_by.addItem(t, k)
            for c in ("cycle number", "half cycle", "z cycle"):
                if c in st.spectra_all[0].meta:
                    self.select_by.addItem(f"EC-Lab {c}", c)
        self.select_by.setCurrentIndex(max(self.select_by.findData(st.select_by), 0))
        self.select_by.blockSignals(False)

        self.list.blockSignals(True)
        self.list.clear()
        cols, _, _ = spectrum_colors(st.selected, "spectrum #")
        for s, c in zip(st.selected, cols):
            extra = []
            if "Ewe_V" in s.meta:
                extra.append(f"{s.meta['Ewe_V']:.3f} V")
            if "Ece_V" in s.meta:
                extra.append(f"{s.meta['Ece_V']:.3f} V")
            tag = {1: "  chg", -1: "  dis", 0: "  rest"}.get(s.meta.get("direction"), "") \
                if len({x.meta.get("direction") for x in st.spectra_all}) > 1 else ""
            it = QListWidgetItem(dot_icon(c), f"#{s.index}{tag}" + ("     " + " · ".join(extra) if extra else ""))
            it.setData(Qt.UserRole, s.index)
            it.setToolTip("\n".join(f"{k}: {v:.5g}" if isinstance(v, float) else f"{k}: {v}" for k, v in s.meta.items()))
            self.list.addItem(it)
            if st.current is not None and s.index == st.current.index:
                self.list.setCurrentItem(it)
        self.list.blockSignals(False)
        if st.selection_error:
            self.sel_msg.setObjectName("error")
            self.sel_msg.setText(st.selection_error)
        else:
            self.sel_msg.setObjectName("secondary")
            self.sel_msg.setText(f"{len(st.selected)} of {len(st.spectra_all)} spectra selected" if st.spectra_all else "")
        self.sel_msg.style().unpolish(self.sel_msg)
        self.sel_msg.style().polish(self.sel_msg)
        self._busy = False

    def on_current(self):
        st = self.win.state
        if st.current is None:
            return
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) == st.current.index:
                self.list.blockSignals(True)
                self.list.setCurrentItem(it)
                self.list.scrollToItem(it)
                self.list.blockSignals(False)
                break

    def sync_from_state(self):
        st = self.win.state
        self._busy = True
        if st.selection_text != "all":
            self.sel_edit.setText(st.selection_text)
        self.sw_all.blockSignals(True)
        self.sw_all.setChecked(st.selection_text == "all")
        self.sw_all.blockSignals(False)
        self.sel_edit.setEnabled(st.selection_text != "all")
        if st.selection_text == "all":
            self.sel_edit.setText("")
            self.sel_edit.setPlaceholderText("all spectra")
        self.fmin.setText(f"{st.fmin:g}" if st.fmin else "")
        self.fmax.setText(f"{st.fmax:g}" if st.fmax else "")
        self.sw_ind.blockSignals(True)
        self.sw_ind.setChecked(bool(st.drop_inductive))
        self.sw_ind.blockSignals(False)
        self._busy = False
        st.apply_selection()

    # ---------------- widgets -> state
    def _channel(self, i):
        if self._busy:
            return
        st = self.win.state
        st.channel = ["WE (Ewe/I)", "CE (Ece/I)", "Cell (WE-CE)"][i]
        st.recompute()

    def _split(self, i):
        if self._busy:
            return
        st = self.win.state
        st.split_method = self.split.itemData(i)
        st.recompute()

    def _sel_by(self, i):
        if self._busy:
            return
        self.win.state.select_by = self.select_by.itemData(i)
        self._apply_sel(True)          # re-select even if the text ("all") is unchanged

    def _apply_sel(self, *_):
        st = self.win.state
        on_all = self.sw_all.isChecked()
        if on_all and self.sel_edit.text():
            self._typed_sel = self.sel_edit.text()       # remembered for when "All cycles" is switched off
            self.sel_edit.setText("")
        elif not on_all and not self.sel_edit.text():
            self.sel_edit.setText(getattr(self, "_typed_sel", "1"))
        self.sel_edit.setPlaceholderText("all spectra" if on_all else "e.g. 5 · 1,3,7 · 10-20 · 1-179:10 · last")
        self.sel_edit.setEnabled(not on_all)
        txt = "all" if self.sw_all.isChecked() else self.sel_edit.text()
        if txt == st.selection_text and not _:
            return
        st.selection_text = txt
        st.apply_selection()

    def _filter(self, *_):
        st = self.win.state

        def num(w):
            try:
                v = float(w.text().replace(",", "."))
                return v if v > 0 else None
            except ValueError:
                return None
        st.fmin, st.fmax, st.drop_inductive = num(self.fmin), num(self.fmax), self.sw_ind.isChecked()
        st.apply_selection()

    def _area(self):
        st = self.win.state
        if st.active is None:
            return
        try:
            v = float(self.area.text().replace(",", "."))
        except ValueError:
            v = None
        if v is not None and v <= 0:
            v = None
        if v == st.areas.get(st.active):
            return
        if v:
            st.areas[st.active] = v
        else:
            st.areas.pop(st.active, None)
            self.area.clear()
        st.apply_selection()
        self.win.show_status(f"Impedance normalised to A = {v:g} cm² (Ω·cm²)" if v else "Impedance in Ω (no area)")

    def _current(self, it, _prev=None):
        if it is not None:
            self.win.state.set_current(it.data(Qt.UserRole))

    def _file_menu(self, pos):
        it = self.files.itemAt(pos)
        if it is None:
            return
        m = QMenu(self)
        a = m.addAction("Close File")
        if m.exec(self.files.mapToGlobal(pos)) is a:
            self.win.state.remove_file(it.text())


class EmptyState(QWidget):
    def __init__(self, win):
        super().__init__()
        self.setObjectName("content")
        lay = QVBoxLayout(self)
        lay.addStretch(1)
        box = QFrame()
        box.setObjectName("emptyState")
        box.setFixedSize(520, 300)
        b = QVBoxLayout(box)
        b.setSpacing(10)
        b.addStretch(1)
        self.ic = QLabel()
        self.ic.setAlignment(Qt.AlignCenter)
        b.addWidget(self.ic)
        t = QLabel("Drop BioLogic files here")
        f = t.font()
        f.setPointSizeF(f.pointSizeF() * 1.6)
        f.setWeight(f.Weight.DemiBold)
        t.setFont(f)
        t.setAlignment(Qt.AlignCenter)
        b.addWidget(t)
        s = label(".mpr files can be opened directly — no text export needed.\nAlso reads .mpt and 3-column .csv/.txt.",
                  "secondary")
        s.setAlignment(Qt.AlignCenter)
        b.addWidget(s)
        row = QHBoxLayout()
        row.addStretch(1)
        ob = primary_button("Open Files…", "ph.folder-open")
        ob.clicked.connect(win.open_files)
        row.addWidget(ob)
        row.addStretch(1)
        b.addSpacing(6)
        b.addLayout(row)
        b.addStretch(1)
        h = QHBoxLayout()
        h.addStretch(1)
        h.addWidget(box)
        h.addStretch(1)
        lay.addLayout(h)
        lay.addStretch(1)
        self.refresh()

    def refresh(self):
        self.ic.setPixmap(icon("ph.folder-open", theme.current()["accent"]).pixmap(56, 56))


class MethodsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Methods & References")
        self.resize(820, 760)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        tb = QTextBrowser()
        tb.setOpenExternalLinks(True)
        for p in (resource_path("METHODS.md"), resource_path("..", "..", "METHODS.md")):
            if os.path.exists(p):
                with open(p, encoding="utf-8") as fh:
                    tb.setMarkdown(fh.read())
                break
        lay.addWidget(tb)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("EISAnalyzer", "EISAnalyzer")
        self.state = AppState()
        self.setWindowTitle("EIS Analyzer")
        self.setAcceptDrops(True)
        self.setUnifiedTitleAndToolBarOnMac(True)
        self.resize(1500, 940)
        self.setMinimumSize(1100, 700)

        # ---------- toolbar
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.setIconSize(QSize(18, 18))
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.act_open = QAction("Open", self)
        self.act_open.setShortcut(QKeySequence.Open)
        self.act_open.triggered.connect(self.open_files)
        tb.addAction(self.act_open)
        self.act_export = QAction("Export", self)
        self.act_export.setShortcut(QKeySequence("Ctrl+E"))
        self.act_export.setToolTip("Export all results of the active file to one Excel workbook")
        self.act_export.triggered.connect(self.export_session)
        tb.addAction(self.act_export)
        self.act_report = QAction("Report", self)
        self.act_report.setToolTip("Create a PDF or Word report of the current analysis")
        self.act_report.triggered.connect(self.create_report)
        tb.addAction(self.act_report)
        sp = QWidget()
        sp.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(sp)
        self.nav = SegmentedControl(["Data", "Cycling", "KK Test", "Circuit Fit", "DRT", "Compare"])
        self.nav.setMinimumWidth(580)
        tb.addWidget(self.nav)
        sp2 = QWidget()
        sp2.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(sp2)
        self.appearance_btn = QToolButton()
        self.appearance_btn.setPopupMode(QToolButton.InstantPopup)
        self.appearance_btn.setToolTip("Appearance")
        tb.addWidget(self.appearance_btn)
        self.act_help = QAction("Methods", self)
        self.act_help.triggered.connect(lambda: MethodsDialog(self).exec())
        tb.addAction(self.act_help)
        tb.addSeparator()
        # show / hide the side panels to give the plots more room (small screens)
        self.act_sidebar = QAction("Sidebar", self, checkable=True, checked=True)
        self.act_sidebar.setToolTip("Show or hide the files and spectra sidebar (Ctrl+[)")
        self.act_sidebar.setShortcut(QKeySequence("Ctrl+["))
        self.act_sidebar.toggled.connect(self._show_sidebar)
        self.act_inspector = QAction("Settings", self, checkable=True, checked=True)
        self.act_inspector.setToolTip("Show or hide the settings panel on the right (Ctrl+])")
        self.act_inspector.setShortcut(QKeySequence("Ctrl+]"))
        self.act_inspector.toggled.connect(self._show_inspector)
        for a in (self.act_sidebar, self.act_inspector):
            tb.addAction(a)
            tb.widgetForAction(a).setToolButtonStyle(Qt.ToolButtonIconOnly)

        # ---------- central
        central = QWidget()
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.sidebar = Sidebar(self)
        h.addWidget(self.sidebar)
        self.stack = QStackedWidget()
        self.empty = EmptyState(self)
        self.data_page = DataPage(self.state)
        self.cycling_page = CyclingPage(self.state, self.show_status)
        self.kk_page = KKPage(self.state, self.show_status)
        self.fit_page = FitPage(self.state, self.show_status)
        self.drt_page = DRTPage(self.state, self.show_status)
        self.compare_page = ComparePage(self.state, self.show_status, self)
        self.pages = [self.data_page, self.cycling_page, self.kk_page, self.fit_page, self.drt_page,
                      self.compare_page]
        self.stack.addWidget(self.empty)
        for p in self.pages:
            self.stack.addWidget(p)
        h.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.nav.currentChanged.connect(self._nav)

        # ---------- status bar
        self.status_label = QLabel("Ready")
        self.statusBar().addWidget(self.status_label, 1)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setFixedWidth(120)
        self.busy.hide()
        self.statusBar().addPermanentWidget(self.busy)
        self.statusBar().addPermanentWidget(QLabel(f"EIS Analyzer {__version__}  "))

        # ---------- menus & appearance
        self._build_menus()
        self.appearance = self.settings.value("appearance", "system")
        self._apply_appearance(self.appearance, save=False)
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda *_: self.appearance == "system"
                                                                and self._apply_appearance("system", save=False))

        self.state.filesChanged.connect(self._files_changed)
        self.state.spectraChanged.connect(self.update_badges)
        self.compare_page.files.itemChanged.connect(lambda *_: self.update_badges())
        for act, key in ((self.act_sidebar, "show_sidebar"), (self.act_inspector, "show_inspector")):
            act.setChecked(str(self.settings.value(key, "true")).lower() != "false")
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        self._files_changed()

    # ------------------------------------------------------------------ menus
    def _build_menus(self):
        mb = self.menuBar()
        fm = mb.addMenu("&File")
        fm.addAction(self.act_open)
        fm.addSeparator()
        for text, fn, key in (("Open Project…", self.open_project, "Ctrl+Shift+O"),
                              ("Save Project", self.save_project, "Ctrl+S"),
                              ("Save Project As…", lambda: self.save_project(as_new=True), "Ctrl+Shift+S")):
            a = QAction(text, self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(fn)
            fm.addAction(a)
        fm.addSeparator()
        fm.addAction(self.act_export)
        fm.addAction(self.act_report)
        ab = QAction("Batch Processing…", self)
        ab.setShortcut(QKeySequence("Ctrl+B"))
        ab.triggered.connect(self.batch_dialog)
        fm.addAction(ab)
        fm.addSeparator()
        q = QAction("Quit", self)
        q.setShortcut(QKeySequence.Quit)
        q.triggered.connect(self.close)
        fm.addAction(q)
        vm = mb.addMenu("&View")
        for i, n in enumerate(["Data", "Cycling", "KK Test", "Circuit Fit", "DRT", "Compare"]):
            a = QAction(n, self)
            a.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))
            a.triggered.connect(lambda _=False, i=i: self.nav.setCurrentIndex(i))
            vm.addAction(a)
        vm.addSeparator()
        vm.addAction(self.act_sidebar)
        vm.addAction(self.act_inspector)
        vm.addSeparator()
        am = vm.addMenu("Appearance")
        self.appearance_group = QActionGroup(self)
        self.appearance_actions = {}
        for key, text in (("light", "Light"), ("dark", "Dark"), ("system", "Use System Setting")):
            a = QAction(text, self, checkable=True)
            a.triggered.connect(lambda _=False, k=key: self._apply_appearance(k))
            self.appearance_group.addAction(a)
            am.addAction(a)
            self.appearance_actions[key] = a
        self.appearance_btn.setMenu(am)
        hm = mb.addMenu("&Help")
        hm.addAction(self.act_help)
        ab = QAction("About EIS Analyzer", self)
        ab.triggered.connect(self._about)
        hm.addAction(ab)

    def _show_sidebar(self, on):
        self.sidebar.setVisible(on)
        self.settings.setValue("show_sidebar", bool(on))

    def _show_inspector(self, on):
        for p in self.pages:
            p.side.setVisible(on)
        self.settings.setValue("show_inspector", bool(on))

    def _about(self):
        QMessageBox.about(self, "EIS Analyzer",
                          f"<b>EIS Analyzer {__version__}</b><br>BioLogic (D)EIS import, equivalent-circuit fitting "
                          "and Tikhonov DRT.<br><br>"
                          "Created by <b>Aritra Jana</b>, Purdue University<br>"
                          '<a href="https://www.linkedin.com/in/aritra-jana-4505301b6/">LinkedIn</a> · '
                          '<a href="https://github.com/AritraJana1810/EIS-Analyzer">GitHub</a><br><br>'
                          "Free software under the GNU GPL v3.0 or later.<br>"
                          "See Help ▸ Methods for equations, validation and references.")

    # ------------------------------------------------------------------ appearance
    def effective_scheme(self, mode):
        if mode in ("light", "dark"):
            return mode
        cs = QGuiApplication.styleHints().colorScheme()
        return "dark" if cs == Qt.ColorScheme.Dark else "light"

    def _apply_appearance(self, mode, save=True):
        self.appearance = mode
        if save:
            self.settings.setValue("appearance", mode)
        self.appearance_actions[mode].setChecked(True)
        t = theme.set_theme(self.effective_scheme(mode))
        app = QApplication.instance()
        pal = QPalette()
        for role, key in ((QPalette.Window, "bg"), (QPalette.Base, "card"), (QPalette.AlternateBase, "header_bg"),
                          (QPalette.Text, "text"), (QPalette.WindowText, "text"), (QPalette.Button, "control"),
                          (QPalette.ButtonText, "text"), (QPalette.Highlight, "accent"), (QPalette.ToolTipBase, "card"),
                          (QPalette.ToolTipText, "text"), (QPalette.PlaceholderText, "text3")):
            pal.setColor(role, QColor(t[key]))
        pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
        app.setPalette(pal)
        app.setStyleSheet(theme.stylesheet(t))
        self.appearance_btn.setIcon(icon({"light": "ph.sun", "dark": "ph.moon", "system": "ph.circle-half"}[mode], t["text"]))
        self.appearance_btn.setText({"light": "Light", "dark": "Dark", "system": "System"}[mode])
        self.appearance_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.act_open.setIcon(icon("ph.folder-open", t["text"]))
        self.act_export.setIcon(icon("ph.export", t["text"]))
        self.act_help.setIcon(icon("ph.question", t["text"]))
        self.act_report.setIcon(icon("ph.file-text", t["text"]))
        self.act_sidebar.setIcon(icon("ph.list", t["text"]))
        self.act_inspector.setIcon(icon("ph.sliders-horizontal", t["text"]))
        self.sidebar.add_btn.setIcon(icon("ph.plus", t["text"]))
        from PySide6.QtWidgets import QPushButton
        for b in self.findChildren(QPushButton):
            n = b.property("icname")
            if n:
                b.setIcon(icon(n, "#FFFFFF" if b.property("icwhite") else t["text"]))
        self.empty.refresh()
        self.sidebar.on_files()
        for p in self.pages:
            for card in p.findChildren(type(self.data_page.nyq)):
                card.refresh_icons()
            p.refresh_theme()

    # ------------------------------------------------------------------ files
    def _files_changed(self):
        has = bool(self.state.files)
        self.stack.setCurrentIndex(1 + self.nav.currentIndex() if has else 0)
        self.act_export.setEnabled(has)

    def _nav(self, i):
        if self.state.files:
            self.stack.setCurrentIndex(1 + i)

    def open_files(self):
        start = self.settings.value("last_dir", os.path.expanduser("~"))
        fns, _ = QFileDialog.getOpenFileNames(self, "Open EIS files", start, FILE_FILTER)
        self.load_paths(fns)

    def load_paths(self, paths):
        paths = [p for p in paths if os.path.isfile(p)]
        projects = [p for p in paths if p.lower().endswith(".eisproj")]
        if projects:
            self.open_project(projects[0])
            paths = [p for p in paths if not p.lower().endswith(".eisproj")]
        if not paths:
            return
        self.settings.setValue("last_dir", os.path.dirname(paths[0]))
        self.busy.show()
        self.show_status(f"Reading {len(paths)} file(s)…")

        def load_all():
            out, errs = [], []
            for p in paths:
                try:
                    out.append((os.path.basename(p), eio.load_file(p), p))
                except Exception as e:  # noqa: BLE001
                    errs.append(f"{os.path.basename(p)}: {e}")
            return out, errs

        def done(res):
            out, errs = res
            self.busy.hide()
            for name, ef, p in out:
                self.state.add_file(name, ef, p)
            if out:
                self.show_status(f"Loaded {', '.join(n for n, _, _ in out)} · {len(self.state.spectra_all)} spectra")
                no_eis = [n for n, ef, _ in out if not ef.available_channels()]
                if no_eis:
                    self.nav.setCurrentIndex(1)
                    self.show_status("No impedance data in " + ", ".join(no_eis)
                                     + " — showing voltage / current / capacity (Cycling).")
            if errs:
                QMessageBox.warning(self, "Could not open", "\n\n".join(errs))

        run_task(Task(load_all), done, lambda m: (self.busy.hide(), QMessageBox.warning(self, "Error", m)))

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        self.load_paths([u.toLocalFile() for u in e.mimeData().urls()])

    # ------------------------------------------------------------------ export
    def export_session(self):
        """File ▸ Export: shows what will be written (per analysis, charge /
        discharge) and lets the user choose, then writes one workbook."""
        st = self.state
        if not st.files:
            return
        from .export_contents import ExportDialog, build_sections, contents_table
        sections, warnings = build_sections(self)
        if not sections:
            QMessageBox.information(self, "Nothing to export", "No spectra selected and no results yet.")
            return
        dlg = ExportDialog(self, sections, warnings)
        if dlg.exec() != QDialog.Accepted:
            return
        chosen = dlg.chosen()
        if not chosen:
            return
        base = (st.active or "results").rsplit(".", 1)[0]
        fn, _ = QFileDialog.getSaveFileName(self, "Export all results", f"{base}_{CHANNEL_SHORT.get(st.channel, '')}_results.xlsx",
                                            "Excel workbook (*.xlsx)")
        if not fn:
            return
        sheets = {"Export contents": contents_table(sections, chosen)}
        for s in sections:
            if s["title"] in chosen:
                sheets.update(s["sheets"])
        info = st.info()
        info.update({k: v for k, v in self.fit_page._info().items() if k not in info})
        info.update({k: v for k, v in self.drt_page._info().items() if k not in info})
        if warnings:
            info["warnings at export"] = " | ".join(warnings)
        fn = fn if fn.endswith(".xlsx") else fn + ".xlsx"
        write_excel(fn, sheets, info)
        self.show_status(f"Exported {os.path.basename(fn)}: {len(chosen)} section(s), {len(sheets)} sheet(s)")

    # ------------------------------------------------------------------ projects
    def _gather(self):
        st = self.state
        settings = {
            "state": {"active": st.active, "channel": st.channel, "split_method": st.split_method,
                      "select_by": st.select_by, "selection_text": st.selection_text, "fmin": st.fmin,
                      "fmax": st.fmax, "drop_inductive": st.drop_inductive, "areas": dict(st.areas),
                      "masses": dict(st.masses), "paths": dict(st.paths),
                      "current": st.current.index if st.current is not None else None},
            "fit": self.fit_page.settings(), "drt": self.drt_page.settings(), "kk": self.kk_page.settings(),
            "cycling": self.cycling_page.settings(), "compare": self.compare_page.settings(),
            "nav": self.nav.currentIndex()}
        results = {"fit_single": st.fit_single, "fit_batch": st.fit_batch, "drt_single": st.drt_single,
                   "drt_batch": st.drt_batch, "kk_single": self.kk_page.single, "kk_batch": self.kk_page.batch, "kk_batch_meta": self.kk_page.batch_meta,
                   "compare_drt": self.compare_page._drt, "compare_fits": self.compare_page._fits}
        return settings, results

    def save_project(self, as_new=False):
        st = self.state
        if not st.files:
            return
        missing = [n for n in st.files if n not in st.raw]
        if missing:
            QMessageBox.warning(self, "Cannot save project", "The original data of these files is not available:\n"
                                + "\n".join(missing))
            return
        path = getattr(self, "project_path", None)
        if as_new or not path:
            base = (st.active or "analysis").rsplit(".", 1)[0]
            path, _ = QFileDialog.getSaveFileName(self, "Save project", base + ".eisproj",
                                                  "EIS Analyzer project (*.eisproj)")
            if not path:
                return
            if not path.endswith(".eisproj"):
                path += ".eisproj"
        from ..project import save_project
        settings, results = self._gather()
        try:
            save_project(path, dict(st.raw), settings, results)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Saving failed", str(e))
            return
        self.project_path = path
        self.setWindowTitle(f"EIS Analyzer — {os.path.basename(path)}")
        self.show_status(f"Project saved: {os.path.basename(path)}")

    def open_project(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open project", self.settings.value("last_dir", ""),
                                                  "EIS Analyzer project (*.eisproj)")
            if not path:
                return
        from ..project import load_project
        try:
            files, settings, results = load_project(path)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Cannot open project", str(e))
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self._restore(files, settings, results)
        finally:
            QApplication.restoreOverrideCursor()
        self.project_path = path
        self.setWindowTitle(f"EIS Analyzer — {os.path.basename(path)}")
        self.show_status(f"Opened project {os.path.basename(path)} ({len(files)} file(s))")

    def _restore(self, files, settings, results):
        st = self.state
        for n in list(st.files):
            st.remove_file(n)
        s = settings.get("state", {})
        for name, raw in files.items():
            ef = eio.load_bytes(raw, name)
            st.files[name] = ef
            st.paths[name] = s.get("paths", {}).get(name, "")
            st.raw[name] = raw
        st.areas = {k: v for k, v in s.get("areas", {}).items() if k in files}
        st.masses = {k: v for k, v in s.get("masses", {}).items() if k in files}
        for k in ("channel", "split_method", "select_by", "selection_text", "fmin", "fmax", "drop_inductive"):
            if k in s:
                setattr(st, k, s[k])
        st.fit_single = results.get("fit_single")
        st.fit_batch = results.get("fit_batch") or {}
        st.drt_single = results.get("drt_single")
        st.drt_batch = results.get("drt_batch") or {}
        self.kk_page.single = results.get("kk_single")
        self.kk_page.batch = results.get("kk_batch") or {}
        self.kk_page.batch_meta = results.get("kk_batch_meta") or {}
        self.compare_page._drt = results.get("compare_drt") or {}
        self.compare_page._fits = results.get("compare_fits") or {}
        st.filesChanged.emit()
        st.active = None
        st.set_active(s.get("active") if s.get("active") in files else next(iter(files)))
        self.sidebar.sync_from_state()
        if s.get("current") is not None:
            st.set_current(s["current"])
        self.fit_page.apply_settings(settings.get("fit", {}))
        self.drt_page.apply_settings(settings.get("drt", {}))
        self.kk_page.apply_settings(settings.get("kk", {}))
        self.cycling_page.apply_settings(settings.get("cycling", {}))
        self.compare_page.apply_settings(settings.get("compare", {}))
        self.nav.setCurrentIndex(settings.get("nav", 0))
        for p in self.pages:
            p.redraw()

    # ------------------------------------------------------------------ report / batch
    def create_report(self):
        """Report: figures are captured on the GUI thread (fast), the file is
        written in the background with a progress window, so the app stays
        responsive."""
        if not self.state.files:
            return
        base = (self.state.active or "report").rsplit(".", 1)[0]
        fn, flt = QFileDialog.getSaveFileName(self, "Create report", base + "_report.pdf",
                                              "PDF document (*.pdf);;Word document (*.docx)")
        if not fn:
            return
        if not fn.lower().endswith((".pdf", ".docx")):
            fn += ".docx" if "docx" in flt else ".pdf"
        from PySide6.QtWidgets import QProgressDialog
        from ..report import write_report
        from .reporting import prepare_blocks
        prog = QProgressDialog("Collecting figures and tables…", None, 0, 0, self)
        prog.setWindowTitle("Creating report")
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        prog.show()
        QApplication.processEvents()
        try:
            blocks = prepare_blocks(self, {"data", "kk", "fit", "drt", "cycling", "compare"})
        except Exception as e:  # noqa: BLE001
            prog.close()
            QMessageBox.warning(self, "Report failed", str(e))
            return
        n_fig = sum(1 for b in blocks if b[0] == "figure")
        n_tab = sum(1 for b in blocks if b[0] == "table")
        prog.setLabelText(f"Writing {os.path.basename(fn)} ({n_fig} figures, {n_tab} tables)…")
        self._report_busy = True

        def done(path):
            self._report_busy = False
            prog.close()
            self.show_status(f"Report written: {os.path.basename(path)} ({n_fig} figures, {n_tab} tables)")

        def fail(m):
            self._report_busy = False
            prog.close()
            QMessageBox.warning(self, "Report failed", m.split("\n\n")[0])
        run_task(Task(write_report, fn, blocks), done, fail)

    def batch_dialog(self):
        from .dialogs import BatchDialog
        BatchDialog(self).exec()

    # ------------------------------------------------------------------
    def show_status(self, msg):
        self.status_label.setText(msg)
        self.update_badges()          # every analysis reports through here when it finishes

    TAB_NAMES = ["Data", "Cycling", "KK Test", "Circuit Fit", "DRT", "Compare"]

    def update_badges(self):
        """Show on each tab what has been computed for the active file and
        channel: '✓ n' (n spectra, nothing flagged) or '⚠ k' (k flagged, same
        rules as the report)."""
        from ..results import drt_quality, fit_quality
        st = self.state
        key = st.key()
        badge, tips = {}, {}
        try:
            kb = self.kk_page.batch.get(key)
            if kb:
                thr = self.kk_page.thr.value()
                bad = sum(1 for r in kb[1] if r.max_pct > thr)
                badge[2] = f"⚠ {bad}" if bad else f"✓ {len(kb[1])}"
                tips[2] = f"KK batch: {len(kb[1])} spectra, {bad} with a residual above {thr:g} %"
            fb = st.fit_batch.get(key)
            if fb:
                k = fit_quality(fb["table"])[1].attrs["n_flagged"]
                badge[3] = f"⚠ {k}" if k else f"✓ {len(fb['results'])}"
                tips[3] = f"Batch fit ({fb['circuit']}): {len(fb['results'])} spectra, {k} flagged " \
                          "(not converged, parameter at a bound, or NRMSE > 2 × median)"
            db = st.drt_batch.get(key)
            if db:
                k = drt_quality(self.drt_page._summary(), [r.lam_at_bound for r in db["results"]])[1].attrs["n_flagged"]
                badge[4] = f"⚠ {k}" if k else f"✓ {len(db['results'])}"
                tips[4] = f"DRT batch: {len(db['results'])} spectra, {k} flagged"
            nc = len(self.compare_page.chosen())
            if nc >= 2:
                badge[5] = f"· {nc}"
                tips[5] = f"{nc} files ticked for comparison"
        except Exception:  # noqa: BLE001 - a badge must never break the app
            pass
        for i, (b, name) in enumerate(zip(self.nav.buttons, self.TAB_NAMES)):
            b.setText(f"{name}  {badge[i]}" if i in badge else name)
            b.setToolTip(tips.get(i, ""))

    def closeEvent(self, e):  # noqa: N802
        self.settings.setValue("geometry", self.saveGeometry())
        super().closeEvent(e)
