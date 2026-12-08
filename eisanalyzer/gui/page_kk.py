"""Kramers–Kronig validation page (Lin-KK)."""
from __future__ import annotations

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QHeaderView,
                               QMessageBox, QProgressBar, QSpinBox, QSplitter, QTableView)

from ..export import write_excel
from ..kk import lin_kk, lin_kk_batch
from .common import Page, add_colorbar, fmt, spectrum_colors
from ..results import add_step_column, describe, merge_kk_batch, step_name
from .state import META_LABELS, Task, meta_value, run_task
from .widgets import Card, MetricTile, PandasModel, PlotCard, Switch, button, label, primary_button


class KKPage(Page):
    def __init__(self, state, status):
        super().__init__(state, ["Spectrum", "All Spectra"])
        self.status = status
        st = self.state
        self.single = None   # (key, index, result)
        self.batch = {}      # key -> (spectra, results)
        self.batch_meta = {}  # key -> {"settings", "data"} of that batch (for merging)

        v0 = self.view_page()
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        self.t_rms = MetricTile("RMS residual")
        self.t_max = MetricTile("Max |residual|")
        self.t_chi = MetricTile("Pseudo χ² (Boukamp)")
        self.t_M = MetricTile("RC elements M  ·  μ")
        self.t_win = MetricTile("Valid window (≤ threshold)")
        for t in (self.t_rms, self.t_max, self.t_chi, self.t_M, self.t_win):
            tiles.addWidget(t)
        v0.addLayout(tiles)
        sp = QSplitter(Qt.Horizontal)
        sp.setHandleWidth(12)
        self.resid = PlotCard("KK residuals")
        self.nyq = PlotCard("Data vs KK-compliant model")
        sp.addWidget(self.resid)
        sp.addWidget(self.nyq)
        sp.setSizes([620, 440])
        self.warn = label("", "warning", wrap=True)
        self.warn.hide()
        v0.addWidget(self.warn)
        vsp = QSplitter(Qt.Vertical)
        vsp.setHandleWidth(12)
        vsp.addWidget(sp)
        self.harm = PlotCard("Linearity & noise (EC-Lab harmonic analysis)", min_height=170)
        self.harm.data_provider = self._frames_harm
        vsp.addWidget(self.harm)
        vsp.setSizes([520, 230])
        v0.addWidget(vsp, 1)
        tip = label("Tip: valid data scatter randomly around zero; a systematic trend means a KK violation "
                    "(hover for details).", "tertiary", wrap=True)
        tip.setToolTip("Residuals of KK-valid data scatter randomly around zero at about the noise level.\n"
                       "Systematic deviations (usually at low frequency) indicate drift / non-stationarity\n"
                       "(e.g. SOC change during the sweep), non-linearity or artefacts: exclude those points\n"
                       "before fitting or DRT. See Methods ▸ Kramers–Kronig validation.")
        v0.addWidget(tip)

        v1 = self.view_page()
        self.batch_info = label("Run “Test All Selected”.", "secondary")
        v1.addWidget(self.batch_info)
        vs = QSplitter(Qt.Vertical)
        vs.setHandleWidth(12)
        self.trend = PlotCard("KK quality across spectra")
        self.map = PlotCard("Residual map")
        top = QSplitter(Qt.Horizontal)
        top.setHandleWidth(12)
        top.addWidget(self.trend)
        top.addWidget(self.map)
        vs.addWidget(top)
        tc = Card("Results")
        self.table = QTableView()
        self.model = PandasModel()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.doubleClicked.connect(self._open_row)
        tc.vbox.addWidget(self.table)
        vs.addWidget(tc)
        vs.setSizes([480, 220])
        v1.addWidget(vs, 1)

        # inspector
        self.section("Lin-KK settings")
        self.inspector.addWidget(label("Fit to", "secondary"))
        self.fit_type = QComboBox()
        for k, t in (("complex", "Real + imaginary (default)"), ("real", "Real part"), ("imag", "Imaginary part")):
            self.fit_type.addItem(t, k)
        self.inspector.addWidget(self.fit_type)
        self.sw_cap = Switch("Series capacitance", True)
        self.sw_cap.setToolTip("Needed for spectra without a low-frequency intercept (blocking / reflective "
                               "diffusion). A capacitor is KK-compliant, so this does not hide KK violations.")
        self.inspector.addWidget(self.sw_cap)
        self.inspector.addWidget(label("μ cut-off c (Schönleber et al.)", "secondary"))
        self.c = QDoubleSpinBox()
        self.c.setRange(0.1, 0.99)
        self.c.setSingleStep(0.05)
        self.c.setValue(0.85)
        self.inspector.addWidget(self.c)
        self.inspector.addWidget(label("Maximum number of RC elements", "secondary"))
        self.maxM = QSpinBox()
        self.maxM.setRange(2, 200)
        self.maxM.setValue(50)
        self.inspector.addWidget(self.maxM)

        self.section("Assessment")
        self.inspector.addWidget(label("Residual threshold (%)", "secondary"))
        self.thr = QDoubleSpinBox()
        self.thr.setRange(0.05, 50)
        self.thr.setSingleStep(0.1)
        self.thr.setValue(1.0)
        self.thr.setToolTip("Points with |ΔZ′|/|Z| or |ΔZ″|/|Z| above this are flagged. Choose it relative "
                            "to the noise level of your instrument/cell.")
        self.inspector.addWidget(self.thr)
        self.thr.valueChanged.connect(self.redraw)
        self.btn_apply = button("Apply Valid Window as Filter", "ph.check")
        self.btn_apply.setToolTip("Sets the sidebar frequency filter to the largest frequency window in which all "
                                  "residuals of this spectrum are below the threshold.")
        self.btn_apply.clicked.connect(self.apply_window)
        self.inspector.addWidget(self.btn_apply)
        self.inspector.addWidget(label("Colour / x-axis variable", "secondary"))
        self.color_by = QComboBox()
        self.inspector.addWidget(self.color_by)
        self.color_by.currentIndexChanged.connect(self.redraw)

        self.section("Run")
        self.btn_one = primary_button("Test Current Spectrum", "ph.play")
        self.btn_all = button("Test All Selected", "ph.stack")
        self.btn_one.clicked.connect(self.test_current)
        self.btn_all.clicked.connect(self.test_all)
        self.inspector.addWidget(self.btn_one)
        self.inspector.addWidget(self.btn_all)
        self.prog = QProgressBar()
        self.prog.setTextVisible(False)
        self.prog.hide()
        self.inspector.addWidget(self.prog)
        self.finish_inspector()

        for c in (self.resid, self.nyq, self.trend, self.map, self.harm):
            c.info_provider = self._info
        self.resid.data_provider = self._frames_single
        self.nyq.data_provider = self._frames_single
        self.trend.data_provider = self._frames_batch
        self.map.data_provider = self._frames_batch

        st.currentChanged.connect(self.draw_single)
        st.spectraChanged.connect(self.on_spectra)

    # ------------------------------------------------------------------
    def settings(self):
        return {"fit_type": self.fit_type.currentIndex(), "cap": self.sw_cap.isChecked(), "c": self.c.value(),
                "maxM": self.maxM.value(), "thr": self.thr.value()}

    def apply_settings(self, s):
        self.fit_type.setCurrentIndex(s.get("fit_type", 0))
        self.sw_cap.setChecked(s.get("cap", True))
        self.c.setValue(s.get("c", 0.85))
        self.maxM.setValue(s.get("maxM", 50))
        self.thr.setValue(s.get("thr", 1.0))
        self.redraw()

    def _kw(self):
        return dict(c=self.c.value(), max_M=self.maxM.value(), fit_type=self.fit_type.currentData(),
                    add_cap=self.sw_cap.isChecked())

    def _info(self):
        d = self.state.info()
        d.update({f"Lin-KK {k}": v for k, v in self._kw().items()})
        d["residual threshold (%)"] = self.thr.value()
        d["method"] = "Lin-KK (Boukamp 1995; Schönleber et al. 2014); residuals relative to |Z|"
        return d

    def _err(self, m):
        self.prog.hide()
        self.btn_one.setEnabled(True)
        self.btn_all.setEnabled(True)
        QMessageBox.warning(self, "KK test failed", m.split("\n\n")[0])

    def test_current(self):
        s = self.state.current
        if s is None:
            return
        key = self.state.key()

        def done(r):
            r.meta = {"spectrum #": s.index}
            self.single = (key, s.index, r)
            self.status(f"KK #{s.index}: RMS residual {r.rms_pct:.3f} %, max {r.max_pct:.3f} %, M = {r.M}")
            self.view_switch.setCurrentIndex(0)
            self.draw_single()
        run_task(Task(lin_kk, s.freq, s.Z, **self._kw()), done, self._err)

    def test_all(self):
        sp = list(self.state.selected)
        if not sp:
            return
        key = self.state.key()
        self.btn_all.setEnabled(False)
        self.prog.setRange(0, len(sp))
        self.prog.show()

        def prog(i, n):
            self.prog.setValue(i)
            self.status(f"KK test {i} / {n}…")

        data = self.state.data_settings()
        settings = self._kw()

        def done(res):
            old = self.batch.get(key)
            old = dict(spectra=old[0], results=old[1], **self.batch_meta.get(key, {})) if old else None
            merged, note = merge_kk_batch(old, {"spectra": sp, "results": res, "settings": settings, "data": data})
            self.batch[key] = (merged["spectra"], merged["results"])
            self.batch_meta[key] = {"settings": settings, "data": data}
            if note:
                QMessageBox.information(self, "Batch replaced", note[0].upper() + note[1:] + ".")
            self.prog.hide()
            self.btn_all.setEnabled(True)
            thr = self.thr.value()
            nbad = sum(1 for r in res if r.max_pct > thr)
            self.status(f"KK tested {len(res)} spectra · {nbad} exceed {thr:g} % somewhere · batch now holds "
                        f"{describe(merged['spectra'])}" + (f" · ⚠ {note}" if note else ""))
            self.view_switch.setCurrentIndex(1)
            self.redraw()
        run_task(Task(lin_kk_batch, sp, with_progress=True, **self._kw()), done, self._err, prog)

    def apply_window(self):
        _, r = self._shown()
        if r is None:
            return
        w = r.valid_range(self.thr.value())
        if w is None:
            QMessageBox.information(self, "No valid window", "No point is below the threshold.")
            return
        sb = self.window().sidebar
        sb.fmin.setText(f"{w[0] * 0.999:.6g}")
        sb.fmax.setText(f"{w[1] * 1.001:.6g}")
        sb._filter()
        self.status(f"Frequency filter set to {w[0]:.4g} – {w[1]:.4g} Hz ({w[2]} points)")

    # ------------------------------------------------------------------
    def on_spectra(self):
        cur = self.color_by.currentData()
        self.color_by.blockSignals(True)
        self.color_by.clear()
        for k in self.state.meta_keys():
            self.color_by.addItem(META_LABELS.get(k, k), k)
        i = self.color_by.findData(cur)
        self.color_by.setCurrentIndex(i if i >= 0 else 0)
        self.color_by.blockSignals(False)
        self.btn_all.setText(f"Test All Selected ({len(self.state.selected)})")
        self.redraw()

    def _shown(self):
        st = self.state
        s = st.current
        if s is None:
            return None, None
        if self.single and self.single[0] == st.key() and self.single[1] == s.index \
                and len(self.single[2].freq) == len(s.freq):
            return s, self.single[2]
        b = self.batch.get(st.key())
        if b:
            for sb, r in zip(*b):
                if sb.index == s.index and len(sb.freq) == len(s.freq):
                    return s, r
        return s, None

    def redraw(self):
        self.draw_single()
        self.draw_batch()

    def draw_harmonics(self):
        s = self.state.current
        if s is None or not s.extra:
            self.harm.placeholder("No harmonic data in this file (EC-Lab's THD/NSD/NSR analysis was not recorded).")
            return
        ax = self.harm.new()
        styles = {"THD Ewe": ("#007AFF", "-"), "THD I": ("#5AC8FA", "--"), "NSR Ewe": ("#FF9500", "-"),
                  "NSR I": ("#FFCC00", "--"), "NSD Ewe": ("#AF52DE", "-"), "NSD I": ("#FF2D55", "--")}
        for k, v in s.extra.items():
            c, ls = styles.get(k, ("#8E8E93", "-"))
            ax.loglog(s.freq, np.clip(v, 1e-4, None), ls, marker="o", ms=2.5, lw=1.2, color=c, label=k)
        ax.set_xlabel("f (Hz)")
        ax.set_ylabel("%")
        ax.set_title("High THD → non-linear response · high NSR → noisy measurement", loc="left", fontsize=8.5)
        ax.legend(ncol=3)
        self.harm.draw()

    def _frames_harm(self):
        s = self.state.current
        if s is None or not s.extra:
            return {}
        d = pd.DataFrame({"freq (Hz)": s.freq})
        for k, v in s.extra.items():
            d[f"{k} (%)"] = v
        return {"Harmonic analysis": d}

    def draw_single(self):
        from ..io import spectrum_warnings
        self.draw_harmonics()
        cur = self.state.current
        ws = spectrum_warnings(cur) if cur is not None else []
        self.warn.setText("\n".join("⚠ " + x for x in ws))
        self.warn.setVisible(bool(ws))
        s, r = self._shown()
        if r is None:
            self.resid.placeholder("Click “Test Current Spectrum”" if s is not None else "Load a file")
            self.nyq.placeholder("")
            for t in (self.t_rms, self.t_max, self.t_chi, self.t_M, self.t_win):
                t.set("—", tone=None)
            return
        thr = self.thr.value()
        self.t_rms.set(f"{r.rms_pct:.3f} %")
        self.t_max.set(f"{r.max_pct:.3f} %", f"threshold {thr:g} % (Assessment settings)",
                       "good" if r.max_pct <= thr else "warn")
        self.t_chi.set(f"{r.chi2_ps:.3g}")
        self.t_M.set(f"{r.M}  ·  {r.mu:.2f}")
        w = r.valid_range(thr)
        self.t_win.set(f"{w[0]:.3g} – {w[1]:.3g} Hz" if w else "none",
                       f"{w[2]} of {len(r.freq)} points" if w else "")
        ax = self.resid.new()
        ax.axhspan(-thr, thr, color="#34C759", alpha=0.10, lw=0, label=f"±{thr:g} %")
        ax.axhline(0, color="#AEAEB2", lw=0.8)
        ax.semilogx(r.freq, 100 * r.res_re, "o-", ms=3.5, lw=1.2, color="#007AFF", label="ΔZ′ / |Z|")
        ax.semilogx(r.freq, 100 * r.res_im, "s-", ms=3.5, lw=1.2, color="#FF9500", label="ΔZ″ / |Z|")
        bad = r.flagged(thr)
        if bad.any():
            ax.plot(r.freq[bad], 100 * np.where(np.abs(r.res_re[bad]) > np.abs(r.res_im[bad]), r.res_re[bad], r.res_im[bad]),
                    "o", ms=9, mfc="none", mec="#FF3B30", mew=1.5, label="above threshold")
        ax.set_xlabel("f (Hz)")
        ax.set_ylabel("relative residual (%)")
        self.resid.setTitle(f"KK residuals · spectrum #{s.index}")
        ax.legend(ncol=2)
        self.resid.add_hover(ax, np.r_[r.freq, r.freq], 100 * np.r_[r.res_re, r.res_im],
                             [f"f = {f:.4g} Hz\nΔZ′ = {100 * a:.3f} %" for f, a in zip(r.freq, r.res_re)]
                             + [f"f = {f:.4g} Hz\nΔZ″ = {100 * a:.3f} %" for f, a in zip(r.freq, r.res_im)])
        self.resid.draw()
        ax = self.nyq.new()
        ax.plot(r.Z.real, -r.Z.imag, "o", ms=4.5, color="#8E8E93", label="data")
        ax.plot(r.Z_fit.real, -r.Z_fit.imag, "-", lw=2, color="#007AFF", label=f"Lin-KK model (M = {r.M})")
        if bad.any():
            ax.plot(r.Z.real[bad], -r.Z.imag[bad], "o", ms=9, mfc="none", mec="#FF3B30", mew=1.5, label="flagged")
        ax.set_aspect("equal", adjustable="datalim")
        ax.set_xlabel("Z′ (Ω)")
        ax.set_ylabel("−Z″ (Ω)")
        ax.legend()
        self.nyq.draw()

    def _summary(self, sp, res):
        thr = self.thr.value()
        rows = []
        for s, r in zip(sp, res):
            w = r.valid_range(thr)
            row = {"spectrum #": s.index}
            row.update(s.meta)
            row.update({"M": r.M, "mu": r.mu, "RMS residual (%)": r.rms_pct, "max |residual| (%)": r.max_pct,
                        "pseudo chi2": r.chi2_ps, f"points > {thr:g} %": int(r.flagged(thr).sum()),
                        "valid f_min (Hz)": w[0] if w else np.nan, "valid f_max (Hz)": w[1] if w else np.nan})
            rows.append(row)
        return add_step_column(pd.DataFrame(rows))

    def draw_batch(self):
        b = self.batch.get(self.state.key())
        if not b:
            self.trend.placeholder("Click “Test All Selected”")
            self.map.placeholder("")
            self.model.set_df(pd.DataFrame())
            self.batch_info.setText("Run “Test All Selected”.")
            return
        sp, res = b
        df = self._summary(sp, res)
        thr = self.thr.value()
        nbad = int((df["max |residual| (%)"] > thr).sum())
        self.batch_info.setText(f"Batch holds {describe(sp)} · median RMS residual {df['RMS residual (%)'].median():.3f} % · "
                                f"{nbad} spectra exceed {thr:g} % somewhere")
        cols = ["spectrum #"] + [c for c in ("step", "cycle number", "half cycle", "Ewe_V") if c in df] + \
               ["M", "mu", "RMS residual (%)", "max |residual| (%)", "pseudo chi2", f"points > {thr:g} %",
                "valid f_min (Hz)", "valid f_max (Hz)"]
        self.model.set_df(df[cols])
        key = self.color_by.currentData() or "spectrum #"
        x = np.array([meta_value(s, key) for s in sp], float)
        a1, a2 = self.trend.new(2, 1, sharex=True)
        a1.plot(x, df["RMS residual (%)"], "o-", ms=3.5, color="#007AFF", label="RMS")
        a1.plot(x, df["max |residual| (%)"], "s-", ms=3.5, color="#FF9500", label="max")
        a1.axhline(thr, color="#FF3B30", ls="--", lw=1, label=f"threshold {thr:g} %")
        a1.set_yscale("log")
        a1.set_ylabel("residual (%)")
        a1.set_title("Residuals", loc="left")
        a1.legend(ncol=3)
        a2.plot(x, df["pseudo chi2"], "o-", ms=3.5, color="#AF52DE")
        a2.set_yscale("log")
        a2.set_ylabel("pseudo χ²")
        a2.set_title("Pseudo χ²", loc="left")
        a2.set_xlabel(META_LABELS.get(key, key))
        self.trend.draw()
        ax = self.map.new()
        same = len({len(r.freq) for r in res}) == 1 and all(np.allclose(r.freq, res[0].freq) for r in res)
        if same and len(res) > 1 and np.all(np.isfinite(x)):
            o = np.argsort(x)
            R = np.array([100 * np.maximum(np.abs(res[i].res_re), np.abs(res[i].res_im)) for i in o])
            m = ax.pcolormesh(res[0].freq, x[o], R, shading="nearest", cmap="magma_r",
                              vmin=0, vmax=max(3 * thr, np.percentile(R, 99)))
            ax.set_xscale("log")
            cb = self.map.fig.colorbar(m, ax=ax, fraction=0.045, pad=0.02, aspect=30)
            cb.set_label("max(|ΔZ′|, |ΔZ″|) / |Z| (%)")
            cb.outline.set_visible(False)
            ax.set_xlabel("f (Hz)")
            ax.set_ylabel(META_LABELS.get(key, key))
            ax.grid(False)
        else:
            ax.axis("off")
            ax.text(0.5, 0.5, "Map needs spectra with identical frequencies", transform=ax.transAxes,
                    ha="center", va="center", color="#AEAEB2")
        self.map.draw()

    def _open_row(self, idx):
        self.state.set_current(int(self.model.df().iat[idx.row(), 0]))
        self.view_switch.setCurrentIndex(0)

    def _frames_single(self):
        s, r = self._shown()
        if r is None:
            return {}
        thr = self.thr.value()
        return {"KK residuals": pd.DataFrame({
            "freq (Hz)": r.freq, "Z' data (Ohm)": r.Z.real, "-Z'' data (Ohm)": -r.Z.imag,
            "Z' KK (Ohm)": r.Z_fit.real, "-Z'' KK (Ohm)": -r.Z_fit.imag,
            "residual Re (%)": 100 * r.res_re, "residual Im (%)": 100 * r.res_im,
            f"flagged (> {thr:g} %)": r.flagged(thr)}),
            "Summary": pd.DataFrame({"quantity": ["spectrum #", "M", "mu", "RMS residual (%)", "max |residual| (%)",
                                                  "pseudo chi2", "R0 (Ohm)", "L (H)", "C (F)"],
                                     "value": [s.index, r.M, r.mu, r.rms_pct, r.max_pct, r.chi2_ps, r.R0, r.L,
                                               r.C if r.C is not None else np.nan]})}

    def _frames_batch(self):
        b = self.batch.get(self.state.key())
        if not b:
            return {}
        sp, res = b
        long = pd.concat([pd.DataFrame({"spectrum #": s.index, "step": step_name(s.meta), "freq (Hz)": r.freq,
                                        "residual Re (%)": 100 * r.res_re,
                                        "residual Im (%)": 100 * r.res_im}) for s, r in zip(sp, res)], ignore_index=True)
        return {"KK summary": self._summary(sp, res), "KK residuals (long)": long}
