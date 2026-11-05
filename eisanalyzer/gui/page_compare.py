"""Compare page: overlay several files (cells, temperatures, electrolytes)."""
from __future__ import annotations

import os

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar

from .. import io as eio
from ..analysis import cycle_summary, dqdv
from ..circuits import Circuit
from ..drt import compute_drt
from . import units
from .state import Task, run_task
from .theme import SERIES
from .common import Page
from .widgets import PlotCard, Switch, button, label, primary_button

KINDS = [("nyqZ", "Nyquist impedance"), ("nyqY", "Nyquist admittance"), ("bode", "Bode impedance"),
         ("drt", "DRT (uses the DRT tab settings)"), ("EQ", "Voltage vs capacity (per half cycle)"),
         ("dqdv", "dQ/dV (uses the Cycling tab settings)"), ("cycles", "Cycle summary: capacity & CE")]
LS = ["-", "--", "-.", ":"]


class ComparePage(Page):
    def __init__(self, state, status, win):
        super().__init__(state)
        self.status = status
        self.win = win
        self._drt = {}
        self.info = label("Tick the files to compare in the panel on the right.", "secondary", wrap=True)
        self.content.addWidget(self.info)
        self.plot = PlotCard("Comparison", min_height=500)
        self.content.addWidget(self.plot, 1)
        self.plot.data_provider = self._frames
        self.plot.info_provider = self._info
        self.plot.area_fn = lambda: (1.0 if self._units_consistent([n for n, _ in self.chosen()]) == "area" else None)

        self.section("Files")
        self.files = QListWidget()
        self.files.setMinimumHeight(150)
        self.files.itemChanged.connect(lambda *_: self.redraw())
        self.inspector.addWidget(self.files)
        self.inspector.addWidget(label("Double-click a name to change its legend label.", "tertiary"))
        self.section("Plot")
        self.kind = QComboBox()
        for k, t in KINDS:
            self.kind.addItem(t, k)
        self.inspector.addWidget(self.kind)
        self.inspector.addWidget(label("Impedance channel", "secondary"))
        self.channel = QComboBox()
        for ch in ("WE (Ewe/I)", "CE (Ece/I)", "Cell (WE-CE)"):
            self.channel.addItem(ch, ch)
        self.inspector.addWidget(self.channel)
        self.inspector.addWidget(label("Spectra per file", "secondary"))
        self.spec = QLineEdit("1")
        self.spec.setPlaceholderText("1 · last · 1,10,20 · all")
        self.inspector.addWidget(self.spec)
        self.sel_by = QComboBox()
        self.sel_by.addItem("by spectrum # (1…N)", "index")
        self.sel_by.addItem("by EC-Lab cycle number", "cycle number")
        self.sel_by.addItem("by EC-Lab half cycle", "half cycle")
        self.sel_by.addItem("by EC-Lab z cycle", "z cycle")
        self.inspector.addWidget(self.sel_by)
        self.inspector.addWidget(label("Cycles (capacity plots)", "secondary"))
        self.cycles = QLineEdit("all")
        self.cycles.setPlaceholderText("half cycles: all · 1-2 · 3")
        self.inspector.addWidget(self.cycles)
        self.sw_fit = Switch("Show existing fits (dashed)", True)
        self.inspector.addWidget(self.sw_fit)
        self.sw_eq = Switch("Equal axis scaling (Nyquist)", True)
        self.inspector.addWidget(self.sw_eq)
        self.btn_drt = primary_button("Compute DRTs", "ph.play")
        self.btn_drt.clicked.connect(self.compute_drts)
        self.inspector.addWidget(self.btn_drt)
        self.prog = QProgressBar()
        self.prog.setTextVisible(False)
        self.prog.hide()
        self.inspector.addWidget(self.prog)
        self.finish_inspector()

        for w in (self.kind, self.channel, self.sel_by):
            w.currentIndexChanged.connect(self.redraw)
        for w in (self.spec, self.cycles):
            w.editingFinished.connect(self.redraw)
        for w in (self.sw_fit, self.sw_eq):
            w.toggled.connect(self.redraw)
        self.kind.currentIndexChanged.connect(lambda: self.btn_drt.setVisible(self.kind.currentData() == "drt"))
        self.btn_drt.setVisible(False)
        state.filesChanged.connect(self.on_files)

    # ------------------------------------------------------------------
    def on_files(self):
        st = self.state
        checked = {self.files.item(i).data(Qt.UserRole): (self.files.item(i).checkState(), self.files.item(i).text())
                   for i in range(self.files.count())}
        self.files.blockSignals(True)
        self.files.clear()
        for n in st.files:
            prev = checked.get(n)
            it = QListWidgetItem(prev[1] if prev else os.path.splitext(n)[0])
            it.setData(Qt.UserRole, n)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEditable)
            it.setCheckState(prev[0] if prev else Qt.Unchecked)
            it.setToolTip(n)
            self.files.addItem(it)
        self.files.blockSignals(False)
        self.redraw()

    def chosen(self):
        out = []
        for i in range(self.files.count()):
            it = self.files.item(i)
            if it.checkState() == Qt.Checked:
                out.append((it.data(Qt.UserRole), it.text()))
        return out

    def _spectra(self, name):
        return self.state.spectra_for(name, self.channel.currentData(), self.spec.text() or "1",
                                      self.sel_by.currentData())

    def _fit_for(self, name, s):
        st = self.state
        key = (name, self.channel.currentData())
        if st.fit_single and st.fit_single[0] == key and st.fit_single[1].meta.get("spectrum #") == s.index:
            return st.fit_single[1]
        b = st.fit_batch.get(key)
        if b:
            for r in b["results"]:
                if r.meta.get("spectrum #") == s.index and len(r.freq) == len(s.freq):
                    return r
        return None

    def _ts(self, name, text_key="half cycle"):
        ef = self.state.files[name]
        try:
            ts = eio.time_series(ef)
        except Exception:  # noqa: BLE001
            return None
        txt = (self.cycles.text() or "all").strip()
        if txt.lower() != "all":
            key = next((k for k in ("half cycle", "cycle number", "z cycle") if k in ts), None)
            if key:
                try:
                    keep = eio.parse_selection(txt, ts[key].unique().tolist())
                    ts = ts[ts[key].isin(keep)].reset_index(drop=True)
                except ValueError:
                    pass
        return ts

    def _units_consistent(self, names):
        areas = [self.state.areas.get(n) for n in names]
        if all(areas):
            return "area"
        if not any(areas):
            return "none"
        return "mixed"

    # ------------------------------------------------------------------ DRT
    def compute_drts(self):
        files = self.chosen()
        if not files:
            return
        try:
            kw = self.win.drt_page._kw()
        except ValueError as e:
            QMessageBox.warning(self, "λ", str(e))
            return
        jobs = [(n, s) for n, _ in files for s in self._spectra(n)]
        if not jobs:
            return
        self.btn_drt.setEnabled(False)
        self.prog.setRange(0, len(jobs))
        self.prog.show()

        def work(progress=None):
            out = {}
            for i, (n, s) in enumerate(jobs, 1):
                out[(n, self.channel.currentData(), s.index)] = compute_drt(s.freq, s.Z, **kw)
                if progress:
                    progress(i, len(jobs))
            return out

        def done(res):
            self._drt.update(res)
            self.prog.hide()
            self.btn_drt.setEnabled(True)
            self.status(f"Computed {len(res)} DRTs for comparison")
            self.redraw()

        def fail(m):
            self.prog.hide()
            self.btn_drt.setEnabled(True)
            QMessageBox.warning(self, "DRT failed", m.split("\n\n")[0])
        run_task(Task(work, with_progress=True), done, fail, lambda i, n: self.prog.setValue(i))

    # ------------------------------------------------------------------ drawing / data
    def _collect(self):
        """[(label, colour, linestyle, kind-specific data dict)]"""
        files = self.chosen()
        kind = self.kind.currentData()
        out = []
        for fi, (name, lab) in enumerate(files):
            col = SERIES[fi % len(SERIES)]
            if kind in ("nyqZ", "nyqY", "bode", "drt"):
                for si, s in enumerate(self._spectra(name)):
                    tag = f"{lab} #{s.index}"
                    ls = LS[si % len(LS)]
                    item = {"file": name, "spectrum #": s.index, "freq": s.freq, "Z": s.Z,
                            "fit": self._fit_for(name, s) if self.sw_fit.isChecked() else None,
                            "drt": self._drt.get((name, self.channel.currentData(), s.index))}
                    out.append((tag, col, ls, item))
            else:
                ts = self._ts(name)
                if ts is None or "I_mA" not in ts:
                    continue
                out.append((lab, col, "-", {"file": name, "ts": ts}))
        return out

    def redraw(self):
        kind = self.kind.currentData()
        curves = self._collect()
        names = [n for n, _ in self.chosen()]
        if not names:
            self.plot.placeholder("Tick two or more files in the panel on the right")
            self.info.setText("Tick the files to compare in the panel on the right.")
            return
        uc = self._units_consistent(names)
        note = {"mixed": "⚠ Some files have an electrode area and some do not: impedances are not on the same "
                         "scale (Ω vs Ω·cm²). Set the area for all or none of them.",
                "area": "Impedances area-normalised (Ω·cm²) with each file's own electrode area.",
                "none": ""}[uc]
        if kind in ("EQ", "dqdv", "cycles"):
            ms = [self.state.masses.get(n) for n in names]
            note = ("⚠ An active mass is set for some files but not others: capacities mix mA h and mA h g⁻¹. "
                    "Set the mass (Cycling tab) for all or none of them." if any(ms) and not all(ms) else "")
        self.info.setText(f"{len(names)} file(s) · {len(curves)} curve(s)" + (" · " + note if note else ""))
        if not curves:
            self.plot.placeholder("Nothing to show for this selection (check channel / spectra / data type)")
            return
        if kind in ("nyqZ", "nyqY"):
            ax = self.plot.new()
            for lab, c, ls, it in curves:
                Z = it["Z"] if kind == "nyqZ" else eio.admittance(it["Z"])
                x, y = (Z.real, -Z.imag) if kind == "nyqZ" else (Z.real, Z.imag)
                ax.plot(x, y, marker="o", ms=3.5, lw=1.2, color=c, ls=ls, label=lab)
                if it["fit"] is not None and kind == "nyqZ":
                    ff = np.logspace(np.log10(it["freq"].min()), np.log10(it["freq"].max()), 300)
                    Zs = Circuit(it["fit"].circuit).impedance(it["fit"].values, ff)
                    ax.plot(Zs.real, -Zs.imag, "--", lw=1.6, color=c, alpha=0.9)
            ax.set_xlabel("Z′ (Ω)" if kind == "nyqZ" else "Y′ (S)")
            ax.set_ylabel("−Z″ (Ω)" if kind == "nyqZ" else "Y″ (S)")
            if self.sw_eq.isChecked():
                ax.set_aspect("equal", adjustable="datalim")
            ax.legend(fontsize=8)
        elif kind == "bode":
            a1, a2 = self.plot.new(2, 1, sharex=True)
            for lab, c, ls, it in curves:
                a1.loglog(it["freq"], np.abs(it["Z"]), marker="o", ms=3, lw=1.2, color=c, ls=ls, label=lab)
                a2.semilogx(it["freq"], -np.degrees(np.angle(it["Z"])), marker="o", ms=3, lw=1.2, color=c, ls=ls)
            a1.set_ylabel("|Z| (Ω)")
            a2.set_ylabel("−phase (°)")
            a2.set_xlabel("f (Hz)")
            a1.legend(fontsize=8)
        elif kind == "drt":
            ax = self.plot.new()
            missing = 0
            for lab, c, ls, it in curves:
                r = it["drt"]
                if r is None:
                    missing += 1
                    continue
                ax.plot(r.tau_fine, r.gamma_fine, lw=1.6, color=c, ls=ls, label=lab)
            ax.set_xscale("log")
            ax.set_xlabel("τ (s)")
            ax.set_ylabel("γ (Ω)")
            if missing == len(curves):
                ax.text(0.5, 0.5, "Click “Compute DRTs”", transform=ax.transAxes, ha="center", color="#AEAEB2")
            else:
                ax.legend(fontsize=8)
                ax.set_ylim(bottom=0)
        else:
            cp = self.win.cycling_page
            if kind == "EQ":
                ax = self.plot.new()
                for lab, c, ls, it in curves:
                    ts = it["ts"]
                    m = self.state.masses.get(it["file"])
                    qs = 1000.0 / m if m else 1.0
                    if "Q_half_mAh" not in ts:
                        continue
                    for j, (h, g) in enumerate(ts.groupby(ts["half cycle"]) if "half cycle" in ts else [(0, ts)]):
                        g = g[~g["is_eis"]]
                        ax.plot(g["Q_half_mAh"] * qs, g["E_WE_V"], lw=1.2, color=c, ls="-",
                                label=lab if j == 0 else None)
                ax.set_xlabel("Q (mA h g⁻¹)" if all(self.state.masses.get(n) for n in names) else "Q (mA h, or mA h g⁻¹ where a mass is set)")
                ax.set_ylabel("E WE (V)")
                ax.legend(fontsize=8)
            elif kind == "dqdv":
                ax = self.plot.new()
                for lab, c, ls, it in curves:
                    t = dqdv(it["ts"], "E_WE_V", cp.dv.value() / 1000.0, cp.win.value(), cp.poly.value(),
                             mass_mg=self.state.masses.get(it["file"]))
                    for j, (stp, g) in enumerate(t.groupby("step")):
                        ax.plot(g["E (V)"], g["dQdV"], lw=1.1, color=c, label=lab if j == 0 else None)
                ax.axhline(0, color="#AEAEB2", lw=0.8)
                ax.set_xlabel("E WE (V)")
                ax.set_ylabel("dQ/dV")
                ax.legend(fontsize=8)
            else:
                a1, a2 = self.plot.new(2, 1, sharex=True)
                for lab, c, ls, it in curves:
                    df = cycle_summary(it["ts"], cp.first.currentData() or 1, "E_WE_V",
                                       self.state.masses.get(it["file"]))
                    if df.empty:
                        continue
                    qout = [k for k in df.columns if k.startswith("Q_out")][0]
                    a1.plot(df["cycle"], df[qout], "o-", ms=4, color=c, label=f"{lab} ({qout[qout.index('(') + 1:-1]})")
                    a2.plot(df["cycle"], df["CE (%)"], "o-", ms=4, color=c)
                a1.set_ylabel("Q out")
                a1.legend(fontsize=8)
                a2.set_ylabel("CE (%)")
                a2.set_xlabel("cycle")
        self.plot.setTitle(dict(KINDS)[kind].split(" (")[0])
        self.plot.draw()

    def _frames(self):
        kind = self.kind.currentData()
        rows = []
        cp = self.win.cycling_page
        for lab, c, ls, it in self._collect():
            if kind in ("nyqZ", "nyqY", "bode"):
                Z = it["Z"]
                d = pd.DataFrame({"label": lab, "file": it["file"], "spectrum #": it["spectrum #"], "freq (Hz)": it["freq"]})
                if kind == "nyqY":
                    Y = eio.admittance(Z)
                    d["Y' (S)"], d["Y'' (S)"] = Y.real, Y.imag
                else:
                    d["Z' (Ohm)"], d["-Z'' (Ohm)"] = Z.real, -Z.imag
                    d["|Z| (Ohm)"], d["-phase (deg)"] = np.abs(Z), -np.degrees(np.angle(Z))
                rows.append(d)
            elif kind == "drt" and it["drt"] is not None:
                r = it["drt"]
                rows.append(pd.DataFrame({"label": lab, "file": it["file"], "spectrum #": it["spectrum #"],
                                          "tau (s)": r.tau_fine, "gamma (Ohm)": r.gamma_fine}))
            elif kind == "EQ" and "Q_half_mAh" in it["ts"]:
                ts = it["ts"]
                m = self.state.masses.get(it["file"])
                d = pd.DataFrame({"label": lab, "file": it["file"],
                                  "half cycle": ts["half cycle"] if "half cycle" in ts else 0,
                                  "Q (mA h g-1)" if m else "Q (mA h)": ts["Q_half_mAh"] * (1000.0 / m if m else 1.0),
                                  "E WE (V)": ts["E_WE_V"]})
                rows.append(d)
            elif kind == "dqdv":
                t = dqdv(it["ts"], "E_WE_V", cp.dv.value() / 1000.0, cp.win.value(), cp.poly.value(),
                         mass_mg=self.state.masses.get(it["file"]))
                t.insert(0, "label", lab)
                rows.append(t)
            elif kind == "cycles":
                df = cycle_summary(it["ts"], cp.first.currentData() or 1, "E_WE_V", self.state.masses.get(it["file"]))
                df.insert(0, "label", lab)
                rows.append(df)
        return {dict(KINDS)[kind].split(" (")[0]: pd.concat(rows, ignore_index=True)} if rows else {}

    def _info(self):
        d = {"compared files": "; ".join(f"{lab} = {n}" for n, lab in self.chosen()),
             "plot": self.kind.currentText(), "channel": self.channel.currentText(),
             "spectra per file": f"{self.spec.text()} ({self.sel_by.currentText()})",
             "areas (cm2)": "; ".join(f"{n}: {self.state.areas.get(n, 'none')}" for n, _ in self.chosen()),
             "masses (mg)": "; ".join(f"{n}: {self.state.masses.get(n, 'none')}" for n, _ in self.chosen())}
        return d

    def settings(self):
        return {"checked": [n for n, _ in self.chosen()],
                "labels": {self.files.item(i).data(Qt.UserRole): self.files.item(i).text() for i in range(self.files.count())},
                "kind": self.kind.currentIndex(), "channel": self.channel.currentIndex(), "spec": self.spec.text(),
                "sel_by": self.sel_by.currentIndex(), "cycles": self.cycles.text()}

    def apply_settings(self, s):
        self.files.blockSignals(True)
        for i in range(self.files.count()):
            it = self.files.item(i)
            n = it.data(Qt.UserRole)
            it.setText(s.get("labels", {}).get(n, it.text()))
            it.setCheckState(Qt.Checked if n in s.get("checked", []) else Qt.Unchecked)
        self.files.blockSignals(False)
        for w, k in ((self.kind, "kind"), (self.channel, "channel"), (self.sel_by, "sel_by")):
            w.setCurrentIndex(s.get(k, 0))
        self.spec.setText(s.get("spec", "1"))
        self.cycles.setText(s.get("cycles", "all"))
        self.redraw()

    def refresh_theme(self):
        self.redraw()
