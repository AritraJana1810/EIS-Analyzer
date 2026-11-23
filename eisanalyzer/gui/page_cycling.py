"""Cycling page: voltage / current / capacity curves, differential capacity,
cycle summary and GITT, for every electrode (WE, CE) and the full cell."""
from __future__ import annotations

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QHeaderView, QLineEdit, QSpinBox, QSplitter, QTableView

from .. import io as eio
from ..analysis import cycle_summary, dqdv, gitt
from .common import Page, add_colorbar
from .widgets import Card, PandasModel, PlotCard, SegmentedControl, Switch, label

PLOTS = [("E_t", "Voltage vs time"), ("I_t", "Current vs time"), ("EI_t", "Voltage & current vs time"),
         ("E_Q", "Voltage vs capacity"), ("Q_t", "Capacity vs time")]
ELECTRODES = [("E_WE_V", "WE  (Ewe)"), ("E_CE_V", "CE  (Ece)"), ("E_Cell_V", "Cell  (Ewe − Ece)")]
ENAME = {"E_WE_V": "E WE (V)", "E_CE_V": "E CE (V)", "E_Cell_V": "E Cell = Ewe-Ece (V)"}
ESTYLE = {"E_WE_V": "-", "E_CE_V": "--", "E_Cell_V": ":"}
QSOURCES = [("Q_half_mAh", "Per half cycle (charge / discharge)"), ("Q_int_mAh", "Cumulative ∫ I dt (computed)"),
            ("Q_file_mAh", "Cumulative (Q − Qo) as recorded by EC-Lab")]
TUNITS = {"s": 1.0, "min": 60.0, "h": 3600.0}
ECOLORS = {"E_WE_V": "#007AFF", "E_CE_V": "#34C759", "E_Cell_V": "#AF52DE"}
MAX_POINTS = 150_000


def _table(model):
    t = QTableView()
    t.setModel(model)
    t.setAlternatingRowColors(True)
    t.verticalHeader().setVisible(False)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    return t


class CyclingPage(Page):
    def __init__(self, state, status):
        super().__init__(state, ["Curves", "dQ/dV", "Cycle Summary", "GITT"])
        self.status = status
        self._ts = None
        self._ts_key = None
        self.info = label("", "secondary", wrap=True)
        self.view_bar.addSpacing(12)
        self.view_bar.insertWidget(2, self.info, 1)

        # ---- views
        v0 = self.view_page()
        self.plot = PlotCard("Cycling data", min_height=460)
        v0.addWidget(self.plot, 1)
        v1 = self.view_page()
        self.dq_plot = PlotCard("Differential capacity", min_height=460)
        v1.addWidget(self.dq_plot, 1)
        v2 = self.view_page()
        sp = QSplitter(Qt.Vertical)
        sp.setHandleWidth(12)
        self.cs_plot = PlotCard("Cycle summary", min_height=360)
        sp.addWidget(self.cs_plot)
        c = Card("Cycles")
        self.cs_model = PandasModel()
        c.vbox.addWidget(_table(self.cs_model))
        sp.addWidget(c)
        sp.setSizes([520, 240])
        v2.addWidget(sp, 1)
        v3 = self.view_page()
        sp3 = QSplitter(Qt.Vertical)
        sp3.setHandleWidth(12)
        self.g_plot = PlotCard("GITT", min_height=360)
        sp3.addWidget(self.g_plot)
        c3 = Card("Pulses")
        self.g_model = PandasModel()
        c3.vbox.addWidget(_table(self.g_model))
        self.g_warn = label("", "warning", wrap=True)
        c3.vbox.addWidget(self.g_warn)
        sp3.addWidget(c3)
        sp3.setSizes([520, 240])
        v3.addWidget(sp3, 1)
        for card, prov in ((self.plot, self._frames_curves), (self.dq_plot, self._frames_dqdv),
                           (self.cs_plot, self._frames_summary), (self.g_plot, self._frames_gitt)):
            card.data_provider = prov
            card.info_provider = self._info

        # ---- inspector: common
        self.section("Electrode")
        self.sw_e = {}
        for k, t in ELECTRODES:
            sw = Switch(t, k == "E_WE_V")
            self.sw_e[k] = sw
            self.inspector.addWidget(sw)
        self.e_note = label("", "tertiary", wrap=True)
        self.inspector.addWidget(self.e_note)
        self.section("Active material")
        self.inspector.addWidget(label("Active mass (mg) · empty = absolute (mA h)", "secondary"))
        self.mass = QLineEdit()
        self.mass.setPlaceholderText("e.g. 15.5  →  mA h g⁻¹")
        self.inspector.addWidget(self.mass)
        self.section("Cycles")
        self.cyc_by = QComboBox()
        self.inspector.addWidget(self.cyc_by)
        self.cyc_text = QLineEdit("all")
        self.cyc_text.setPlaceholderText("all · 1 · 1,3 · 2-10 · 1-100:10")
        self.inspector.addWidget(self.cyc_text)
        self.sw_eis = Switch("Hide points recorded during EIS", False)
        self.inspector.addWidget(self.sw_eis)
        self.cyc_msg = label("", "secondary", wrap=True)
        self.inspector.addWidget(self.cyc_msg)

        # ---- inspector: per view
        self.boxes = {}
        self._start_box("curves", "Curves")
        self.kind = QComboBox()
        for k, t in PLOTS:
            self.kind.addItem(t, k)
        self._add(self.kind)
        self._add(label("Capacity", "secondary"))
        self.qsrc = QComboBox()
        self._add(self.qsrc)
        self.q_note = label("", "tertiary", wrap=True)
        self._add(self.q_note)
        self.sw_colour = Switch("Colour by cycle", True)
        self._add(self.sw_colour)
        self._add(label("Time axis", "secondary"))
        self.tunit = SegmentedControl(["s", "min", "h"])
        self.tunit.setCurrentIndex(2, emit=False)
        self._add(self.tunit)

        self._start_box("dqdv", "dQ/dV")
        self._add(label("Voltage step (mV)", "secondary"))
        self.dv = QDoubleSpinBox()
        self.dv.setRange(0.5, 50)
        self.dv.setValue(5.0)
        self.dv.setSingleStep(0.5)
        self._add(self.dv)
        self._add(label("Savitzky–Golay window (points, odd; ≤ 2 = none)", "secondary", wrap=True))
        self.win = QSpinBox()
        self.win.setRange(1, 101)
        self.win.setSingleStep(2)
        self.win.setValue(9)
        self._add(self.win)
        self._add(label("Polynomial order", "secondary"))
        self.poly = QSpinBox()
        self.poly.setRange(1, 5)
        self.poly.setValue(2)
        self._add(self.poly)
        self._add(label("Steps", "secondary"))
        self.dq_dir = SegmentedControl(["Both", "I > 0", "I < 0"])
        self._add(self.dq_dir)
        self._add(label("dQ/dV is computed per constant-current step: Q(E) is interpolated on a uniform voltage "
                        "grid and differentiated with a Savitzky–Golay filter. Larger windows smooth more but "
                        "broaden peaks.", "tertiary", wrap=True))

        self._start_box("summary", "Cycle definition")
        self.first = QComboBox()
        self.first.addItem("Positive current first (charge first: full cell, cathode)", 1)
        self.first.addItem("Negative current first (e.g. Si-Gr vs Li: lithiation first)", -1)
        self._add(self.first)
        self._add(label("Voltage for energy & hysteresis", "secondary"))
        self.cs_volt = QComboBox()
        self._add(self.cs_volt)
        self._add(label("CE = Q_out / Q_in of each cycle; EE = energy out / energy in; consecutive steps of the "
                        "same sign (CC + CV, interrupted steps) are merged.", "tertiary", wrap=True))

        self._start_box("gitt", "GITT")
        self._add(label("Diffusion length L (µm), e.g. electrode thickness or particle radius", "secondary", wrap=True))
        self.L = QLineEdit("10")
        self._add(self.L)
        self._add(label("Voltage", "secondary"))
        self.g_volt = QComboBox()
        self._add(self.g_volt)
        self._add(label("ΔE_t estimate", "secondary"))
        self.g_method = QComboBox()
        self.g_method.addItem("E vs √t fit (recommended)", "sqrt")
        self.g_method.addItem("Pulse end points", "ends")
        self._add(self.g_method)
        self._add(label("D = 4L²/(πτ)·(ΔE_s/ΔE_t)² (Weppner & Huggins 1977). Valid for τ ≪ L²/D and E linear in "
                        "√t during the pulse; both are checked in the table. In a simulated test the √t estimate "
                        "recovered D within 2 %, the end-point estimate overestimated it by ~13 %.",
                        "tertiary", wrap=True))
        self.finish_inspector()

        # ---- signals
        for w in [self.kind, self.qsrc, self.cyc_by, self.first, self.cs_volt, self.g_volt, self.g_method]:
            w.currentIndexChanged.connect(self.redraw)
        for sw in list(self.sw_e.values()) + [self.sw_colour, self.sw_eis]:
            sw.toggled.connect(self.redraw)
        for w in (self.tunit, self.dq_dir):
            w.currentChanged.connect(self.redraw)
        for w in (self.dv, self.win, self.poly):
            w.valueChanged.connect(self.redraw)
        self.cyc_text.editingFinished.connect(self.redraw)
        self.mass.editingFinished.connect(self._mass_changed)
        self.L.editingFinished.connect(self.redraw)
        self.gitt_used = False
        self.view_switch.currentChanged.connect(self._view_changed)
        state.spectraChanged.connect(self.on_file)
        self._view_changed(0)

    # ------------------------------------------------------------------ inspector helpers
    def _start_box(self, key, title):
        from PySide6.QtWidgets import QVBoxLayout, QWidget
        from .widgets import section_header, separator
        w = QWidget()
        w.setObjectName("inspectorBody")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addSpacing(6)
        lay.addWidget(separator())
        lay.addWidget(section_header(title))
        self.inspector.addWidget(w)
        self.boxes[key] = (w, lay)
        self._box = lay

    def _add(self, w):
        self._box.addWidget(w)

    def _view_changed(self, i):
        key = ["curves", "dqdv", "summary", "gitt"][i]
        if key == "gitt":
            self.gitt_used = True      # reports include GITT only once it has been looked at
        for k, (w, _) in self.boxes.items():
            w.setVisible(k == key)
        self.redraw()

    # ------------------------------------------------------------------ data
    def ts(self):
        st = self.state
        if st.ef is None:
            return None
        if self._ts_key != st.active:
            try:
                self._ts = eio.time_series(st.ef)
            except Exception as e:  # noqa: BLE001
                self._ts = None
                self.info.setText(f"No time-domain data: {e}")
            self._ts_key = st.active
            m = st.masses.get(st.active)
            self.mass.setText(f"{m:g}" if m else "")
        return self._ts

    def _mass_changed(self):
        st = self.state
        try:
            v = float(self.mass.text().replace(",", "."))
        except ValueError:
            v = None
        if v and v > 0:
            st.masses[st.active] = v
        else:
            st.masses.pop(st.active, None)
            self.mass.clear()
        self.redraw()

    def _mass(self):
        return self.state.masses.get(self.state.active)

    def on_file(self):
        ts = self.ts()
        if ts is None:
            self.redraw()
            return
        avail = [k for k, _ in ELECTRODES if k in ts]
        for k, sw in self.sw_e.items():
            sw.setEnabled(k in avail)
            if k not in avail and sw.isChecked():
                sw.blockSignals(True)
                sw.setChecked(False)
                sw.blockSignals(False)
        if avail and not any(self.sw_e[k].isChecked() for k in avail):
            self.sw_e[avail[0]].blockSignals(True)
            self.sw_e[avail[0]].setChecked(True)
            self.sw_e[avail[0]].blockSignals(False)
        notes = self.state.ef.channel_notes()
        self.e_note.setText("Only the WE potential was recorded in this file." if avail == ["E_WE_V"] else
                            ("⚠ CE potential ≈ 0: the counter electrode was probably tied to the reference "
                             "(2-electrode set-up)." if "CE (Ece/I)" in notes else ""))
        volt_items = [(k, t.replace("  ", " ")) for k, t in ELECTRODES if k in ts]
        for combo, items in ((self.qsrc, [(k, t) for k, t in QSOURCES if k in ts]),
                             (self.cyc_by, [(c, f"EC-Lab {c}") for c in ("cycle number", "half cycle", "z cycle", "Ns")
                                            if c in ts]),
                             (self.cs_volt, list(reversed(volt_items)) if "E_Cell_V" in ts else volt_items),
                             (self.g_volt, volt_items)):
            cur = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            for k, t in items:
                combo.addItem(t, k)
            if combo is self.cyc_by and not items:
                combo.addItem("(no cycle counter in file)", None)
            i = combo.findData(cur)
            combo.setCurrentIndex(i if i >= 0 else 0)
            combo.blockSignals(False)
        dur = (ts["t_s"].iloc[-1] - ts["t_s"].iloc[0]) / 3600
        self.info.setText(f"{self.state.ef.technique or '?'} · {len(ts):,} points · {dur:.2f} h")
        self.redraw()

    def _selected(self):
        ts = self.ts()
        if ts is None:
            return None
        m = np.ones(len(ts), bool)
        if self.sw_eis.isChecked():
            m &= ~ts["is_eis"].to_numpy(bool)
        key = self.cyc_by.currentData()
        txt = self.cyc_text.text().strip() or "all"
        self.cyc_msg.setObjectName("secondary")
        if key is not None and txt.lower() != "all":
            try:
                keep = eio.parse_selection(txt, ts[key].unique().tolist())
                m &= ts[key].isin(keep).to_numpy()
            except ValueError as e:
                self.cyc_msg.setObjectName("error")
                self.cyc_msg.setText(str(e))
                self._restyle(self.cyc_msg)
                return None
        n = int(m.sum())
        self.cyc_msg.setText(f"{n:,} points" + (f" · {ts.loc[m, key].nunique()} {key} value(s)" if key else ""))
        self._restyle(self.cyc_msg)
        return ts.loc[m].reset_index(drop=True)

    @staticmethod
    def _restyle(w):
        w.style().unpolish(w)
        w.style().polish(w)

    def _qscale(self):
        m = self._mass()
        return (1000.0 / m, "mA h g⁻¹") if m else (1.0, "mA h")

    def _electrodes(self, d):
        return [k for k, sw in self.sw_e.items() if sw.isChecked() and k in d]

    # ------------------------------------------------------------------ drawing
    def redraw(self):
        i = self.view_switch.currentIndex()
        [self.draw_curves, self.draw_dqdv, self.draw_summary, self.draw_gitt][i]()

    def draw_curves(self):
        d = self._selected()
        if d is None or len(d) == 0:
            self.plot.placeholder("No time-domain data for this file / selection")
            return
        kind = self.kind.currentData()
        tu = self.tunit.currentText()
        t = (d["t_s"] - self.ts()["t_s"].iloc[0]) / TUNITS[tu]
        es = self._electrodes(d)
        step = max(1, len(d) // MAX_POINTS)
        dd, tt = d.iloc[::step], t.iloc[::step]
        qk = self.qsrc.currentData()
        qs, qunit = self._qscale()
        self.q_note.setText({"Q_half_mAh": "Charge within each half cycle (resets at every charge/discharge switch).",
                             "Q_int_mAh": "Cumulative ∫ I dt from the start of the file (net charge).",
                             "Q_file_mAh": "As recorded by EC-Lab; some techniques (e.g. looped GEIS) reset it."}
                            .get(qk, ""))
        ax = self.plot.new()
        if kind in ("E_t", "EI_t"):
            for k in es:
                ax.plot(tt, dd[k], lw=1.2, color=ECOLORS[k], label=dict(ELECTRODES)[k].replace("  ", " "))
            ax.set_ylabel("E (V)")
            ax.set_xlabel(f"t ({tu})")
            if kind == "EI_t":
                ax2 = ax.twinx()
                ax2.plot(tt, dd["I_mA"], lw=1.0, color="#FF9500", alpha=0.85, label="I")
                ax2.set_ylabel("I (mA)", color="#FF9500")
                ax2.tick_params(axis="y", colors="#FF9500")
                ax2.grid(False)
                ax2.spines["right"].set_visible(True)
                h1, l1 = ax.get_legend_handles_labels()
                h2, l2 = ax2.get_legend_handles_labels()
                ax.legend(h1 + h2, l1 + l2, loc="best")
            elif len(es) > 1:
                ax.legend()
        elif kind == "I_t":
            ax.plot(tt, dd["I_mA"], lw=1.2, color="#FF9500")
            ax.set_ylabel("I (mA)")
            ax.set_xlabel(f"t ({tu})")
        elif kind == "Q_t":
            if qk:
                ax.plot(tt, dd[qk] * qs, lw=1.2, color="#5856D6")
            ax.set_ylabel(f"Q ({qunit})")
            ax.set_xlabel(f"t ({tu})")
        else:
            if not qk:
                ax.text(0.5, 0.5, "No current data → no capacity", transform=ax.transAxes, ha="center")
            else:
                key = self.cyc_by.currentData()
                if self.sw_colour.isChecked() and key is not None:
                    import matplotlib as mpl
                    vals = np.sort(d[key].unique())
                    cmap = mpl.colormaps["viridis"]
                    for j, v in enumerate(vals):
                        seg = d[d[key] == v].iloc[::step]
                        col = cmap(0.05 + 0.9 * j / max(len(vals) - 1, 1))
                        for e in es:
                            ax.plot(seg[qk] * qs, seg[e], lw=1.2, color=col, ls=ESTYLE[e])
                    if len(vals) > 1:
                        add_colorbar(self.plot.fig, ax, key, (float(vals.min()), float(vals.max())))
                    if len(es) > 1:
                        ax.set_title("solid: WE · dashed: CE · dotted: Cell", loc="left", fontsize=8.5)
                else:
                    for e in es:
                        ax.plot(dd[qk] * qs, dd[e], lw=1.2, color=ECOLORS[e],
                                label=dict(ELECTRODES)[e].replace("  ", " "))
                    if len(es) > 1:
                        ax.legend()
                ax.set_xlabel(f"Q ({qunit})")
                ax.set_ylabel("E (V)")
        self.plot.setTitle(dict(PLOTS)[kind])
        self.plot.draw()

    def _dqdv_tables(self):
        d = self._selected()
        if d is None or len(d) == 0 or "I_mA" not in d:
            return {}
        out = {}
        for e in self._electrodes(d):
            t = dqdv(d, voltage=e, dV=self.dv.value() / 1000.0, window=self.win.value(), poly=self.poly.value(),
                     mass_mg=self._mass())
            sel = self.dq_dir.currentIndex()
            if sel == 1:
                t = t[t["sign"] > 0]
            elif sel == 2:
                t = t[t["sign"] < 0]
            out[e] = t
        return out

    def draw_dqdv(self):
        tabs = self._dqdv_tables()
        if not tabs or all(len(t) == 0 for t in tabs.values()):
            self.dq_plot.placeholder("No constant-current steps found in this selection")
            return
        import matplotlib as mpl
        ax = self.dq_plot.new()
        steps = sorted(set().union(*[set(t["step"]) for t in tabs.values()]))
        cmap = mpl.colormaps["viridis"]
        for e, t in tabs.items():
            for j, stp in enumerate(steps):
                s = t[t["step"] == stp]
                if len(s):
                    ax.plot(s["E (V)"], s["dQdV"], lw=1.2, ls=ESTYLE[e],
                            color=cmap(0.05 + 0.9 * j / max(len(steps) - 1, 1)))
        unit = "mA h g⁻¹ V⁻¹" if self._mass() else "mA h V⁻¹"
        ax.set_xlabel("E (V)")
        ax.set_ylabel(f"dQ/dV ({unit})")
        ax.axhline(0, color="#AEAEB2", lw=0.8)
        ax.set_title("Positive: I > 0 steps · negative: I < 0 steps · colour: step order"
                     + (" · solid WE, dashed CE, dotted Cell" if len(tabs) > 1 else ""), loc="left", fontsize=8.5)
        if len(steps) > 1:
            add_colorbar(self.dq_plot.fig, ax, "step", (1.0, float(len(steps))))
        self.dq_plot.draw()

    def _summary(self):
        d = self._selected()
        if d is None or len(d) == 0 or "I_mA" not in d:
            return pd.DataFrame()
        v = self.cs_volt.currentData() or "E_WE_V"
        return cycle_summary(d, first_sign=self.first.currentData() or 1, voltage=v, mass_mg=self._mass())

    def draw_summary(self):
        df = self._summary()
        self.cs_model.set_df(df)
        if df.empty:
            self.cs_plot.placeholder("No complete charge/discharge steps found")
            return
        qin, qout = [c for c in df.columns if c.startswith("Q_in")][0], [c for c in df.columns if c.startswith("Q_out")][0]
        unit = qin[qin.index("(") + 1:-1]
        axs = self.cs_plot.new(2, 2, sharex=True).ravel()
        x = df["cycle"]
        axs[0].plot(x, df[qin], "o-", ms=4, color="#007AFF", label="Q in")
        axs[0].plot(x, df[qout], "s-", ms=4, color="#FF9500", label="Q out")
        axs[0].set_ylabel(f"Q ({unit})")
        axs[0].set_title("Capacity", loc="left")
        axs[0].legend()
        axs[1].plot(x, df["CE (%)"], "o-", ms=4, color="#34C759")
        axs[1].set_ylabel("CE (%)")
        axs[1].set_title("Coulombic efficiency", loc="left")
        axs[2].plot(x, df["EE (%)"], "o-", ms=4, color="#AF52DE", label="EE")
        axs[2].plot(x, df["retention (%)"], "s-", ms=4, color="#FF2D55", label="retention")
        axs[2].set_ylabel("%")
        axs[2].set_title("Energy efficiency & capacity retention", loc="left")
        axs[2].legend()
        axs[3].plot(x, df["hysteresis (V)"] * 1000, "o-", ms=4, color="#5AC8FA")
        axs[3].set_ylabel("ΔV (mV)")
        axs[3].set_title("Voltage hysteresis (mean V in − mean V out)", loc="left")
        for a in axs[2:]:
            a.set_xlabel("cycle")
        self.cs_plot.draw()

    def _gitt(self):
        d = self._selected()
        if d is None or len(d) == 0 or "I_mA" not in d:
            return pd.DataFrame()
        try:
            L = float(self.L.text().replace(",", "."))
        except ValueError:
            return pd.DataFrame()
        v = self.g_volt.currentData() or "E_WE_V"
        return gitt(d, L, voltage=v, method=self.g_method.currentData(), mass_mg=self._mass())

    def draw_gitt(self):
        g = self._gitt()
        self.g_model.set_df(g)
        d = self._selected()
        if g.empty:
            self.g_plot.placeholder("No GITT pulses found (a current pulse with a rest before and after is needed)")
            self.g_warn.setText("")
            return
        bad_r2 = int((g["R2 E vs sqrt(t)"] < 0.98).sum())
        bad_tau = int((g["D tau / L2"] > 0.1).sum())
        msg = []
        if bad_r2:
            msg.append(f"{bad_r2} pulse(s) with E not linear in √t (R² < 0.98)")
        if bad_tau:
            msg.append(f"{bad_tau} pulse(s) with D·τ/L² > 0.1 (pulse too long for the short-time approximation)")
        self.g_warn.setText(("⚠ " + "; ".join(msg) + " — treat those D values with caution.") if msg else "")
        v = self.g_volt.currentData() or "E_WE_V"
        a1, a2 = self.g_plot.new(2, 1)
        t = (d["t_s"] - self.ts()["t_s"].iloc[0]) / 3600
        step = max(1, len(d) // MAX_POINTS)
        a1.plot(t.iloc[::step], d[v].iloc[::step], lw=1.0, color="#007AFF")
        t0 = self.ts()["t_s"].iloc[0] / 3600
        a1.plot(g["t_start (h)"] - t0, g["E_relaxed_before (V)"], "o", ms=4, mfc="white", mec="#FF3B30", label="relaxed E")
        a1.set_xlabel("t (h)")
        a1.set_ylabel("E (V)")
        a1.legend()
        qcol = "Q (mA h g-1)" if "Q (mA h g-1)" in g else "Q (mA h)"
        for sgn, col, lab in ((1, "#FF9500", "I > 0 pulses"), (-1, "#34C759", "I < 0 pulses")):
            s = g[g["sign"] == sgn]
            if len(s):
                a2.semilogy(s["E_relaxed_after (V)"], s["D (cm2 s-1)"].abs(), "o-", ms=4, color=col, label=lab)
        a2.set_xlabel("relaxed E after pulse (V)")
        a2.set_ylabel("D (cm² s⁻¹)")
        a2.legend()
        self.g_plot.draw()

    # ------------------------------------------------------------------ exports
    def _frames_curves(self):
        d = self._selected()
        if d is None or len(d) == 0:
            return {}
        kind = self.kind.currentData()
        tu = self.tunit.currentText()
        out = pd.DataFrame({f"t ({tu})": (d["t_s"] - self.ts()["t_s"].iloc[0]) / TUNITS[tu]})
        key = self.cyc_by.currentData()
        if key is not None:
            out[key] = d[key].to_numpy()
        if kind in ("E_t", "EI_t", "E_Q"):
            for k in self._electrodes(d):
                out[ENAME[k]] = d[k].to_numpy()
        if kind in ("I_t", "EI_t") and "I_mA" in d:
            out["I (mA)"] = d["I_mA"].to_numpy()
        qk = self.qsrc.currentData()
        if kind in ("E_Q", "Q_t") and qk:
            qs, qunit = self._qscale()
            out[f"Q ({qunit}) [{dict(QSOURCES)[qk]}]"] = d[qk].to_numpy() * qs
        out["during EIS"] = d["is_eis"].to_numpy()
        return {dict(PLOTS)[kind]: out}

    def _frames_dqdv(self):
        tabs = self._dqdv_tables()
        unit = "mA h g-1 V-1" if self._mass() else "mA h V-1"
        out = {}
        for e, t in tabs.items():
            t = t.rename(columns={"dQdV": f"dQ/dV ({unit})", "sign": "current sign"})
            out[f"dQdV {ENAME[e].split(' (')[0]}"] = t
        return out

    def _frames_summary(self):
        df = self._summary()
        return {"Cycle summary": df} if len(df) else {}

    def _frames_gitt(self):
        g = self._gitt()
        return {"GITT": g} if len(g) else {}

    def _frames(self):
        return [self._frames_curves, self._frames_dqdv, self._frames_summary, self._frames_gitt][
            self.view_switch.currentIndex()]()

    def _info(self):
        d = self.state.info()
        m = self._mass()
        d.update({"view": self.view_switch.currentText(), "curve plot": self.kind.currentText(),
                  "capacity source": self.qsrc.currentText(), "active mass (mg)": m if m else "not given",
                  "cycle filter": f"{self.cyc_text.text()} (by {self.cyc_by.currentText()})",
                  "EIS points hidden": self.sw_eis.isChecked(),
                  "dQ/dV": f"dV = {self.dv.value()} mV, Savitzky-Golay window {self.win.value()}, order {self.poly.value()}",
                  "cycle definition": self.first.currentText(), "energy voltage": self.cs_volt.currentText(),
                  "GITT": f"L = {self.L.text()} um, dE_t: {self.g_method.currentText()}, voltage {self.g_volt.currentText()}",
                  "references": "Savitzky & Golay, Anal. Chem. 36 (1964) 1627; Weppner & Huggins, J. Electrochem. Soc. 124 (1977) 1569"})
        return d

    def settings(self):
        return {"view": self.view_switch.currentIndex(), "kind": self.kind.currentIndex(),
                "electrodes": {k: sw.isChecked() for k, sw in self.sw_e.items()},
                "cyc_text": self.cyc_text.text(), "hide_eis": self.sw_eis.isChecked(),
                "dv": self.dv.value(), "win": self.win.value(), "poly": self.poly.value(),
                "first": self.first.currentIndex(), "L": self.L.text(), "g_method": self.g_method.currentIndex()}

    def apply_settings(self, s):
        for k, v in s.get("electrodes", {}).items():
            if k in self.sw_e:
                self.sw_e[k].setChecked(v)
        self.kind.setCurrentIndex(s.get("kind", 0))
        self.cyc_text.setText(s.get("cyc_text", "all"))
        self.sw_eis.setChecked(s.get("hide_eis", False))
        self.dv.setValue(s.get("dv", 5.0))
        self.win.setValue(s.get("win", 9))
        self.poly.setValue(s.get("poly", 2))
        self.first.setCurrentIndex(s.get("first", 0))
        self.L.setText(s.get("L", "10"))
        self.g_method.setCurrentIndex(s.get("g_method", 0))
        self.view_switch.setCurrentIndex(s.get("view", 0))

    def refresh_theme(self):
        self.redraw()
