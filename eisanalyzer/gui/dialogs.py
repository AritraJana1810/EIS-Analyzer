"""Batch-processing dialog."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QMessageBox,
                               QProgressBar, QVBoxLayout)

from ..batch import run_batch
from .state import Task, run_task
from .widgets import Switch, button, label, primary_button, section_header

EXTS = (".mpr", ".mpt", ".csv", ".txt")


class BatchDialog(QDialog):
    """Runs KK / circuit fit / DRT / cycle summary on many files with the
    settings currently chosen in the corresponding tabs."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Batch processing")
        self.resize(760, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(8)
        lay.addWidget(section_header("Files"))
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        b1 = button("Add Files…", "ph.plus")
        b1.clicked.connect(self.add_files)
        b2 = button("Add Folder…", "ph.folder-open")
        b2.clicked.connect(self.add_folder)
        b3 = button("Clear")
        b3.clicked.connect(self.list.clear)
        self.sw_sub = Switch("Include sub-folders", True)
        for w in (b1, b2, b3):
            row.addWidget(w)
        row.addWidget(self.sw_sub)
        row.addStretch(1)
        lay.addLayout(row)

        lay.addWidget(section_header("Spectra"))
        row = QHBoxLayout()
        row.addWidget(label("Channel", "secondary"))
        self.channel = QComboBox()
        for ch in ("WE (Ewe/I)", "CE (Ece/I)", "Cell (WE-CE)"):
            self.channel.addItem(ch, ch)
        self.channel.setCurrentIndex(max(self.channel.findData(win.state.channel), 0))
        row.addWidget(self.channel)
        row.addWidget(label("Spectra", "secondary"))
        self.sel = QLineEdit("all")
        self.sel.setPlaceholderText("all · 1 · last · 1-100:10")
        row.addWidget(self.sel, 1)
        row.addWidget(label("Area (cm²)", "secondary"))
        self.area = QLineEdit()
        self.area.setPlaceholderText("none")
        self.area.setFixedWidth(80)
        row.addWidget(self.area)
        lay.addLayout(row)
        st = win.state
        flt = []
        if st.fmin or st.fmax:
            flt.append(f"{st.fmin or '—'} – {st.fmax or '—'} Hz")
        if st.drop_inductive:
            flt.append("inductive points dropped")
        lay.addWidget(label("Frequency filter from the sidebar: " + (", ".join(flt) if flt else "none"), "tertiary"))

        lay.addWidget(section_header("Analyses (each uses the settings of its tab)"))
        self.sw_kk = Switch("Kramers–Kronig test", True)
        fp = win.fit_page
        self.sw_fit = Switch(f"Circuit fit:  {fp.circ.text if fp.circ else '(no valid circuit)'}", fp.circ is not None)
        self.sw_fit.setEnabled(fp.circ is not None)
        self.sw_drt = Switch("DRT", True)
        self.sw_cyc = Switch("Cycle summary (files with current data)", True)
        for w in (self.sw_kk, self.sw_fit, self.sw_drt, self.sw_cyc):
            lay.addWidget(w)

        self.prog = QProgressBar()
        self.prog.setTextVisible(False)
        self.prog.hide()
        lay.addWidget(self.prog)
        self.msg = label("", "secondary", wrap=True)
        lay.addWidget(self.msg)
        row = QHBoxLayout()
        row.addStretch(1)
        close = button("Close")
        close.clicked.connect(self.reject)
        self.run_btn = primary_button("Run and Save to Excel…", "ph.play")
        self.run_btn.clicked.connect(self.run)
        row.addWidget(close)
        row.addWidget(self.run_btn)
        lay.addLayout(row)
        for n, p in st.paths.items():
            if p and os.path.isfile(p):
                self.list.addItem(p)

    def _add(self, paths):
        have = {self.list.item(i).text() for i in range(self.list.count())}
        for p in paths:
            if p not in have and p.lower().endswith(EXTS):
                self.list.addItem(p)
                have.add(p)

    def add_files(self):
        fns, _ = QFileDialog.getOpenFileNames(self, "Add files", "", "EIS data (*.mpr *.mpt *.csv *.txt)")
        self._add(fns)

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Add folder")
        if not d:
            return
        found = []
        if self.sw_sub.isChecked():
            for root, _, files in os.walk(d):
                found += [os.path.join(root, f) for f in files]
        else:
            found = [os.path.join(d, f) for f in os.listdir(d)]
        self._add(sorted(f for f in found if "_zfit" not in os.path.basename(f).lower()))

    def run(self):
        paths = [self.list.item(i).text() for i in range(self.list.count())]
        if not paths:
            return
        win = self.win
        kw = {"channel": self.channel.currentData(), "selection": self.sel.text() or "all",
              "fmin": win.state.fmin, "fmax": win.state.fmax, "drop_inductive": win.state.drop_inductive}
        try:
            a = float(self.area.text().replace(",", "."))
            kw["area_cm2"] = a if a > 0 else None
        except ValueError:
            kw["area_cm2"] = None
        info = {"batch files": len(paths), **{k: str(v) for k, v in kw.items()}}
        if self.sw_kk.isChecked():
            kw["kk"] = dict(win.kk_page._kw(), threshold_pct=win.kk_page.thr.value())
            info["KK settings"] = str(kw["kk"])
        if self.sw_fit.isChecked() and win.fit_page.circ is not None:
            try:
                p0, lo, hi, fx = win.fit_page.read_params()
            except ValueError as e:
                QMessageBox.warning(self, "Parameters", str(e))
                return
            kw["fit"] = dict(circuit=win.fit_page.circ.text, p0=list(p0), lower=list(lo), upper=list(hi),
                             fixed=list(fx), weighting=win.fit_page.weighting.currentData(),
                             nrmse_norm=win.fit_page.nnorm.currentData(), propagate=win.fit_page.sw_seed.isChecked())
            info["fit"] = f"{kw['fit']['circuit']}, weighting {kw['fit']['weighting']}, NRMSE norm {kw['fit']['nrmse_norm']}"
        if self.sw_drt.isChecked():
            try:
                d = win.drt_page._kw()
            except ValueError as e:
                QMessageBox.warning(self, "λ", str(e))
                return
            d["common_lambda"] = win.drt_page.sw_common.isChecked()
            kw["drt"] = d
            info["DRT settings"] = str(d)
        if self.sw_cyc.isChecked():
            cp = win.cycling_page
            kw["cycles"] = {"first_sign": cp.first.currentData() or 1, "voltage": "E_WE_V"}
            info["cycle definition"] = cp.first.currentText()
        fn, _ = QFileDialog.getSaveFileName(self, "Save batch results", "batch_results.xlsx", "Excel workbook (*.xlsx)")
        if not fn:
            return
        fn = fn if fn.endswith(".xlsx") else fn + ".xlsx"
        self.run_btn.setEnabled(False)
        self.prog.setRange(0, len(paths))
        self.prog.setValue(0)
        self.prog.show()
        self.msg.setText("Running…")

        def done(tables):
            self.prog.hide()
            self.run_btn.setEnabled(True)
            if kw.get("area_cm2"):
                info["impedance normalisation"] = f"Z x {kw['area_cm2']} cm2 (Ohm cm2)"
            from ..export import write_excel as _w
            _w(fn, tables, info)
            n_err = len(tables.get("Errors", []))
            self.msg.setText(f"Done: {len(paths)} file(s) → {os.path.basename(fn)}"
                             + "".join(f" · {k}: {len(v)} rows" for k, v in tables.items() if k not in ("Errors", "Files"))
                             + (f" · ⚠ {n_err} problem(s), see the 'Errors' sheet" if n_err else ""))

        def fail(m):
            self.prog.hide()
            self.run_btn.setEnabled(True)
            self.msg.setText("Failed: " + m.split("\n\n")[0])
        run_task(Task(run_batch, paths, with_progress=True, **kw), done, fail,
                 lambda i, n: (self.prog.setValue(i), self.msg.setText(f"File {i} / {n}…")))
