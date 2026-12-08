"""DRT page."""
from __future__ import annotations

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QHeaderView, QLineEdit,
                               QMessageBox, QProgressBar, QSplitter, QTableView)

from ..drt import compute_drt, compute_drt_batch
from .units import write_excel
from .common import Page, add_colorbar, fmt, spectrum_colors
from ..results import add_step_column, describe, merge_drt_batch, step_name
from .state import META_LABELS, Task, meta_value, run_task
from .widgets import (Card, MetricTile, PandasModel, PlotCard, SegmentedControl, Switch, button, label,
                      primary_button)

RULES = [("mgcv", "Modified GCV (default)"), ("rgcv", "Robust GCV"), ("gcv", "GCV"), ("lcurve", "L-curve corner")]


class DRTPage(Page):
    def __init__(self, state, status):
        super().__init__(state, ["Spectrum", "Overlay", "Map", "Trends", "Peak Tracking"])
        self.status = status
        st = self.state

        # ============ view 0: single spectrum
        v0 = self.view_page()
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        self.t_lam = MetricTile("λ")
        self.t_rinf = MetricTile("R∞ (Ω)")
        self.t_rpol = MetricTile("R_pol = ∫γ d ln τ (Ω)")
        self.t_L = MetricTile("L (H)")
        self.t_nrmse = MetricTile("NRMSE of DRT fit")
        for t in (self.t_lam, self.t_rinf, self.t_rpol, self.t_L, self.t_nrmse):
            tiles.addWidget(t)
        v0.addLayout(tiles)
        top = QSplitter(Qt.Horizontal)
        top.setHandleWidth(12)
        self.gamma = PlotCard("Distribution of relaxation times")
        self.recon = PlotCard("Nyquist reconstruction")
        top.addWidget(self.gamma)
        top.addWidget(self.recon)
        top.setSizes([620, 440])
        bottom = QSplitter(Qt.Horizontal)
        bottom.setHandleWidth(12)
        self.crit = PlotCard("λ-selection criterion", min_height=170)
        self.peak_card = Card("Peaks")
        self.peak_table = QTableView()
        self.peak_model = PandasModel()
        self.peak_table.setModel(self.peak_model)
        self.peak_table.verticalHeader().setVisible(False)
        self.peak_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.peak_table.setAlternatingRowColors(True)
        self.peak_card.vbox.addWidget(self.peak_table)
        self.peak_card.vbox.addWidget(label("area_approx integrates γ between the neighbouring minima; "
                                            "unreliable for overlapping peaks.", "tertiary", wrap=True))
        bottom.addWidget(self.crit)
        bottom.addWidget(self.peak_card)
        bottom.setSizes([520, 540])
        vs = QSplitter(Qt.Vertical)
        vs.setHandleWidth(12)
        vs.addWidget(top)
        vs.addWidget(bottom)
        vs.setSizes([560, 250])
        v0.addWidget(vs, 1)

        # ============ view 1-3
        self.batch_info = {}
        v1 = self.view_page()
        self.info1 = label("", "secondary")
        v1.addWidget(self.info1)
        self.overlay = PlotCard("DRT overlay", min_height=420)
        v1.addWidget(self.overlay, 1)
        v2 = self.view_page()
        self.info2 = label("", "secondary")
        v2.addWidget(self.info2)
        self.map = PlotCard("DRT map", min_height=420)
        v2.addWidget(self.map, 1)
        v3 = self.view_page()
        self.trends = PlotCard("DRT trends", min_height=420)
        v3.addWidget(self.trends, 1)
        v4 = self.view_page()
        tsp = QSplitter(Qt.Vertical)
        tsp.setHandleWidth(12)
        self.track_plot = PlotCard("DRT peak tracking", min_height=380)
        tsp.addWidget(self.track_plot)
        tc = Card("Tracked peaks")
        self.track_model = PandasModel()
        tt = QTableView()
        tt.setModel(self.track_model)
        tt.setAlternatingRowColors(True)
        tt.verticalHeader().setVisible(False)
        tt.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        tc.vbox.addWidget(tt)
        tsp.addWidget(tc)
        tsp.setSizes([520, 220])
        v4.addWidget(tsp, 1)

        # ============ inspector
        self.section("Regularisation")
        self.lam_mode = SegmentedControl(["Automatic", "Manual"])
        self.inspector.addWidget(self.lam_mode)
        self.rule = QComboBox()
        for k, t in RULES:
            self.rule.addItem(t, k)
        self.rule.setToolTip("GCV tends to under-regularise (spurious peaks); the L-curve can have two corners and "
                             "jump between them. See Help ▸ Methods.")
        self.inspector.addWidget(self.rule)
        self.lam_edit = QLineEdit("1e-3")
        self.lam_edit.setPlaceholderText("λ, e.g. 1e-3")
        self.lam_edit.hide()
        self.inspector.addWidget(self.lam_edit)
        self.sw_common = Switch("Batch: one common λ (median)", True)
        self.sw_common.setToolTip("λ is chosen automatically for each spectrum and the median is applied to all, "
                                  "so DEIS trends are not distorted by changing regularisation.")
        self.inspector.addWidget(self.sw_common)
        self.lam_mode.currentChanged.connect(self._mode)

        self.section("Model")
        self.inspector.addWidget(label("Penalty derivative order", "secondary"))
        self.order = SegmentedControl(["1st", "2nd"])
        self.inspector.addWidget(self.order)
        self.inspector.addWidget(label("RBF FWHM coefficient", "secondary"))
        self.coeff = QDoubleSpinBox()
        self.coeff.setRange(0.1, 2.0)
        self.coeff.setSingleStep(0.05)
        self.coeff.setValue(0.5)
        self.coeff.setToolTip("Gaussian RBF FWHM = mean Δln τ / coefficient (DRTtools default 0.5)")
        self.inspector.addWidget(self.coeff)
        self.sw_L = Switch("Fit series inductance L")
        self.inspector.addWidget(self.sw_L)
        self.inspector.addWidget(label("Weighting", "secondary"))
        self.weighting = QComboBox()
        self.weighting.addItem("None (as DRTtools)", "none")
        self.weighting.addItem("Modulus (1/|Z|)", "modulus")
        self.inspector.addWidget(self.weighting)

        self.section("Display")
        self.xaxis = SegmentedControl(["τ (s)", "f = 1/2πτ (Hz)"])
        self.inspector.addWidget(self.xaxis)
        self.inspector.addWidget(label("Peak prominence (fraction of max γ)", "secondary"))
        self.prom = QDoubleSpinBox()
        self.prom.setRange(0.0, 1.0)
        self.prom.setSingleStep(0.01)
        self.prom.setValue(0.05)
        self.inspector.addWidget(self.prom)
        self.inspector.addWidget(label("Colour / y-axis variable (batch)", "secondary"))
        self.color_by = QComboBox()
        self.inspector.addWidget(self.color_by)
        self.inspector.addWidget(label("Peak tracking: max. jump between spectra (decades of τ)", "secondary"))
        self.jump = QDoubleSpinBox()
        self.jump.setRange(0.05, 2.0)
        self.jump.setSingleStep(0.05)
        self.jump.setValue(0.35)
        self.inspector.addWidget(self.jump)
        self.inspector.addWidget(label("Peak tracking: ignore peaks smaller than (% of R_pol)", "secondary"))
        self.min_area = QDoubleSpinBox()
        self.min_area.setRange(0.0, 50.0)
        self.min_area.setSingleStep(0.5)
        self.min_area.setValue(3.0)
        self.inspector.addWidget(self.min_area)
        self.jump.valueChanged.connect(self.redraw)
        self.min_area.valueChanged.connect(self.redraw)
        self.xaxis.currentChanged.connect(self.redraw)
        self.prom.valueChanged.connect(self.redraw)
        self.color_by.currentIndexChanged.connect(self.redraw)

        self.section("Run")
        self.btn_one = primary_button("Compute Current Spectrum", "ph.play")
        self.btn_all = button("Compute All Selected", "ph.stack")
        self.btn_one.clicked.connect(self.compute_current)
        self.btn_all.clicked.connect(self.compute_all)
        self.inspector.addWidget(self.btn_one)
        self.inspector.addWidget(self.btn_all)
        self.prog = QProgressBar()
        self.prog.setTextVisible(False)
        self.prog.hide()
        self.inspector.addWidget(self.prog)
        b = button("Export All DRT Results…", "ph.table")
        b.clicked.connect(self.export_all)
        self.inspector.addWidget(b)
        self.finish_inspector()

        for c in (self.gamma, self.recon, self.crit, self.overlay, self.map, self.trends, self.track_plot):
            c.info_provider = self._info
        self.track_plot.data_provider = lambda: ({"Peak tracks": self._tracks()} if len(self._tracks()) else {})
        self.gamma.data_provider = self._frames_single
        self.recon.data_provider = self._frames_single
        self.crit.data_provider = self._frames_single
        self.overlay.data_provider = self._frames_batch
        self.map.data_provider = self._frames_batch
        self.trends.data_provider = self._frames_batch

        st.currentChanged.connect(self.draw_single)
        st.spectraChanged.connect(self.on_spectra)

    # ------------------------------------------------------------------
    def settings(self):
        return {"mode": self.lam_mode.currentIndex(), "rule": self.rule.currentIndex(), "lam": self.lam_edit.text(),
                "common": self.sw_common.isChecked(), "order": self.order.currentIndex(), "coeff": self.coeff.value(),
                "induct": self.sw_L.isChecked(), "weighting": self.weighting.currentIndex(),
                "xaxis": self.xaxis.currentIndex(), "prom": self.prom.value(), "jump": self.jump.value(),
                "min_area": self.min_area.value()}

    def apply_settings(self, s):
        self.lam_mode.setCurrentIndex(s.get("mode", 0))
        self.rule.setCurrentIndex(s.get("rule", 0))
        self.lam_edit.setText(s.get("lam", "1e-3"))
        self.sw_common.setChecked(s.get("common", True))
        self.order.setCurrentIndex(s.get("order", 0), emit=False)
        self.coeff.setValue(s.get("coeff", 0.5))
        self.sw_L.setChecked(s.get("induct", False))
        self.weighting.setCurrentIndex(s.get("weighting", 0))
        self.xaxis.setCurrentIndex(s.get("xaxis", 0), emit=False)
        self.prom.setValue(s.get("prom", 0.05))
        self.jump.setValue(s.get("jump", 0.35))
        self.min_area.setValue(s.get("min_area", 3.0))
        self.redraw()

    def _mode(self, i):
        self.rule.setVisible(i == 0)
        self.sw_common.setEnabled(i == 0)
        self.lam_edit.setVisible(i == 1)

    def _kw(self):
        if self.lam_mode.currentIndex() == 0:
            lam = self.rule.currentData()
        else:
            try:
                lam = float(self.lam_edit.text().replace(",", "."))
                if lam < 0:
                    raise ValueError
            except ValueError:
                raise ValueError("Enter a non-negative λ, e.g. 1e-3")
        return dict(lam=lam, order=self.order.currentIndex() + 1, coeff=self.coeff.value(),
                    inductance=self.sw_L.isChecked(), weighting=self.weighting.currentData())

    def _info(self):
        d = self.state.info()
        try:
            d.update({f"DRT {k}": v for k, v in self._kw().items()})
        except ValueError:
            pass
        d["DRT common lambda (batch)"] = self.sw_common.isChecked()
        d["DRT method"] = "Tikhonov, Gaussian RBF, non-negative (DRTtools formulation)"
        return d

    def _x(self, tau):
        return tau if self.xaxis.currentIndex() == 0 else 1 / (2 * np.pi * tau)

    def _xlabel(self):
        return "τ (s)" if self.xaxis.currentIndex() == 0 else "f = 1/(2πτ) (Hz)"

    def _err(self, m):
        self.prog.hide()
        self.btn_one.setEnabled(True)
        self.btn_all.setEnabled(True)
        QMessageBox.warning(self, "DRT failed", m.split("\n\n")[0])

    def compute_current(self):
        s = self.state.current
        if s is None:
            return
        try:
            kw = self._kw()
        except ValueError as e:
            QMessageBox.warning(self, "λ", str(e))
            return
        self.btn_one.setEnabled(False)
        self.status(f"DRT of spectrum #{s.index}…")
        key = self.state.key()

        def done(r):
            r.meta = {"spectrum #": s.index}
            self.state.drt_single = (key, s.index, r)
            self.btn_one.setEnabled(True)
            self.status(f"DRT #{s.index}: λ = {r.lam:.3g} ({r.lam_method}), R_pol = {r.R_pol:.4g} Ω")
            self.view_switch.setCurrentIndex(0)
            self.draw_single()
        run_task(Task(compute_drt, s.freq, s.Z, **kw), done, self._err)

    def compute_all(self):
        sp = self.state.selected
        if not sp:
            return
        try:
            kw = self._kw()
        except ValueError as e:
            QMessageBox.warning(self, "λ", str(e))
            return
        lam = kw.pop("lam")
        self.btn_all.setEnabled(False)
        self.btn_one.setEnabled(False)
        self.prog.setRange(0, 100)
        self.prog.setValue(0)
        self.prog.show()
        key = self.state.key()
        common = self.sw_common.isChecked()

        def prog(i, n):
            self.prog.setValue(int(100 * i / max(n, 1)))
            self.status(f"DRT {i} / {n}…")

        data = self.state.data_settings()

        def done(out):
            res, lams = out
            for s, r in zip(sp, res):
                r.meta = {"spectrum #": s.index}
            new = {"spectra": list(sp), "results": res, "auto_lams": lams,
                   "settings": dict(kw, lam=lam if isinstance(lam, str) else float(lam), common=common), "data": data}
            merged, note = merge_drt_batch(self.state.drt_batch.get(key), new)
            self.state.drt_batch[key] = merged
            self.prog.hide()
            self.btn_all.setEnabled(True)
            self.btn_one.setEnabled(True)
            msg = f"DRT of {len(res)} spectra"
            if lams is not None:
                msg += f" · common λ = {res[0].lam:.3g} (median; per-spectrum range {min(lams):.3g}–{max(lams):.3g})"
            msg += f" · batch now holds {describe(merged['spectra'])}" + (f" · ⚠ {note}" if note else "")
            self.status(msg)
            if note:
                QMessageBox.information(self, "Batch replaced", note[0].upper() + note[1:] + ".")
            self.view_switch.setCurrentIndex(1)
            self.redraw()
        run_task(Task(compute_drt_batch, sp, lam=lam, common_lambda=common, with_progress=True, **kw),
                 done, self._err, prog)

    # ------------------------------------------------------------------
    def on_spectra(self):
        st = self.state
        cur = self.color_by.currentData()
        self.color_by.blockSignals(True)
        self.color_by.clear()
        for k in st.meta_keys():
            self.color_by.addItem(META_LABELS.get(k, k), k)
        i = self.color_by.findData(cur)
        self.color_by.setCurrentIndex(i if i >= 0 else 0)
        self.color_by.blockSignals(False)
        self.btn_all.setText(f"Compute All Selected ({len(st.selected)})")
        self.redraw()

    def _batch(self):
        return self.state.drt_batch.get(self.state.key())

    def _shown(self):
        st = self.state
        s = st.current
        if s is None:
            return None, None
        if st.drt_single and st.drt_single[0] == st.key() and st.drt_single[1] == s.index:
            return s, st.drt_single[2]
        b = self._batch()
        if b:
            for sb, r in zip(b["spectra"], b["results"]):
                if sb.index == s.index and len(sb.freq) == len(s.freq):
                    return s, r
        return s, None

    def redraw(self):
        self.draw_single()
        self.draw_batch()
        self.draw_tracks()

    def draw_single(self):
        s, r = self._shown()
        if s is None or r is None:
            msg = "Click “Compute Current Spectrum”" if s is not None else "Load a file and select a spectrum"
            for c in (self.gamma, self.recon, self.crit):
                c.placeholder(msg if c is self.gamma else "")
            for t in (self.t_lam, self.t_rinf, self.t_rpol, self.t_L, self.t_nrmse):
                t.set("—", tone=None)
            self.peak_model.set_df(pd.DataFrame())
            return
        self.t_lam.set(f"{r.lam:.3g}" + ("  ⚠" if r.lam_at_bound else ""),
                       f"method: {r.lam_method}" + ("\nλ is at the edge of the search range (1e-10 … 10): the criterion "
                                                     "has no interior minimum. Consider a manual λ or a frequency filter."
                                                     if r.lam_at_bound else ""),
                       "warn" if r.lam_at_bound else None)
        self.t_rinf.set(fmt(r.R_inf))
        self.t_rpol.set(fmt(r.R_pol))
        self.t_L.set(fmt(r.L, 3) if r.L else "—")
        self.t_nrmse.set(f"{100 * r.nrmse:.3f} %")
        ax = self.gamma.new()
        x = self._x(r.tau_fine)
        ax.fill_between(x, r.gamma_fine, color="#007AFF", alpha=0.12, lw=0)
        ax.plot(x, r.gamma_fine, color="#007AFF", lw=2, label="γ")
        pk = r.peaks(self.prom.value())
        if pk:
            px = [self._x(p["tau_peak (s)"]) for p in pk]
            py = [p["gamma_peak (Ohm)"] for p in pk]
            ax.plot(px, py, "o", ms=7, mfc="white", mec="#FF3B30", mew=1.8, label="peaks", zorder=5)
            self.gamma.add_hover(ax, px, py, [f"τ = {p['tau_peak (s)']:.3g} s\nf = {p['f_peak (Hz)']:.3g} Hz\n"
                                              f"γ = {p['gamma_peak (Ohm)']:.3g} Ω\narea ≈ {p['area_approx (Ohm)']:.3g} Ω" for p in pk])
        ax.set_xscale("log")
        ax.set_xlabel(self._xlabel())
        ax.set_ylabel("γ (Ω)")
        self.gamma.setTitle(f"Distribution of relaxation times · spectrum #{s.index}")
        ax.set_ylim(bottom=0)
        self.gamma.draw()
        self.peak_model.set_df(pd.DataFrame(pk).rename(columns={
            "tau_peak (s)": "τ peak (s)", "f_peak (Hz)": "f peak (Hz)", "gamma_peak (Ohm)": "γ peak (Ω)",
            "area_approx (Ohm)": "area ≈ (Ω)"}))

        ax = self.recon.new()
        ax.plot(r.Z.real, -r.Z.imag, "o", ms=4.5, color="#8E8E93", label="data")
        ax.plot(r.Z_fit.real, -r.Z_fit.imag, "-", lw=2, color="#007AFF", label="DRT model")
        ax.set_aspect("equal", adjustable="datalim")
        ax.set_xlabel("Z′ (Ω)")
        ax.set_ylabel("−Z″ (Ω)")
        ax.legend()
        self.recon.add_hover(ax, r.Z.real, -r.Z.imag, [f"f = {f:.4g} Hz" for f in r.freq])
        self.recon.draw()

        ax = self.crit.new()
        if len(r.lam_score):
            ax.plot(r.lam_grid, r.lam_score, "o-", ms=3, color="#AF52DE")
            ax.axvline(r.lam, color="#FF3B30", ls="--", lw=1.2, label=f"λ = {r.lam:.3g}")
            ax.set_xscale("log")
            if r.lam_method != "lcurve":
                ax.set_yscale("log")
            ax.set_ylabel("curvature" if r.lam_method == "lcurve" else f"{r.lam_method.upper()} score")
            ax.set_xlabel("λ")
            ax.legend()
        else:
            ax.axis("off")
            ax.text(0.5, 0.5, f"λ = {r.lam:.3g}  ({r.lam_method})", ha="center", va="center", transform=ax.transAxes)
        self.crit.draw()

    def draw_batch(self):
        b = self._batch()
        if not b:
            for c in (self.overlay, self.map, self.trends):
                c.placeholder("Click “Compute All Selected”")
            self.info1.setText("")
            self.info2.setText("")
            return
        sp, res = b["spectra"], b["results"]
        key = self.color_by.currentData() or "spectrum #"
        cols, vals, rng = spectrum_colors(sp, key)
        lams = {round(float(r.lam), 12) for r in res}
        txt = f"Batch holds {describe(b['spectra'])} · λ: {res[0].lam_method}"
        nb = sum(1 for r in res if r.lam_at_bound)
        if b["auto_lams"] is not None and len(lams) == 1:
            txt += f" = {res[0].lam:.3g} (per-spectrum automatic values {min(b['auto_lams']):.3g} – {max(b['auto_lams']):.3g})"
        if b["auto_lams"] is None and nb:
            txt += f"  ·  ⚠ λ at the edge of the search range for {nb} spectra"
        if len(lams) > 1:
            txt += (f"  ·  {len(lams)} different λ values: batches run separately (e.g. charge, then discharge) "
                    "were merged; see the λ column")
        self.info1.setText(txt)
        self.info2.setText(txt)

        ax = self.overlay.new()
        for s, r, c in zip(sp, res, cols):
            ax.plot(self._x(r.tau_fine), r.gamma_fine, color=c, lw=1.2 if len(sp) > 20 else 1.8, label=f"#{s.index}")
        ax.set_xscale("log")
        ax.set_xlabel(self._xlabel())
        ax.set_ylabel("γ (Ω)")
        ax.set_ylim(bottom=0)
        if len(sp) > 1:
            add_colorbar(self.overlay.fig, ax, key, rng)
        self.overlay.draw()

        ax = self.map.new()
        idx, excluded = self._common_grid()
        yv = np.array([meta_value(sp[i], key) for i in idx], float)
        if excluded:
            self.info2.setText(txt + f"  ·  not shown (different frequency grid): "
                               + ", ".join(f"#{sp[i].index}" for i in excluded))
        if len(idx) > 1 and np.all(np.isfinite(yv)):
            o = np.argsort(yv)
            G = np.array([res[idx[i]].gamma_fine for i in o])
            m = ax.pcolormesh(self._x(res[idx[0]].tau_fine), yv[o], G, shading="nearest", cmap="viridis")
            ax.set_xscale("log")
            cb = self.map.fig.colorbar(m, ax=ax, fraction=0.045, pad=0.02, aspect=30)
            cb.set_label("γ (Ω)")
            cb.outline.set_visible(False)
            ax.set_xlabel(self._xlabel())
            ax.set_ylabel(META_LABELS.get(key, key))
            ax.grid(False)
        else:
            ax.axis("off")
            ax.text(0.5, 0.5, "A map needs ≥ 2 spectra with identical frequencies", ha="center", va="center",
                    transform=ax.transAxes, color="#AEAEB2")
        self.map.draw()

        summ = self._summary()
        xk = key if key in summ else "spectrum #"
        axs = self.trends.new(2, 2, sharex=True).ravel()
        from .theme import SERIES
        for k, (ax, col, title) in enumerate(zip(axs, ["R_inf (Ohm)", "R_pol (Ohm)", "lambda", "n_peaks"],
                                                 ["R∞ (Ω)", "R_pol (Ω)", "λ", "Number of peaks"])):
            ax.plot(summ[xk], summ[col], "o-", ms=3, lw=1.2, color=SERIES[k])
            ax.set_title(title, loc="left")
            ax.set_ylabel(title)
            if col == "lambda":
                ax.set_yscale("log")
            if k >= 2:
                ax.set_xlabel(META_LABELS.get(xk, xk))
        self.trends.draw()

    def _tracks(self):
        from ..drt import track_peaks
        b = self._batch()
        if not b:
            return pd.DataFrame()
        key = self.color_by.currentData() or "spectrum #"
        x = np.array([meta_value(s, key) for s in b["spectra"]], float)
        df = track_peaks(b["results"], x=x, max_jump_decades=self.jump.value(), prominence=self.prom.value(),
                         min_area_frac=self.min_area.value() / 100.0)
        if len(df):
            df.insert(1, "spectrum #", [b["spectra"][i].index for i in df["spectrum position"]])
            df = df.drop(columns=["spectrum position"])
            if key == "spectrum #":
                df = df.drop(columns=["x"])
                df.insert(1, "Spectrum #", df.pop("spectrum #"))
            else:
                df = df.rename(columns={"x": META_LABELS.get(key, key)})
        return df

    def draw_tracks(self):
        df = self._tracks()
        self.track_model.set_df(df)
        if df.empty:
            self.track_plot.placeholder("Compute the DRT of all selected spectra to track peaks")
            return
        xcol = df.columns[1] if df.columns[1] == "Spectrum #" else df.columns[2]
        from .theme import SERIES
        a1, a2 = self.track_plot.new(2, 1, sharex=True)
        for k, (tid, g) in enumerate(df.groupby("track")):
            c = SERIES[k % len(SERIES)]
            g = g.sort_values(xcol)
            a1.semilogy(g[xcol], g["tau_peak (s)"], "o-", ms=4, color=c, label=f"P{tid}")
            a2.plot(g[xcol], g["area_approx (Ohm)"], "o-", ms=4, color=c, label=f"P{tid}")
        a1.set_ylabel("τ peak (s)")
        a1.set_title("Peak position", loc="left")
        a1.legend(ncol=min(6, df["track"].nunique()))
        a2.set_ylabel("area ≈ R (Ω)")
        a2.set_title("Peak area (approximate resistance of the process)", loc="left")
        a2.set_xlabel(xcol)
        self.track_plot.draw()

    def _common_grid(self):
        """Indices of batch results sharing the most common tau grid, and the rest."""
        b = self._batch()
        res = b["results"]
        keys = [np.round(np.log10(r.tau_fine), 9).tobytes() for r in res]
        from collections import Counter
        main = Counter(keys).most_common(1)[0][0]
        idx = [i for i, k in enumerate(keys) if k == main]
        return idx, [i for i in range(len(res)) if keys[i] != main]

    def _summary(self):
        b = self._batch()
        rows = []
        for s, r in zip(b["spectra"], b["results"]):
            row = {"spectrum #": s.index}
            row.update(s.meta)
            row.update({"lambda": r.lam, "lambda_method": r.lam_method, "R_inf (Ohm)": r.R_inf, "L (H)": r.L,
                        "R_pol (Ohm)": r.R_pol, "NRMSE DRT (%)": 100 * r.nrmse,
                        "n_peaks": len(r.peaks(self.prom.value()))})
            rows.append(row)
        return add_step_column(pd.DataFrame(rows))

    def _frames_single(self):
        s, r = self._shown()
        if r is None:
            return {}
        return {
            "DRT": pd.DataFrame({"tau (s)": r.tau_fine, "f = 1/(2 pi tau) (Hz)": 1 / (2 * np.pi * r.tau_fine),
                                 "gamma (Ohm)": r.gamma_fine}),
            "Reconstruction": pd.DataFrame({"freq (Hz)": r.freq, "Z' data (Ohm)": r.Z.real, "-Z'' data (Ohm)": -r.Z.imag,
                                            "Z' DRT (Ohm)": r.Z_fit.real, "-Z'' DRT (Ohm)": -r.Z_fit.imag}),
            "Peaks": pd.DataFrame(r.peaks(self.prom.value())),
            "Lambda criterion": pd.DataFrame({"lambda": r.lam_grid, "score": r.lam_score}) if len(r.lam_score) else None,
            "Summary": pd.DataFrame({"quantity": ["spectrum #", "lambda", "lambda method", "R_inf (Ohm)", "L (H)",
                                                  "R_pol (Ohm)", "NRMSE (%)"],
                                     "value": [s.index, r.lam, r.lam_method, r.R_inf, r.L, r.R_pol, 100 * r.nrmse]}),
        }

    def _frames_batch(self):
        b = self._batch()
        if not b:
            return {}
        res = b["results"]
        idx, excluded = self._common_grid()
        r0 = res[idx[0]]
        wide = {"tau (s)": r0.tau_fine, "f = 1/(2 pi tau) (Hz)": 1 / (2 * np.pi * r0.tau_fine)}
        for i in idx:
            sn = step_name(b["spectra"][i].meta)
            wide[f"gamma #{b['spectra'][i].index}{' ' + sn if sn else ''} (Ohm)"] = res[i].gamma_fine
        w = pd.DataFrame(wide)
        note = None
        if excluded:
            note = pd.DataFrame({"spectra not in the wide sheet (different frequency grid; see long sheet)":
                                 [b["spectra"][i].index for i in excluded]})
        long = pd.concat([pd.DataFrame({"spectrum #": s.index, "step": step_name(s.meta), "tau (s)": r.tau_fine,
                                        "gamma (Ohm)": r.gamma_fine})
                          for s, r in zip(b["spectra"], res)], ignore_index=True)
        peaks = []
        for s, r in zip(b["spectra"], res):
            for p in r.peaks(self.prom.value()):
                peaks.append({"spectrum #": s.index, "step": step_name(s.meta), **p})
        return {"DRT (wide)": w, "DRT (long)": long, "Summary": self._summary(), "Peaks": pd.DataFrame(peaks),
                "Excluded from wide": note}

    def export_all(self):
        frames = {}
        fs = self._frames_single()
        frames.update({f"Current {k}": v for k, v in fs.items()})
        frames.update(self._frames_batch())
        if not frames:
            QMessageBox.information(self, "Nothing to export", "Compute a DRT first.")
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Export DRT results", "DRT_results.xlsx", "Excel workbook (*.xlsx)")
        if fn:
            write_excel(fn if fn.endswith(".xlsx") else fn + ".xlsx", frames, self._info())
