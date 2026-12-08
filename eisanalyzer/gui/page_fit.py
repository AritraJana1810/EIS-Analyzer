"""Equivalent-circuit fitting page."""
from __future__ import annotations

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLineEdit,
                               QMessageBox, QProgressBar, QSplitter, QTableView, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..circuits import ELEMENT_HELP, ELEMENTS, PRESETS, Circuit, CircuitSyntaxError
from .units import write_excel
from ..fitting import fit_circuit, fit_many
from ..smart import suggest_circuits
from .common import Page, fmt, num_text
from ..results import add_step_column, describe, merge_fit_batch
from .state import META_LABELS, Task, run_task
from .widgets import Card, MetricTile, PandasModel, PlotCard, Switch, button, label, link_button, primary_button

COLS = ["Parameter", "Unit", "Initial", "Lower", "Upper", "Fix"]


class ElementDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Circuit elements")
        self.resize(720, 400)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Use  -  for series and  p(a, b, …)  for parallel.  Names = prefix + any suffix "
                            "(R0, Rct, CPEdl, Wo_diff …) and must be unique.  Q is an alias of CPE.", "secondary", wrap=True))
        formulas = {"R": "R", "C": "1 / (jωC)", "L": "jωL", "CPE": "1 / (Q (jω)^a)", "W": "σ (1 − j) / √ω",
                    "Wo": "R coth(√(jωτ)) / √(jωτ)", "Ws": "R tanh(√(jωτ)) / √(jωτ)", "G": "R / √(1 + jωτ)"}
        t = QTableWidget(len(ELEMENTS), 4)
        t.setHorizontalHeaderLabels(["Prefix", "Element", "Impedance", "Parameters"])
        for i, k in enumerate(ELEMENTS):
            subs, units, _ = ELEMENTS[k]
            for j, v in enumerate([k, ELEMENT_HELP[k], formulas[k],
                                   ", ".join(f"{(s.strip('_') or 'value')} [{u}]" for s, u in zip(subs, units))]):
                it = QTableWidgetItem(v)
                it.setFlags(Qt.ItemIsEnabled)
                t.setItem(i, j, it)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        t.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(t)
        lay.addWidget(label("Example:  R0-p(R1,CPE1)-p(R2,CPE2)-Wo1", "secondary"))


class FitPage(Page):
    def __init__(self, state, status):
        super().__init__(state, ["Current Fit", "Batch Results", "Parameter Trends", "✦ Suggestions"])
        self.status = status
        st = self.state
        self._ptables: dict = {}
        self.circ: Circuit | None = None

        # ============ view 0: current fit
        v0 = self.view_page()
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        self.t_spec = MetricTile("Spectrum")
        self.t_nrmse = MetricTile("NRMSE")
        self.t_chi = MetricTile("At bound")
        self.t_status = MetricTile("Status")
        for t in (self.t_spec, self.t_nrmse, self.t_chi, self.t_status):
            tiles.addWidget(t)
        v0.addLayout(tiles)
        self.warn = label("", "warning", wrap=True)
        self.warn.hide()
        v0.addWidget(self.warn)
        sp = QSplitter(Qt.Horizontal)
        sp.setHandleWidth(12)
        self.nyq = PlotCard("Nyquist fit")
        self.resid = PlotCard("Residuals & Bode")
        sp.addWidget(self.nyq)
        sp.addWidget(self.resid)
        sp.setSizes([560, 500])
        vs = QSplitter(Qt.Vertical)
        vs.setHandleWidth(12)
        vs.addWidget(sp)
        self.ptab_card = Card("Fitted parameters")
        self.res_table = QTableView()
        self.res_model = PandasModel()
        self.res_model.row_warn = lambda row: bool(row.get("On bound", False)) is True
        self.res_table.setModel(self.res_model)
        self.res_table.verticalHeader().setVisible(False)
        self.res_table.setAlternatingRowColors(True)
        self.res_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.ptab_card.vbox.addWidget(self.res_table)
        vs.addWidget(self.ptab_card)
        vs.setSizes([560, 220])
        v0.addWidget(vs, 1)

        # ============ view 1: batch table
        v1 = self.view_page()
        self.batch_card = Card("Batch results")
        self.batch_info = label("Run “Fit All Selected” to fill this table.", "secondary")
        self.batch_card.vbox.addWidget(self.batch_info)
        self.batch_table = QTableView()
        self.batch_model = PandasModel()
        self.batch_table.setModel(self.batch_model)
        self.batch_table.setAlternatingRowColors(True)
        self.batch_table.verticalHeader().setVisible(False)
        self.batch_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.batch_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.batch_table.doubleClicked.connect(self._open_batch_row)
        self.batch_card.vbox.addWidget(self.batch_table, 1)
        hb = QHBoxLayout()
        b = button("Export Table to Excel…", "ph.table")
        b.clicked.connect(self.export_batch)
        hb.addWidget(label("Double-click a row to inspect that fit.", "tertiary"))
        hb.addStretch(1)
        hb.addWidget(b)
        self.batch_card.vbox.addLayout(hb)
        v1.addWidget(self.batch_card, 1)

        # ============ view 2: trends
        v2 = self.view_page()
        bar = QHBoxLayout()
        bar.addWidget(label("x-axis", "secondary"))
        self.trend_x = QComboBox()
        self.trend_x.setMinimumWidth(200)
        bar.addWidget(self.trend_x)
        bar.addSpacing(12)
        self.sw_logy = Switch("Log y-axes")
        self.sw_err = Switch("Error bars", True)
        self.sw_nrmse = Switch("Include NRMSE", True)
        for w in (self.sw_logy, self.sw_err, self.sw_nrmse):
            bar.addWidget(w)
            w.toggled.connect(self.draw_trends)
        bar.addStretch(1)
        v2.addLayout(bar)
        self.trends = PlotCard("Parameter trends", min_height=420)
        v2.addWidget(self.trends, 1)
        self.trend_x.currentIndexChanged.connect(self.draw_trends)

        # ============ view 3: smart suggestions
        v3 = self.view_page()
        self.sug_info = label("Click “✦ Suggest Circuits” to let the software propose and rank equivalent circuits "
                              "for the current spectrum.", "secondary", wrap=True)
        v3.addWidget(self.sug_info)
        sp3 = QSplitter(Qt.Vertical)
        sp3.setHandleWidth(12)
        self.sug_plot = PlotCard("Top suggestions")
        sp3.addWidget(self.sug_plot)
        sc = Card("Ranked candidates")
        self.sug_table = QTableView()
        self.sug_model = PandasModel()
        self.sug_table.setModel(self.sug_model)
        self.sug_table.setAlternatingRowColors(True)
        self.sug_table.verticalHeader().setVisible(False)
        self.sug_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.sug_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.sug_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.sug_table.horizontalHeader().setStretchLastSection(True)
        self.sug_table.doubleClicked.connect(lambda idx: self.use_suggestion(idx.row()))
        sc.vbox.addWidget(self.sug_table, 1)
        hb3 = QHBoxLayout()
        hb3.addWidget(label("Ranked by BIC (lower is better; ΔBIC > 10 ≈ strong evidence against). Flagged fits "
                            "are listed last. Statistics cannot prove a circuit is physically right — judge the "
                            "suggestion against your electrochemistry.", "tertiary", wrap=True), 1)
        ub = primary_button("Use This Circuit", "ph.check")
        ub.clicked.connect(lambda: self.use_suggestion(self.sug_table.currentIndex().row()))
        hb3.addWidget(ub)
        sc.vbox.addLayout(hb3)
        sp3.addWidget(sc)
        sp3.setSizes([430, 330])
        v3.addWidget(sp3, 1)
        self.suggestions = None
        self.sug_plot.info_provider = self._info
        self.sug_plot.data_provider = lambda: ({"Ranked candidates": self.suggestions[1].table()}
                                               if self.suggestions else {})

        # ============ inspector
        self.section("Circuit")
        self.preset = QComboBox()
        self.preset.addItem("Presets…", None)
        for k, v in PRESETS.items():
            self.preset.addItem(k, v)
        self.inspector.addWidget(self.preset)
        self.circuit_edit = QLineEdit(PRESETS["SEI + charge transfer + finite diffusion"])
        self.circuit_edit.setObjectName("mono")
        self.circuit_edit.setPlaceholderText("e.g. R0-p(R1,CPE1)-Wo1")
        self.inspector.addWidget(self.circuit_edit)
        row = QHBoxLayout()
        self.circ_status = label("", "ok")
        row.addWidget(self.circ_status, 1)
        lk = link_button("Element reference")
        lk.clicked.connect(lambda: ElementDialog(self).exec())
        row.addWidget(lk)
        self.inspector.addLayout(row)
        self.inspector.addWidget(label("My circuits", "secondary"))
        self.lib_combo = QComboBox()
        self.inspector.addWidget(self.lib_combo)
        lrow = QHBoxLayout()
        for txt, fn, tip in (("Save", self.lib_save, "Save the current circuit with its initial values and bounds"),
                             ("Delete", self.lib_delete, "Remove the selected circuit from the library"),
                             ("Import…", self.lib_import, "Add circuits from a library file (.json)"),
                             ("Export…", self.lib_export, "Save the whole library to a file to share it")):
            b = link_button(txt)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            lrow.addWidget(b)
        lrow.addStretch(1)
        self.inspector.addLayout(lrow)
        self.lib_combo.activated.connect(self.lib_load)
        self._lib_refresh()
        self.btn_smart = button("✦  Suggest Circuits…", None)
        self.btn_smart.setToolTip("Propose candidate circuits from the DRT and the low-frequency behaviour, fit them "
                                  "all and rank them by the Bayesian information criterion.")
        self.btn_smart.clicked.connect(self.run_smart)
        self.inspector.addWidget(self.btn_smart)

        self.section("Parameters")
        self.ptable = QTableWidget(0, len(COLS))
        self.ptable.setHorizontalHeaderLabels(COLS)
        self.ptable.verticalHeader().setVisible(False)
        self.ptable.setAlternatingRowColors(True)
        hh = self.ptable.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)      # values keep their full width
        self.ptable.setColumnHidden(1, True)
        self.ptable.setMinimumHeight(250)
        self.inspector.addWidget(self.ptable)
        row = QHBoxLayout()
        b1 = button("Guess from Data", "ph.lightning")
        b1.clicked.connect(lambda: self.reset_params(force=True))
        b2 = button("Use Last Fit", "ph.arrow-counter-clockwise")
        b2.clicked.connect(self.use_last_fit)
        row.addWidget(b1)
        row.addWidget(b2)
        self.inspector.addLayout(row)
        self.inspector.addWidget(label("Lower bound > 0 ⇒ fitted on a log scale.  Units: hover a parameter.",
                                       "tertiary", wrap=True))

        self.section("Options")
        self.inspector.addWidget(label("Weighting", "secondary"))
        self.weighting = QComboBox()
        for k, t in (("modulus", "Modulus  (1/|Z|)"), ("unit", "Unit (none)"), ("proportional", "Proportional (Re, Im separately)")):
            self.weighting.addItem(t, k)
        self.inspector.addWidget(self.weighting)
        self.inspector.addWidget(label("NRMSE normalisation", "secondary"))
        self.nnorm = QComboBox()
        self.nnorm.addItem("Range of |Z|", "range")
        self.nnorm.addItem("Mean |Z|", "mean")
        self.inspector.addWidget(self.nnorm)
        self.sw_seed = Switch("Seed batch fits with previous result", True)
        self.inspector.addWidget(self.sw_seed)

        self.section("Run")
        self.btn_fit = primary_button("Fit Current Spectrum", "ph.play")
        self.btn_fit.clicked.connect(self.fit_current)
        self.btn_batch = button("Fit All Selected", "ph.stack")
        self.btn_batch.clicked.connect(self.fit_all)
        self.inspector.addWidget(self.btn_fit)
        self.inspector.addWidget(self.btn_batch)
        self.prog = QProgressBar()
        self.prog.setTextVisible(False)
        self.prog.hide()
        self.inspector.addWidget(self.prog)
        self.finish_inspector()

        # data providers for Excel export
        for card in (self.nyq, self.resid, self.trends):
            card.info_provider = self._info
        self.nyq.data_provider = self._frames_current
        self.resid.data_provider = self._frames_current
        self.trends.data_provider = lambda: ({"Batch results": self._batch()["table"]} if self._batch() else {})

        self.preset.activated.connect(self._preset)
        self.circuit_edit.textChanged.connect(self._circuit_changed)
        st.currentChanged.connect(self.on_current)
        st.spectraChanged.connect(self.on_spectra)
        self._circuit_changed(self.circuit_edit.text())

    # ------------------------------------------------------------------ circuit & params
    def _preset(self, i):
        v = self.preset.itemData(i)
        if v:
            self.circuit_edit.setText(v)
        self.preset.setCurrentIndex(0)

    def _circuit_changed(self, text):
        self._store_params()
        try:
            self.circ = Circuit(text)
        except CircuitSyntaxError as e:
            self.circ = None
            self.circ_status.setObjectName("error")
            self.circ_status.setText(f"✗ {e}")
            self._restyle(self.circ_status)
            self.btn_fit.setEnabled(False)
            self.btn_batch.setEnabled(False)
            return
        self.circ_status.setObjectName("ok")
        self.circ_status.setText(f"✓ {len(self.circ.params)} parameters")
        self._restyle(self.circ_status)
        self.btn_fit.setEnabled(True)
        self.btn_batch.setEnabled(True)
        self.reset_params(force=False)
        self.redraw()

    @staticmethod
    def _restyle(w):
        w.style().unpolish(w)
        w.style().polish(w)

    def _store_params(self):
        if self.circ is None or self.ptable.rowCount() != len(self.circ.params):
            return
        try:
            self._ptables[self.circ.text] = self.read_params(validate=False)
        except Exception:  # noqa: BLE001
            pass

    def reset_params(self, force=False):
        c = self.circ
        if c is None:
            return
        if not force and c.text in self._ptables:
            p0, lo, hi, fx = self._ptables[c.text]
        else:
            s = self.state.current
            p0, lo, hi = c.default_guess(s.freq if s else None, s.Z if s else None)
            fx = np.zeros(len(p0), bool)
        self.fill_params(p0, lo, hi, fx)

    def fill_params(self, p0, lo, hi, fx):
        c = self.circ
        self.ptable.blockSignals(True)
        self.ptable.setRowCount(len(c.params))
        for i, prm in enumerate(c.params):
            it = QTableWidgetItem(prm.name)
            it.setFlags(Qt.ItemIsEnabled)
            from ..circuits import area_unit
            from . import units as _u
            unit = area_unit(prm.unit) if _u.AREA else prm.unit
            it.setToolTip(f"{prm.name}  [{unit}]")
            self.ptable.setItem(i, 0, it)
            self.ptable.setItem(i, 1, QTableWidgetItem(prm.unit))
            for j, v in ((2, p0[i]), (3, lo[i]), (4, hi[i])):
                vi = QTableWidgetItem(num_text(v))
                vi.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                vi.setToolTip(unit)
                self.ptable.setItem(i, j, vi)
            ck = QTableWidgetItem()
            ck.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            ck.setCheckState(Qt.Checked if fx[i] else Qt.Unchecked)
            self.ptable.setItem(i, 5, ck)
        self.ptable.blockSignals(False)
        self._ptables[c.text] = (np.asarray(p0, float), np.asarray(lo, float), np.asarray(hi, float), np.asarray(fx, bool))

    def read_params(self, validate=True):
        n = self.ptable.rowCount()
        out = np.zeros((3, n))
        fx = np.zeros(n, bool)
        for i in range(n):
            for j in range(3):
                txt = self.ptable.item(i, 2 + j).text().strip().replace(",", ".")
                try:
                    out[j, i] = float(txt)
                except ValueError:
                    raise ValueError(f"Invalid number “{txt}” for {self.ptable.item(i, 0).text()}")
            fx[i] = self.ptable.item(i, 5).checkState() == Qt.Checked
        p0, lo, hi = out
        if validate:
            bad = [self.ptable.item(i, 0).text() for i in range(n) if not lo[i] < hi[i]]
            if bad:
                raise ValueError("Lower bound must be smaller than upper bound for: " + ", ".join(bad))
        return p0, lo, hi, fx

    def use_last_fit(self):
        r = self._shown_result()
        if r is None or self.circ is None or r.circuit != self.circ.text:
            return
        p0, lo, hi, fx = self.read_params(validate=False)
        self.fill_params(r.values, lo, hi, fx)

    # ------------------------------------------------------------------ running
    def _settings(self):
        return dict(weighting=self.weighting.currentData(), nrmse_norm=self.nnorm.currentData())

    def _info(self):
        d = self.state.info()
        d.update({"circuit": self.circ.text if self.circ else "", **self._settings(),
                  "NRMSE definition": "sqrt(mean |Z - Zfit|^2) / (max|Z| - min|Z|)" if self.nnorm.currentData() == "range"
                  else "sqrt(mean |Z - Zfit|^2) / mean|Z|"})
        return d

    def _error(self, msg):
        self.prog.hide()
        self.btn_fit.setEnabled(True)
        self.btn_batch.setEnabled(True)
        QMessageBox.warning(self, "Fit failed", msg.split("\n\n")[0])

    def fit_current(self):
        s = self.state.current
        if s is None or self.circ is None:
            return
        try:
            p0, lo, hi, fx = self.read_params()
        except ValueError as e:
            QMessageBox.warning(self, "Parameters", str(e))
            return
        self._ptables[self.circ.text] = (p0, lo, hi, fx)
        self.btn_fit.setEnabled(False)
        self.status(f"Fitting spectrum #{s.index}…")
        task = Task(fit_circuit, self.circ, s.freq, s.Z, p0, lo, hi, fx, **self._settings())

        def done(r):
            r.meta = dict(s.meta, **{"spectrum #": s.index})
            self.state.fit_single = (self.state.key(), r)
            self.btn_fit.setEnabled(True)
            self.status(f"Spectrum #{s.index}: NRMSE {100 * r.nrmse:.3f} %")
            self.view_switch.setCurrentIndex(0)
            self.redraw()
        run_task(task, done, self._error)

    def fit_all(self):
        sp = self.state.selected
        if not sp or self.circ is None:
            return
        try:
            p0, lo, hi, fx = self.read_params()
        except ValueError as e:
            QMessageBox.warning(self, "Parameters", str(e))
            return
        self._ptables[self.circ.text] = (p0, lo, hi, fx)
        self.btn_batch.setEnabled(False)
        self.btn_fit.setEnabled(False)
        self.prog.setRange(0, len(sp))
        self.prog.setValue(0)
        self.prog.show()
        circ = self.circ
        key = self.state.key()
        settings = self._settings()
        task = Task(fit_many, circ, sp, p0, lo, hi, fx, propagate=self.sw_seed.isChecked(), with_progress=True,
                    **settings)

        def prog(i, n):
            self.prog.setValue(i)
            self.status(f"Fitting {i} / {n}…")

        data = self.state.data_settings()

        def done(out):
            res, df = out
            new = {"circuit": circ.text, "results": res, "table": add_step_column(df), "settings": settings,
                   "data": data}
            merged, note = merge_fit_batch(self.state.fit_batch.get(key), new)
            self.state.fit_batch[key] = merged
            self.prog.hide()
            self.btn_batch.setEnabled(True)
            self.btn_fit.setEnabled(True)
            nb = int((df["at bound"] != "").sum())
            self.status(f"Fitted {len(res)} spectra · median NRMSE {df['NRMSE (%)'].median():.3f} %"
                        + (f" · {nb} with parameters on a bound" if nb else "")
                        + f" · batch now holds {describe([(r.meta.get('spectrum #'), r.meta) for r in merged['results']])}"
                        + (f" · ⚠ {note}" if note else ""))
            if note:
                QMessageBox.information(self, "Batch replaced", note[0].upper() + note[1:] + ".")
            self.fill_batch()
            self.view_switch.setCurrentIndex(2)
            self.redraw()
        run_task(task, done, self._error, prog)

    # ------------------------------------------------------------------ circuit library
    def _lib(self):
        from PySide6.QtCore import QSettings
        from .. import library
        txt = QSettings("EISAnalyzer", "EISAnalyzer").value("circuit_library", "")
        try:
            return library.loads(txt) if txt else []
        except Exception:  # noqa: BLE001
            return []

    def _lib_store(self, entries):
        from PySide6.QtCore import QSettings
        from .. import library
        QSettings("EISAnalyzer", "EISAnalyzer").setValue("circuit_library", library.dumps(entries))
        self._lib_refresh()

    def _lib_refresh(self):
        self.lib_combo.blockSignals(True)
        self.lib_combo.clear()
        lib = self._lib()
        self.lib_combo.addItem("Saved circuits…" if lib else "(library empty — click Save)", None)
        for e in lib:
            self.lib_combo.addItem(f"{e['name']}   ·   {e['circuit']}", e["name"])
        self.lib_combo.blockSignals(False)

    def lib_save(self):
        from PySide6.QtWidgets import QInputDialog
        if self.circ is None:
            return
        try:
            p0, lo, hi, fx = self.read_params()
        except ValueError as e:
            QMessageBox.warning(self, "Parameters", str(e))
            return
        name, ok = QInputDialog.getText(self, "Save circuit", "Name:", text=self.circ.text)
        if not ok or not name.strip():
            return
        from .. import library
        entry = {"name": name.strip(), "circuit": self.circ.text, "p0": list(p0), "lower": list(lo),
                 "upper": list(hi), "fixed": [bool(x) for x in fx]}
        self._lib_store(library.merge(self._lib(), [entry]))
        self.status(f"Saved “{name.strip()}” to your circuit library")

    def lib_load(self, i):
        name = self.lib_combo.itemData(i)
        e = next((x for x in self._lib() if x["name"] == name), None)
        if e is None:
            return
        self.circuit_edit.setText(e["circuit"])
        if "p0" in e:
            n = len(self.circ.params)
            self.fill_params(e["p0"], e.get("lower", [1e-12] * n), e.get("upper", [1e12] * n),
                             e.get("fixed", [False] * n))
        self.redraw()

    def lib_delete(self):
        name = self.lib_combo.currentData()
        if name is None:
            return
        self._lib_store([e for e in self._lib() if e["name"] != name])

    def lib_import(self):
        from .. import library
        fn, _ = QFileDialog.getOpenFileName(self, "Import circuits", "", "Circuit library (*.json)")
        if not fn:
            return
        try:
            with open(fn, encoding="utf-8") as fh:
                new = library.loads(fh.read())
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Import failed", str(e))
            return
        self._lib_store(library.merge(self._lib(), new))
        self.status(f"Imported {len(new)} circuit(s)")

    def lib_export(self):
        from .. import library
        lib = self._lib()
        if not lib:
            QMessageBox.information(self, "Library empty", "Save a circuit first.")
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Export circuits", "circuits.json", "Circuit library (*.json)")
        if fn:
            with open(fn if fn.endswith(".json") else fn + ".json", "w", encoding="utf-8") as fh:
                fh.write(library.dumps(lib))

    # ------------------------------------------------------------------ project settings
    def settings(self):
        self._store_params()
        return {"circuit": self.circuit_edit.text(),
                "ptables": {k: [list(map(float, v[0])), list(map(float, v[1])), list(map(float, v[2])),
                                [bool(x) for x in v[3]]] for k, v in self._ptables.items()},
                "weighting": self.weighting.currentIndex(), "nnorm": self.nnorm.currentIndex(),
                "seed": self.sw_seed.isChecked()}

    def apply_settings(self, s):
        import numpy as _np
        self._ptables = {k: (_np.array(v[0]), _np.array(v[1]), _np.array(v[2]), _np.array(v[3], bool))
                         for k, v in s.get("ptables", {}).items()}
        self.weighting.setCurrentIndex(s.get("weighting", 0))
        self.nnorm.setCurrentIndex(s.get("nnorm", 0))
        self.sw_seed.setChecked(s.get("seed", True))
        self.circ = None
        self.circuit_edit.setText(s.get("circuit", self.circuit_edit.text()))
        self._circuit_changed(self.circuit_edit.text())
        self.fill_batch()

    # ------------------------------------------------------------------ smart mode
    def run_smart(self):
        s = self.state.current
        if s is None:
            return
        self.btn_smart.setEnabled(False)
        self.prog.setRange(0, 100)
        self.prog.setValue(0)
        self.prog.show()
        self.view_switch.setCurrentIndex(3)
        self.sug_info.setText(f"Analysing spectrum #{s.index}: building candidates from the DRT and fitting them…")

        def prog(i, n):
            self.prog.setValue(int(100 * i / max(n, 1)))
            self.status(f"Smart mode: fitting candidate {min(i, n)} / {n}…")

        def done(rep):
            self.prog.hide()
            self.btn_smart.setEnabled(True)
            self.suggestions = (s.index, rep)
            h = rep.hints
            tail = {"blocking": "blocking / reflective (capacitive)", "diffusion": "diffusion-like",
                    "resistive": "closing onto the real axis"}[h["tail"]]
            self.sug_info.setText(
                f"Spectrum #{s.index} · DRT resolves {h['n_peaks']} arc-like process(es) besides the low-frequency tail · tail "
                f"{tail} ({h['tail_angle_deg']:.0f}°) · {'inductive points present' if h['inductive'] else 'no inductive points'}"
                f" · {len(rep.suggestions)} candidates fitted.")
            self.sug_model.set_df(rep.table())
            self.sug_table.selectRow(0)
            self.draw_suggestions()
            best = rep.suggestions[0] if rep.suggestions else None
            self.status(f"Smart mode: best = {best.circuit} (NRMSE {100 * best.nrmse:.3f} %)" if best else "Smart mode: no fit")
        run_task(Task(suggest_circuits, s.freq, s.Z, weighting=self.weighting.currentData(), with_progress=True),
                 done, lambda m: (self.prog.hide(), self.btn_smart.setEnabled(True), self._error(m)), prog)

    def draw_suggestions(self):
        if not self.suggestions:
            self.sug_plot.placeholder("No suggestions yet")
            return
        idx, rep = self.suggestions
        s = next((x for x in self.state.selected if x.index == idx), None)
        ax1, ax2 = self.sug_plot.new(1, 2)
        if s is not None:
            ax1.plot(s.Z.real, -s.Z.imag, "o", ms=4, color="#8E8E93", label="data")
            ax2.loglog(s.freq, np.abs(s.Z), "o", ms=3.5, color="#8E8E93")
        from .theme import SERIES
        for k, sg in enumerate(rep.suggestions[:3]):
            r = sg.result
            ff = np.logspace(np.log10(r.freq.min()), np.log10(r.freq.max()), 300)
            Zs = Circuit(sg.circuit).impedance(r.values, ff)
            ax1.plot(Zs.real, -Zs.imag, "-", lw=2 - 0.4 * k, color=SERIES[k], label=f"#{k + 1} {sg.circuit}")
            ax2.loglog(ff, np.abs(Zs), "-", lw=2 - 0.4 * k, color=SERIES[k])
        ax1.set_aspect("equal", adjustable="datalim")
        ax1.set_xlabel("Z′ (Ω)")
        ax1.set_ylabel("−Z″ (Ω)")
        ax1.legend(fontsize=7.5)
        ax2.set_xlabel("f (Hz)")
        ax2.set_ylabel("|Z| (Ω)")
        self.sug_plot.draw()

    def use_suggestion(self, row):
        if not self.suggestions or row < 0:
            return
        sg = self.suggestions[1].suggestions[row]
        self.circuit_edit.setText(sg.circuit)
        _, lo, hi, fx = self.read_params(validate=False)
        self.fill_params(sg.result.values, lo, hi, fx)
        r = sg.result
        r.meta = {"spectrum #": self.suggestions[0]}
        self.state.fit_single = (self.state.key(), r)
        self.view_switch.setCurrentIndex(0)
        self.redraw()
        self.status(f"Using {sg.circuit} — fitted values loaded as initial guesses")

    # ------------------------------------------------------------------ views
    def _batch(self):
        b = self.state.fit_batch.get(self.state.key())
        if b and self.circ is not None and b["circuit"] == self.circ.text:
            return b
        return b

    def _shown_result(self):
        st = self.state
        s = st.current
        if s is None:
            return None
        if st.fit_single and st.fit_single[0] == st.key() and st.fit_single[1].meta.get("spectrum #") == s.index \
                and self.circ is not None and st.fit_single[1].circuit == self.circ.text:
            return st.fit_single[1]
        b = self._batch()
        if b and self.circ is not None and b["circuit"] == self.circ.text:
            for r in b["results"]:
                if r.meta.get("spectrum #") == s.index and len(r.freq) == len(s.freq):
                    return r
        return None

    def on_current(self):
        self.redraw()

    def on_spectra(self):
        st = self.state
        self.btn_batch.setText(f"Fit All Selected ({len(st.selected)})")
        cur = self.trend_x.currentData()
        self.trend_x.blockSignals(True)
        self.trend_x.clear()
        for k in st.meta_keys():
            self.trend_x.addItem(META_LABELS.get(k, k), k)
        i = self.trend_x.findData(cur)
        self.trend_x.setCurrentIndex(i if i >= 0 else 0)
        self.trend_x.blockSignals(False)
        self.fill_batch()
        self.redraw()

    def fill_batch(self):
        b = self._batch()
        if not b:
            self.batch_model.set_df(pd.DataFrame())
            self.batch_info.setText("Run “Fit All Selected” to fill this table.")
            return
        df = b["table"]
        names = b["results"][0].names
        front = ["spectrum #"] + [c for c in ("step", "cycle number", "Ewe_V", "Ece_V", "Q_step_mAh") if c in df]
        cols = front + names + ["NRMSE (%)", "converged", "at bound"]
        self.batch_model.set_df(df[cols])
        nb = int((df["at bound"] != "").sum())
        held = describe([(r.meta.get("spectrum #"), r.meta) for r in b["results"]])
        self.batch_info.setText(f"Batch holds {held} · circuit {b['circuit']} · median NRMSE {df['NRMSE (%)'].median():.3f} %"
                                + (f" · ⚠ {nb} fits have parameters on a bound" if nb else ""))

    def _open_batch_row(self, idx):
        n = int(self.batch_model.df().iat[idx.row(), 0])
        self.state.set_current(n)
        self.view_switch.setCurrentIndex(0)

    def redraw(self):
        self.draw_current()
        self.draw_trends()

    def draw_current(self):
        st = self.state
        s = st.current
        if s is None:
            self.nyq.placeholder("Load a file and select a spectrum")
            self.resid.placeholder("")
            for t in (self.t_spec, self.t_nrmse, self.t_chi, self.t_status):
                t.set("—", tone=None)
            self.res_model.set_df(pd.DataFrame())
            return
        r = self._shown_result()
        self.t_spec.set(f"#{s.index}", ", ".join(f"{k}: {fmt(v)}" for k, v in s.meta.items()))
        ax = self.nyq.new()
        ax.plot(s.Z.real, -s.Z.imag, "o", ms=4.5, label="data", color="#8E8E93" if r else None, zorder=3)
        self.nyq.add_hover(ax, s.Z.real, -s.Z.imag, [f"f = {f:.4g} Hz" for f in s.freq])
        ff = np.logspace(np.log10(s.freq.min()), np.log10(s.freq.max()), 400)
        if r is not None:
            Zs = Circuit(r.circuit).impedance(r.values, ff)
            ax.plot(Zs.real, -Zs.imag, "-", lw=2, label="fit", color="#007AFF")
            # colours follow the same rules as the report (results.fit_quality)
            from ..results import NRMSE_FACTOR
            b = self._batch()
            med = (float(b["table"]["NRMSE (%)"].median()) / 100
                   if b and self.circ is not None and b["circuit"] == r.circuit else None)
            high = med is not None and r.nrmse > NRMSE_FACTOR * med
            tone = "bad" if not r.success else ("warn" if (r.at_bound or high) else "good")
            why = [f"normalised by {r.nrmse_norm} of |Z|", f"weighted χ²ᵣ = {fmt(r.chi2_red, 3)}"]
            if med is not None:
                why.append(f"batch median {100 * med:.3g} %" + (f" — this fit is above {NRMSE_FACTOR:g} × median" if high else ""))
            self.t_nrmse.set(f"{100 * r.nrmse:.3f} %", "\n".join(why), tone)
            self.t_chi.set(", ".join(r.at_bound) if r.at_bound else "none",
                           "Parameters that ended on a bound (their standard errors are undefined)",
                           "warn" if r.at_bound else "good")
            self.t_status.set("Converged" if r.success else "Not converged", r.message,
                              "good" if r.success else "bad")
            if r.at_bound:
                self.warn.setText("⚠  On a bound: " + ", ".join(r.at_bound) +
                                  ".  Their standard errors are undefined — adjust bounds, fix them, or simplify the circuit.")
                self.warn.show()
            else:
                self.warn.hide()
            rel = np.where(r.values != 0, 100 * r.stderr / np.abs(r.values), np.nan)
            from ..circuits import area_unit
            from . import units as _u
            units = {p.name: (area_unit(p.unit) if _u.AREA else p.unit) for p in Circuit(r.circuit).params}
            self.res_model.set_df(pd.DataFrame({"Parameter": r.names, "Unit": [units[n] for n in r.names],
                                                "Value": r.values, "Std. error": r.stderr, "Rel. error (%)": rel,
                                                "Fixed": r.fixed, "On bound": [n in r.at_bound for n in r.names]}))
        else:
            self.warn.hide()
            self.t_nrmse.set("—", tone=None)
            self.t_chi.set("—", tone=None)
            self.t_status.set("Not fitted", tone=None)
            self.res_model.set_df(pd.DataFrame())
            if self.circ is not None:
                try:
                    p0 = self.read_params(validate=False)[0]
                    Zg = self.circ.impedance(p0, ff)
                    if np.all(np.isfinite(Zg)):
                        ax.plot(Zg.real, -Zg.imag, "--", lw=1.2, color="#AEAEB2", label="initial guess")
                except Exception:  # noqa: BLE001
                    pass
        ax.set_xlabel("Z′ (Ω)")
        ax.set_ylabel("−Z″ (Ω)")
        ax.set_aspect("equal", adjustable="datalim")
        self.nyq.setTitle(f"Nyquist fit · spectrum #{s.index}")
        ax.legend()
        self.nyq.draw()

        a1, a2 = self.resid.new(2, 1, sharex=True)
        if r is not None:
            a1.axhline(0, color="#AEAEB2", lw=0.8)
            a1.semilogx(r.freq, 100 * (r.Zfit.real - r.Z.real) / np.abs(r.Z), "o-", ms=3, label="ΔZ′ / |Z|")
            a1.semilogx(r.freq, 100 * (r.Zfit.imag - r.Z.imag) / np.abs(r.Z), "o-", ms=3, label="ΔZ″ / |Z|")
            a1.set_ylabel("residual (%)")
            a1.legend(ncol=2)
            Zs = Circuit(r.circuit).impedance(r.values, ff)
            a2.loglog(s.freq, np.abs(s.Z), "o", ms=3.5, color="#8E8E93", label="|Z| data")
            a2.loglog(ff, np.abs(Zs), "-", color="#007AFF", label="|Z| fit")
            b2 = a2.twinx()
            b2.semilogx(s.freq, -np.degrees(np.angle(s.Z)), "s", ms=3, color="#FF9500", alpha=0.7, label="−phase data")
            b2.semilogx(ff, -np.degrees(np.angle(Zs)), "-", color="#FF9500", lw=1.2, label="−phase fit")
            b2.set_ylabel("−phase (°)")
            b2.grid(False)
            b2.spines["right"].set_visible(True)
        else:
            a1.text(0.5, 0.5, "Fit to see residuals", transform=a1.transAxes, ha="center", va="center", color="#AEAEB2")
            a2.loglog(s.freq, np.abs(s.Z), "o", ms=3.5)
        a2.set_ylabel("|Z| (Ω)")
        a2.set_xlabel("f (Hz)")
        self.resid.draw()

    def _frames_current(self):
        s = self.state.current
        r = self._shown_result()
        if s is None:
            return {}
        d = pd.DataFrame({"freq (Hz)": s.freq, "Z' data (Ohm)": s.Z.real, "-Z'' data (Ohm)": -s.Z.imag,
                          "|Z| data (Ohm)": np.abs(s.Z), "-phase data (deg)": -np.degrees(np.angle(s.Z))})
        out = {"Data": d}
        if r is not None:
            d["Z' fit (Ohm)"] = r.Zfit.real
            d["-Z'' fit (Ohm)"] = -r.Zfit.imag
            d["residual Z' / |Z| (%)"] = 100 * (r.Zfit.real - r.Z.real) / np.abs(r.Z)
            d["residual Z'' / |Z| (%)"] = 100 * (r.Zfit.imag - r.Z.imag) / np.abs(r.Z)
            ff = np.logspace(np.log10(s.freq.min()), np.log10(s.freq.max()), 400)
            Zs = Circuit(r.circuit).impedance(r.values, ff)
            out["Fit curve (dense)"] = pd.DataFrame({"freq (Hz)": ff, "Z' (Ohm)": Zs.real, "-Z'' (Ohm)": -Zs.imag,
                                                     "|Z| (Ohm)": np.abs(Zs), "-phase (deg)": -np.degrees(np.angle(Zs))})
            out["Parameters"] = pd.concat([self.res_model.df(), pd.DataFrame(
                {"Parameter": ["NRMSE (%)", "chi2_red (weighted)"], "Value": [100 * r.nrmse, r.chi2_red]})], ignore_index=True)
        return out

    def draw_trends(self):
        b = self._batch()
        if not b:
            self.trends.placeholder("Run “Fit All Selected” to see how the parameters change")
            return
        df = b["table"]
        names = list(b["results"][0].names) + (["NRMSE (%)"] if self.sw_nrmse.isChecked() else [])
        xk = self.trend_x.currentData() or "spectrum #"
        x = df[xk].to_numpy(float) if xk in df else df["spectrum #"].to_numpy(float)
        ncol = 3 if len(names) > 4 else 2
        nrow = int(np.ceil(len(names) / ncol))
        axs = np.atleast_1d(self.trends.new(nrow, ncol, sharex=True)).ravel()
        self.trends.canvas.setMinimumHeight(max(420, 210 * nrow))
        from .theme import SERIES
        for k, (ax, n) in enumerate(zip(axs, names)):
            y = df[n].to_numpy(float)
            e = df[n + " stderr"].to_numpy(float) if (n + " stderr") in df and self.sw_err.isChecked() else None
            c = SERIES[k % len(SERIES)]
            ax.errorbar(x, y, yerr=e, fmt="o-", ms=3, lw=1.2, color=c, ecolor=c, elinewidth=0.8, capsize=0,
                        alpha=0.95, label=n)
            ax.set_title(n, loc="left")
            ax.set_ylabel(n)
            if self.sw_logy.isChecked() and np.all(y[np.isfinite(y)] > 0):
                ax.set_yscale("log")
            if k >= len(names) - ncol:
                ax.set_xlabel(META_LABELS.get(xk, xk))
            ax.tick_params(labelbottom=True)
        for ax in axs[len(names):]:
            ax.set_visible(False)
        self.trends.draw()

    def export_batch(self):
        b = self._batch()
        if not b:
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Export batch fit", "fit_results.xlsx", "Excel workbook (*.xlsx)")
        if fn:
            write_excel(fn if fn.endswith(".xlsx") else fn + ".xlsx", {"Batch fit results": b["table"]}, self._info())
