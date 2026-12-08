"""Compare page: overlay several files (cells, temperatures, electrolytes)."""
from __future__ import annotations

import os

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar

from .. import io as eio
from ..analysis import cycle_summary, dqdv
from ..circuits import Circuit, area_unit
from ..compare import (circuits_of, drt_common, drt_peak_table, drt_summary_table, fit_files,
                       fit_param_table)
from . import units
from .state import Task, run_task
from .theme import SERIES
from .common import Page
from .widgets import PlotCard, Switch, button, label, primary_button

KINDS = [("nyqZ", "Nyquist impedance"), ("nyqY", "Nyquist admittance"), ("bode", "Bode impedance"),
         ("drt", "DRT (uses the DRT tab settings)"), ("drtpk", "DRT peaks: τ and R of each process"),
         ("fitpar", "Circuit-fit parameters"), ("EQ", "Voltage vs capacity (per half cycle)"),
         ("dqdv", "dQ/dV (uses the Cycling tab settings)"), ("cycles", "Cycle summary: capacity & CE")]
LS = ["-", "--", "-.", ":"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]
IMPEDANCE_KINDS = ("nyqZ", "nyqY", "bode", "drt", "drtpk", "fitpar")


def short_labels(labels):
    """Drop the text shared by all labels (whole '_'/'-'/' ' separated tokens at
    the start and end), e.g. 'Cell_A_25C_C05' and 'Cell_B_25C_C05' -> 'A', 'B'."""
    import re
    labels = list(labels)
    uniq = list(dict.fromkeys(labels))
    if len(uniq) < 2:
        return labels
    toks = [re.split(r"([_\- ])", u) for u in uniq]
    pre = 0
    while all(len(t) > pre + 1 for t in toks) and len({t[pre] for t in toks}) == 1 \
            and len({t[pre + 1] for t in toks}) == 1:
        pre += 2
    suf = 0
    while all(len(t) - pre > suf + 2 for t in toks) and len({t[-1 - suf] for t in toks}) == 1 \
            and len({t[-2 - suf] for t in toks}) == 1:
        suf += 2
    short = {u: "".join(t[pre:len(t) - suf]) or u for u, t in zip(uniq, toks)}
    if len(set(short.values())) < len(uniq):
        return labels
    return [short[x] for x in labels]


def _same(a, b):
    """True if two spectra hold the same points (same filter, area, file)."""
    return a is not None and b is not None and len(a) == len(b) and np.allclose(a, b, rtol=1e-9, atol=0)


class ComparePage(Page):
    def __init__(self, state, status, win):
        super().__init__(state)
        self.status = status
        self.win = win
        self._drt = {}      # (file, channel, spectrum #) -> DRTResult computed here
        self._fits = {}     # (file, channel, spectrum #) -> FitResult computed here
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
        self.inspector.addWidget(label("Every file you open stays loaded and appears here. Double-click a name "
                                       "to change its legend label.", "tertiary", wrap=True))
        b_add = button("Add Files…", "ph.plus")
        b_add.clicked.connect(self.win.open_files)
        self.inspector.addWidget(b_add)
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
        self.sel_by.addItem("among charge spectra (I > 0)", "charge")
        self.sel_by.addItem("among discharge spectra (I < 0)", "discharge")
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
        self.sw_logy = Switch("Log y-axes (fit parameters)", False)
        self.inspector.addWidget(self.sw_logy)
        self.sw_peaks = Switch("Mark DRT peaks", True)
        self.inspector.addWidget(self.sw_peaks)
        self.sw_common = Switch("DRT: one common λ for all compared spectra", True)
        self.sw_common.setToolTip("λ is chosen automatically for every compared spectrum and the median is applied to "
                                  "all of them, so differences between files are not caused by different regularisation.")
        self.inspector.addWidget(self.sw_common)
        self.begin_actions()
        self.btn_drt = primary_button("Compute DRTs", "ph.play")
        self.btn_drt.clicked.connect(self.compute_drts)
        self.inspector.addWidget(self.btn_drt)
        self.btn_fit = primary_button("Fit Compared Spectra", "ph.play")
        self.btn_fit.setToolTip("Fits every compared spectrum with the circuit, initial values, bounds and options "
                                "currently set in the Circuit Fit tab. Each file starts from those initial values.")
        self.btn_fit.clicked.connect(self.fit_compared)
        self.inspector.addWidget(self.btn_fit)
        self.src_note = label("", "tertiary", wrap=True)
        self.inspector.addWidget(self.src_note)
        self.prog = QProgressBar()
        self.prog.setTextVisible(False)
        self.prog.hide()
        self.inspector.addWidget(self.prog)
        self.finish_inspector()

        for w in (self.kind, self.channel, self.sel_by):
            w.currentIndexChanged.connect(self.redraw)
        for w in (self.spec, self.cycles):
            w.editingFinished.connect(self.redraw)
        for w in (self.sw_fit, self.sw_eq, self.sw_logy, self.sw_peaks):
            w.toggled.connect(self.redraw)
        self.kind.currentIndexChanged.connect(self._controls)
        self._controls()
        state.filesChanged.connect(self.on_files)

    def _controls(self):
        k = self.kind.currentData()
        imp = k in IMPEDANCE_KINDS
        for w in (self.channel, self.spec, self.sel_by):
            w.setEnabled(imp)
        self.cycles.setEnabled(not imp)
        self.btn_drt.setVisible(k in ("drt", "drtpk"))
        self.sw_common.setVisible(k in ("drt", "drtpk"))
        self.sw_peaks.setVisible(k == "drt")
        self.btn_fit.setVisible(k in ("nyqZ", "bode", "fitpar"))
        self.sw_fit.setVisible(k in ("nyqZ", "bode"))
        self.sw_eq.setVisible(k == "nyqZ")
        self.sw_logy.setVisible(k == "fitpar")
        self.src_note.setText({"drt": "Uses DRTs computed here; otherwise those from the DRT tab (same spectrum, "
                                      "filter and area).",
                               "drtpk": "Peaks of the DRTs below. Peaks at similar τ in different files get the same "
                                        "process number (tracking settings of the DRT tab).",
                               "fitpar": "Uses fits computed here; otherwise those from the Circuit Fit tab. Only fits "
                                         "of the same circuit are compared.",
                               "nyqZ": "Fits: computed here, or from the Circuit Fit tab.",
                               "bode": "Fits: computed here, or from the Circuit Fit tab."}.get(k, ""))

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
            it.setCheckState(prev[0] if prev else Qt.Checked)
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
        """Fit of this spectrum: computed here first, else from the Circuit Fit tab
        (only if it was made on exactly these points)."""
        st = self.state
        ch = self.channel.currentData()
        r = self._fits.get((name, ch, s.index))
        if r is not None and _same(r.Z, s.Z):
            return r
        key = (name, ch)
        if st.fit_single and st.fit_single[0] == key and st.fit_single[1].meta.get("spectrum #") == s.index \
                and _same(st.fit_single[1].Z, s.Z):
            return st.fit_single[1]
        b = st.fit_batch.get(key)
        if b:
            for r in b["results"]:
                if r.meta.get("spectrum #") == s.index and _same(r.Z, s.Z):
                    return r
        return None

    def _drt_for(self, name, s):
        """DRT of this spectrum: computed here first, else from the DRT tab."""
        st = self.state
        ch = self.channel.currentData()
        r = self._drt.get((name, ch, s.index))
        if r is not None and _same(r.Z, s.Z):
            return r
        key = (name, ch)
        if st.drt_single and st.drt_single[0] == key and st.drt_single[1] == s.index and _same(st.drt_single[2].Z, s.Z):
            return st.drt_single[2]
        b = st.drt_batch.get(key)
        if b:
            for sb, r in zip(b["spectra"], b["results"]):
                if sb.index == s.index and _same(r.Z, s.Z):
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
        self.prog.setRange(0, 2 * len(jobs) if self.sw_common.isChecked() and isinstance(kw["lam"], str) else len(jobs))
        self.prog.show()

        ch = self.channel.currentData()
        common = self.sw_common.isChecked()

        def work(progress=None):
            kw2 = dict(kw)
            lam = kw2.pop("lam")
            res, _ = drt_common([sp for _, sp in jobs], lam=lam, common_lambda=common, progress=progress, **kw2)
            return {(n, ch, sp.index): r for (n, sp), r in zip(jobs, res)}

        def done(res):
            self._drt.update(res)
            self.prog.hide()
            self.btn_drt.setEnabled(True)
            lams = {round(float(r.lam), 12) for r in res.values()}
            self.status(f"Computed {len(res)} DRTs for comparison"
                        + (f" with one common λ = {next(iter(lams)):.3g}" if len(lams) == 1 else ""))
            self.redraw()

        def fail(m):
            self.prog.hide()
            self.btn_drt.setEnabled(True)
            QMessageBox.warning(self, "DRT failed", m.split("\n\n")[0])
        run_task(Task(work, with_progress=True), done, fail, lambda i, n: self.prog.setValue(i))

    # ------------------------------------------------------------------ circuit fits
    def fit_compared(self):
        files = self.chosen()
        fp = self.win.fit_page
        if not files or fp.circ is None:
            if fp.circ is None:
                QMessageBox.information(self, "No circuit", "Enter a valid circuit in the Circuit Fit tab first.")
            return
        try:
            p0, lo, hi, fx = fp.read_params()
        except ValueError as e:
            QMessageBox.warning(self, "Parameters", str(e))
            return
        groups = [(n, self._spectra(n)) for n, _ in files]
        n_tot = sum(len(g) for _, g in groups)
        if not n_tot:
            return
        ch = self.channel.currentData()
        circ, w, nn, prop = fp.circ.text, fp.weighting.currentData(), fp.nnorm.currentData(), fp.sw_seed.isChecked()
        self.btn_fit.setEnabled(False)
        self.prog.setRange(0, n_tot)
        self.prog.show()

        def work(progress=None):
            return fit_files(circ, groups, p0, lo, hi, fx, w, nn, prop, progress)

        def done(res):
            for (n, idx), r in res.items():
                r.meta = dict(r.meta, **{"spectrum #": idx})
                self._fits[(n, ch, idx)] = r
            self.prog.hide()
            self.btn_fit.setEnabled(True)
            bad = sum(1 for r in res.values() if r.at_bound or not r.success)
            self.status(f"Fitted {len(res)} spectra with {circ}" + (f" · {bad} with problems (at bound / not converged)"
                                                                     if bad else ""))
            self.redraw()

        def fail(m):
            self.prog.hide()
            self.btn_fit.setEnabled(True)
            QMessageBox.warning(self, "Fit failed", m.split("\n\n")[0])
        run_task(Task(work, with_progress=True), done, fail, lambda i, n: self.prog.setValue(i))

    def _fit_entries(self, curves):
        return [(lab, it["file"], it["spectrum #"], it["fit"]) for lab, c, ls, it in curves if it["fit"] is not None]

    def _drt_entries(self, curves):
        return [(lab, it["file"], it["spectrum #"], it["drt"]) for lab, c, ls, it in curves if it["drt"] is not None]

    def _peak_table(self, curves):
        dp = self.win.drt_page
        return drt_peak_table(self._drt_entries(curves), prominence=dp.prom.value(), max_jump_decades=dp.jump.value(),
                              min_area_frac=dp.min_area.value() / 100.0)

    def _fit_table(self, curves):
        ent = self._fit_entries(curves)
        if not ent:
            return pd.DataFrame(), {}
        circs = circuits_of(ent)
        fp = self.win.fit_page
        pick = fp.circ.text if fp.circ is not None and fp.circ.text in circs else next(iter(circs))
        return fit_param_table(ent, pick), circs

    # ------------------------------------------------------------------ drawing / data
    def _collect(self):
        """[(label, colour, linestyle, kind-specific data dict)]"""
        files = self.chosen()
        kind = self.kind.currentData()
        out = []
        shorts = short_labels([lab for _, lab in files])
        for fi, ((name, _full), lab) in enumerate(zip(files, shorts)):
            col = SERIES[fi % len(SERIES)]
            if kind in IMPEDANCE_KINDS:
                for si, s in enumerate(self._spectra(name)):
                    tag = f"{lab} #{s.index}"
                    ls = LS[si % len(LS)]
                    item = {"file": name, "spectrum #": s.index, "freq": s.freq, "Z": s.Z,
                            "fit": self._fit_for(name, s), "drt": self._drt_for(name, s),
                            "colour_index": fi, "spec_index": si}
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
            n_loaded = self.files.count()
            msg = ("Open two or more files (Add Files…, File ▸ Open or drag-and-drop): every opened file stays loaded "
                   "and appears in the list on the right." if n_loaded < 2 else
                   "Tick the files to compare in the list on the right.")
            self.plot.placeholder(msg)
            self.info.setText(msg)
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
        if len(names) == 1:
            note = (note + " · " if note else "") + ("Only one file ticked. Open more with Add Files… to compare "
                                                      "files.")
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
                if it["fit"] is not None and kind == "nyqZ" and self.sw_fit.isChecked():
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
                if it["fit"] is not None and self.sw_fit.isChecked():
                    ff = np.logspace(np.log10(it["freq"].min()), np.log10(it["freq"].max()), 300)
                    Zs = Circuit(it["fit"].circuit).impedance(it["fit"].values, ff)
                    a1.loglog(ff, np.abs(Zs), "--", lw=1.6, color=c, alpha=0.9)
                    a2.semilogx(ff, -np.degrees(np.angle(Zs)), "--", lw=1.6, color=c, alpha=0.9)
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
                ax.plot(r.tau_fine, r.gamma_fine, lw=1.6, color=c, ls=ls, label=f"{lab} (λ {r.lam:.2g})")
                if self.sw_peaks.isChecked():
                    pk = r.peaks(self.win.drt_page.prom.value())
                    if pk:
                        ax.plot([p["tau_peak (s)"] for p in pk], [p["gamma_peak (Ohm)"] for p in pk], "o", ms=6,
                                mfc="white", mec=c, mew=1.6, zorder=5)
            ax.set_xscale("log")
            ax.set_xlabel("τ (s)")
            ax.set_ylabel("γ (Ω)")
            if missing == len(curves):
                ax.text(0.5, 0.5, "Click “Compute DRTs”", transform=ax.transAxes, ha="center", color="#AEAEB2")
            else:
                ax.legend(fontsize=8)
                ax.set_ylim(bottom=0)
                lams = {round(float(it["drt"].lam), 12) for *_, it in curves if it["drt"] is not None}
                extra = f" · {missing} spectra without DRT: click “Compute DRTs”" if missing else ""
                self.info.setText(self.info.text() + (" · one common λ" if len(lams) == 1 else
                                                      " · ⚠ different λ between curves") + extra)
        elif kind == "drtpk":
            pk = self._peak_table(curves)
            if pk.empty:
                self.plot.placeholder("Click “Compute DRTs” (no DRT peaks yet)")
                return
            a1, a2 = self.plot.new(2, 1, sharex=True)
            labs = list(dict.fromkeys(lab for lab, *_ in curves if any(pk["label"] == lab)))
            cols = {lab: c for lab, c, *_ in curves}
            xs = {lab: i for i, lab in enumerate(labs)}
            procs = sorted(pk["process"].unique())
            for j, pr in enumerate(procs):
                g = pk[pk["process"] == pr]
                x = g["label"].map(xs).to_numpy(float) + (j - (len(procs) - 1) / 2) * 0.08
                mk = MARKERS[j % len(MARKERS)]
                a1.plot(x, g["tau_peak (s)"], mk, ms=7, color=SERIES[j % len(SERIES)], label=f"process {pr}")
                a2.plot(x, g["area_approx (Ohm)"], mk, ms=7, color=SERIES[j % len(SERIES)])
            a1.set_yscale("log")
            a1.set_ylabel("τ peak (s)")
            a2.set_ylabel("area ≈ R (Ω)")
            a2.set_xticks(range(len(labs)))
            a2.set_xticklabels(labs, rotation=20, ha="right", fontsize=8)
            for t, lab in zip(a2.get_xticklabels(), labs):
                t.set_color(cols.get(lab, "#888888"))
            a1.legend(fontsize=8, loc="best", framealpha=0.85)
            a1.margins(x=0.15)
            a1.set_title("Peaks at similar τ share a process number", loc="left", fontsize=8.5)
            dp = self.win.drt_page
            self.info.setText(self.info.text() + f" · peaks below {dp.min_area.value():g} % of each spectrum's R_pol or "
                              f"{dp.prom.value():g} × max γ prominence are not listed (DRT tab settings)")
        elif kind == "fitpar":
            t, circs = self._fit_table(curves)
            if t.empty:
                self.plot.placeholder("No fits yet for these spectra: click “Fit Compared Spectra” "
                                      "(uses the circuit of the Circuit Fit tab)")
                return
            circ = t["circuit"].iloc[0]
            c = Circuit(circ)
            names = [n for n, fx in zip(c.param_names, [t[n + " fixed"].all() for n in c.param_names]) if not fx]
            panels = names + ["NRMSE (%)"]
            ncol = 2 if len(panels) <= 6 else 3
            nrow = int(np.ceil(len(panels) / ncol))
            axs = np.atleast_1d(self.plot.new(nrow, ncol, sharex=True)).ravel()
            tags = list(t["label"])
            x = np.arange(len(t))
            cols = {lab: col for lab, col, *_ in curves}
            colours = [cols.get(lab, "#888888") for lab in t["label"]]
            area = self._units_consistent([n for n, _ in self.chosen()]) == "area"
            units_ = {p.name: (area_unit(p.unit) if area else p.unit) for p in c.params}
            for ax, pn in zip(axs, panels):
                y = t[pn].to_numpy(float)
                e = t[pn + " stderr"].to_numpy(float) if pn != "NRMSE (%)" else np.zeros(len(t))
                atb = t["at bound"].str.split(", ").apply(lambda L, pn=pn: pn in L).to_numpy()
                for xi, yi, ei, col, ab in zip(x, y, e, colours, atb):
                    ax.errorbar(xi, yi, yerr=ei if np.isfinite(ei) else None, fmt="o", ms=6, capsize=3,
                                color=col, mfc="white" if ab else col, mew=1.6)
                u = units_.get(pn, "")
                ax.set_title(pn + (f" ({u})" if u and u != "-" else ""), loc="left", fontsize=9)
                if self.sw_logy.isChecked() and pn != "NRMSE (%)" and np.all(y > 0):
                    ax.set_yscale("log")
                else:
                    ax.ticklabel_format(axis="y", useOffset=False)
            for ax in axs[len(panels):]:
                ax.set_visible(False)
            for ax in axs[max(len(panels) - ncol, 0):len(panels)]:
                ax.set_xticks(x)
                ax.set_xticklabels(tags, rotation=30, ha="right", fontsize=7.5)
            other = {k: v for k, v in circs.items() if k != circ}
            self.info.setText(self.info.text() + f" · circuit {circ}" + (
                " · open markers = parameter at a bound (no error bar)") + (
                f" · ⚠ {sum(other.values())} fit(s) with another circuit not shown" if other else ""))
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
            elif kind in ("drtpk", "fitpar"):
                break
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
        curves = self._collect() if kind in ("drt", "drtpk", "fitpar", "nyqZ", "bode") else []
        out = {dict(KINDS)[kind].split(" (")[0].split(":")[0]: pd.concat(rows, ignore_index=True)} if rows else {}
        if kind in ("drt", "drtpk"):
            ent = self._drt_entries(curves)
            if ent:
                out["DRT peaks"] = self._peak_table(curves)
                out["DRT summary"] = drt_summary_table(ent)
        if kind in ("fitpar", "nyqZ", "bode"):
            t, _ = self._fit_table(curves)
            if len(t):
                out["Fit parameters"] = t
        return out

    def _info(self):
        d = {"compared files": "; ".join(f"{lab} = {n}" for n, lab in self.chosen()),
             "plot": self.kind.currentText(), "channel": self.channel.currentText(),
             "spectra per file": f"{self.spec.text()} ({self.sel_by.currentText()})",
             "areas (cm2)": "; ".join(f"{n}: {self.state.areas.get(n, 'none')}" for n, _ in self.chosen()),
             "masses (mg)": "; ".join(f"{n}: {self.state.masses.get(n, 'none')}" for n, _ in self.chosen())}
        if self.kind.currentData() in ("drt", "drtpk"):
            d["DRT settings"] = str(self.win.drt_page._info())
            d["DRT lambda"] = "one common lambda (median of automatic choices over all compared spectra)" \
                if self.sw_common.isChecked() else "chosen per spectrum"
        if self.kind.currentData() in ("fitpar", "nyqZ", "bode"):
            fp = self.win.fit_page
            d["fit weighting"] = fp.weighting.currentText()
            d["NRMSE normalisation"] = fp.nnorm.currentText()
        return d

    def settings(self):
        return {"checked": [n for n, _ in self.chosen()],
                "labels": {self.files.item(i).data(Qt.UserRole): self.files.item(i).text() for i in range(self.files.count())},
                "kind": self.kind.currentData(), "channel": self.channel.currentIndex(), "spec": self.spec.text(),
                "sel_by": self.sel_by.currentData(), "cycles": self.cycles.text(),
                "common_lambda": self.sw_common.isChecked(), "logy": self.sw_logy.isChecked(),
                "peaks": self.sw_peaks.isChecked()}

    def apply_settings(self, s):
        self.files.blockSignals(True)
        for i in range(self.files.count()):
            it = self.files.item(i)
            n = it.data(Qt.UserRole)
            it.setText(s.get("labels", {}).get(n, it.text()))
            it.setCheckState(Qt.Checked if n in s.get("checked", []) else Qt.Unchecked)
        self.files.blockSignals(False)
        k = s.get("kind", "nyqZ")
        if isinstance(k, int):       # projects saved by v0.2 stored the index of the old list
            old = ["nyqZ", "nyqY", "bode", "drt", "EQ", "dqdv", "cycles"]
            k = old[k] if 0 <= k < len(old) else "nyqZ"
        self.kind.setCurrentIndex(max(self.kind.findData(k), 0))
        self.channel.setCurrentIndex(s.get("channel", 0))
        sb = s.get("sel_by", "index")
        if isinstance(sb, int):      # projects saved by v0.2.x stored the index of the old list
            old = ["index", "cycle number", "half cycle", "z cycle"]
            sb = old[sb] if 0 <= sb < len(old) else "index"
        self.sel_by.setCurrentIndex(max(self.sel_by.findData(sb), 0))
        self.spec.setText(s.get("spec", "1"))
        self.cycles.setText(s.get("cycles", "all"))
        self.sw_common.setChecked(s.get("common_lambda", True))
        self.sw_logy.setChecked(s.get("logy", False))
        self.sw_peaks.setChecked(s.get("peaks", True))
        self._controls()
        self.redraw()

    def refresh_theme(self):
        self.redraw()
