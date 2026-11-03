"""Cycling page: voltage / current / capacity in the time domain, for every
electrode (WE, CE) and the full cell, as recorded by EC-Lab."""
from __future__ import annotations

import numpy as np
import pandas as pd
from PySide6.QtWidgets import QComboBox, QLineEdit

from .. import io as eio
from .common import Page, add_colorbar
from .widgets import PlotCard, SegmentedControl, Switch, label

PLOTS = [("E_t", "Voltage vs time"), ("I_t", "Current vs time"), ("EI_t", "Voltage & current vs time"),
         ("E_Q", "Voltage vs capacity"), ("Q_t", "Capacity vs time")]
ELECTRODES = [("E_WE_V", "WE  (Ewe)"), ("E_CE_V", "CE  (Ece)"), ("E_Cell_V", "Cell  (Ewe − Ece)")]
QSOURCES = [("Q_half_mAh", "Per half cycle (charge / discharge)"), ("Q_int_mAh", "Cumulative ∫ I dt (computed)"),
            ("Q_file_mAh", "Cumulative (Q − Qo) as recorded by EC-Lab")]
TUNITS = {"s": 1.0, "min": 60.0, "h": 3600.0}
ECOLORS = {"E_WE_V": "#007AFF", "E_CE_V": "#34C759", "E_Cell_V": "#AF52DE"}
MAX_POINTS = 150_000


class CyclingPage(Page):
    def __init__(self, state, status):
        super().__init__(state)
        self.status = status
        self._ts = None
        self._ts_key = None
        self.info = label("", "secondary", wrap=True)
        self.content.addWidget(self.info)
        self.plot = PlotCard("Cycling data", min_height=480)
        self.content.addWidget(self.plot, 1)
        self.plot.data_provider = self._frames
        self.plot.info_provider = self._info

        self.section("Plot")
        self.kind = QComboBox()
        for k, t in PLOTS:
            self.kind.addItem(t, k)
        self.inspector.addWidget(self.kind)

        self.section("Electrode")
        self.sw_e = {}
        for k, t in ELECTRODES:
            sw = Switch(t, k == "E_WE_V")
            self.sw_e[k] = sw
            self.inspector.addWidget(sw)
        self.e_note = label("", "tertiary", wrap=True)
        self.inspector.addWidget(self.e_note)

        self.section("Capacity")
        self.qsrc = QComboBox()
        self.inspector.addWidget(self.qsrc)
        self.inspector.addWidget(label("Active mass (mg), empty = absolute capacity", "secondary"))
        self.mass = QLineEdit()
        self.mass.setPlaceholderText("e.g. 15.5  →  mA h g⁻¹")
        self.inspector.addWidget(self.mass)
        self.q_note = label("", "tertiary", wrap=True)
        self.inspector.addWidget(self.q_note)

        self.section("Cycles")
        self.cyc_by = QComboBox()
        self.inspector.addWidget(self.cyc_by)
        self.cyc_text = QLineEdit("all")
        self.cyc_text.setPlaceholderText("all · 1 · 1,3 · 2-10 · 1-100:10")
        self.inspector.addWidget(self.cyc_text)
        self.sw_colour = Switch("Colour by cycle", True)
        self.inspector.addWidget(self.sw_colour)
        self.sw_eis = Switch("Hide points recorded during EIS", False)
        self.sw_eis.setToolTip("Rows that belong to impedance measurements (freq > 0) are removed from the plot.")
        self.inspector.addWidget(self.sw_eis)
        self.cyc_msg = label("", "secondary", wrap=True)
        self.inspector.addWidget(self.cyc_msg)

        self.section("Time axis")
        self.tunit = SegmentedControl(["s", "min", "h"])
        self.tunit.setCurrentIndex(2, emit=False)
        self.inspector.addWidget(self.tunit)
        self.finish_inspector()

        for w in [self.kind, self.qsrc, self.cyc_by]:
            w.currentIndexChanged.connect(self.redraw)
        for sw in list(self.sw_e.values()) + [self.sw_colour, self.sw_eis]:
            sw.toggled.connect(self.redraw)
        self.tunit.currentChanged.connect(self.redraw)
        self.cyc_text.editingFinished.connect(self.redraw)
        self.mass.editingFinished.connect(self.redraw)
        state.spectraChanged.connect(self.on_file)

    # ------------------------------------------------------------------
    def ts(self):
        st = self.state
        if st.ef is None:
            return None
        if self._ts_key != st.active:
            self.mass.clear()  # active mass belongs to a specific cell
            try:
                self._ts = eio.time_series(st.ef)
            except Exception as e:  # noqa: BLE001
                self._ts = None
                self.info.setText(f"No time-domain data: {e}")
            self._ts_key = st.active
        return self._ts

    def on_file(self):
        ts = self.ts()
        if ts is None:
            self.redraw()
            return
        avail = [k for k, _ in ELECTRODES if k in ts]
        for k, sw in self.sw_e.items():
            sw.setEnabled(k in avail)
            if k not in avail:
                sw.blockSignals(True)
                sw.setChecked(False)
                sw.blockSignals(False)
        if not any(self.sw_e[k].isChecked() for k in avail) and avail:
            self.sw_e[avail[0]].blockSignals(True)
            self.sw_e[avail[0]].setChecked(True)
            self.sw_e[avail[0]].blockSignals(False)
        notes = self.state.ef.channel_notes()
        self.e_note.setText("Only the WE potential was recorded in this file." if avail == ["E_WE_V"] else
                            ("⚠ CE potential ≈ 0: the counter electrode was probably tied to the reference "
                             "(2-electrode set-up)." if "CE (Ece/I)" in notes else ""))
        for combo, items in ((self.qsrc, [(k, t) for k, t in QSOURCES if k in ts]),
                             (self.cyc_by, [(c, f"EC-Lab {c}") for c in ("cycle number", "half cycle", "z cycle", "Ns")
                                            if c in ts])):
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
        tech = self.state.ef.technique or "?"
        dur = (ts["t_s"].iloc[-1] - ts["t_s"].iloc[0]) / 3600
        self.info.setText(f"{self.state.active} · technique {tech} · {len(ts):,} points · {dur:.2f} h")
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
        if key is not None:
            self.cyc_msg.setText(f"{n:,} points · {ts.loc[m, key].nunique()} {key} value(s)")
        else:
            self.cyc_msg.setText(f"{n:,} points")
        self._restyle(self.cyc_msg)
        return ts.loc[m]

    @staticmethod
    def _restyle(w):
        w.style().unpolish(w)
        w.style().polish(w)

    def _qscale(self):
        try:
            mg = float(self.mass.text().replace(",", "."))
            if mg > 0:
                return 1000.0 / mg, "mA h g⁻¹"
        except ValueError:
            pass
        return 1.0, "mA h"

    def redraw(self):
        d = self._selected()
        if d is None or len(d) == 0:
            self.plot.placeholder("No time-domain data for this file / selection")
            return
        kind = self.kind.currentData()
        tu = self.tunit.currentText()
        t = (d["t_s"] - (self.ts()["t_s"].iloc[0])) / TUNITS[tu]
        es = [k for k, sw in self.sw_e.items() if sw.isChecked() and k in d]
        step = max(1, len(d) // MAX_POINTS)
        dd = d.iloc[::step]
        tt = t.iloc[::step]
        qk = self.qsrc.currentData()
        qs, qunit = self._qscale()
        self.q_note.setText({"Q_half_mAh": "Charge within each half cycle (resets at every charge/discharge switch).",
                             "Q_int_mAh": "Cumulative ∫ I dt from the start of the file (net charge).",
                             "Q_file_mAh": "As recorded by EC-Lab; note that some techniques (e.g. looped GEIS) "
                                           "reset this counter."}.get(qk, ""))
        if kind in ("E_t", "I_t", "Q_t"):
            ax = self.plot.new()
            if kind == "E_t":
                for k in es:
                    ax.plot(tt, dd[k], lw=1.2, color=ECOLORS[k], label=dict(ELECTRODES)[k].replace("  ", " "))
                ax.set_ylabel("E (V)")
                if len(es) > 1:
                    ax.legend()
            elif kind == "I_t":
                ax.plot(tt, dd["I_mA"], lw=1.2, color="#FF9500")
                ax.set_ylabel("I (mA)")
            else:
                if qk:
                    ax.plot(tt, dd[qk] * qs, lw=1.2, color="#5856D6")
                ax.set_ylabel(f"Q ({qunit})")
            ax.set_xlabel(f"t ({tu})")
        elif kind == "EI_t":
            ax = self.plot.new()
            for k in es:
                ax.plot(tt, dd[k], lw=1.2, color=ECOLORS[k], label=dict(ELECTRODES)[k].replace("  ", " "))
            ax.set_ylabel("E (V)")
            ax.set_xlabel(f"t ({tu})")
            ax2 = ax.twinx()
            ax2.plot(tt, dd["I_mA"], lw=1.0, color="#FF9500", alpha=0.85, label="I")
            ax2.set_ylabel("I (mA)", color="#FF9500")
            ax2.tick_params(axis="y", colors="#FF9500")
            ax2.grid(False)
            ax2.spines["right"].set_visible(True)
            h1, l1 = ax.get_legend_handles_labels()
            h2, l2 = ax2.get_legend_handles_labels()
            ax.legend(h1 + h2, l1 + l2, loc="best")
        else:  # E vs Q
            ax = self.plot.new()
            if not qk:
                ax.text(0.5, 0.5, "No current data → no capacity", transform=ax.transAxes, ha="center")
            else:
                key = self.cyc_by.currentData()
                by_cycle = self.sw_colour.isChecked() and key is not None
                if by_cycle:
                    import matplotlib as mpl
                    vals = np.sort(d[key].unique())
                    cmap = mpl.colormaps["viridis"]
                    for j, v in enumerate(vals):
                        seg = d[d[key] == v].iloc[::step]
                        c = cmap(0.05 + 0.9 * j / max(len(vals) - 1, 1))
                        for e in es:
                            ax.plot(seg[qk] * qs, seg[e], lw=1.2, color=c,
                                    ls={"E_WE_V": "-", "E_CE_V": "--", "E_Cell_V": ":"}[e])
                    if len(vals) > 1:
                        add_colorbar(self.plot.fig, ax, key, (float(vals.min()), float(vals.max())))
                else:
                    for e in es:
                        ax.plot(dd[qk] * qs, dd[e], lw=1.2, color=ECOLORS[e],
                                label=dict(ELECTRODES)[e].replace("  ", " "))
                    if len(es) > 1:
                        ax.legend()
                ax.set_xlabel(f"Q ({qunit})")
                ax.set_ylabel("E (V)")
                if by_cycle and len(es) > 1:
                    ax.set_title("solid: WE · dashed: CE · dotted: Cell", loc="left", fontsize=8.5)
        self.plot.setTitle(dict(PLOTS)[kind])
        self.plot.draw()

    # ------------------------------------------------------------------
    def _frames(self):
        """Exactly the plotted series (all points, no decimation)."""
        d = self._selected()
        if d is None or len(d) == 0:
            return {}
        kind = self.kind.currentData()
        tu = self.tunit.currentText()
        out = pd.DataFrame({f"t ({tu})": (d["t_s"] - self.ts()["t_s"].iloc[0]) / TUNITS[tu]})
        key = self.cyc_by.currentData()
        if key is not None:
            out[key] = d[key].to_numpy()
        es = [k for k, sw in self.sw_e.items() if sw.isChecked() and k in d]
        names = {"E_WE_V": "E WE (V)", "E_CE_V": "E CE (V)", "E_Cell_V": "E Cell = Ewe-Ece (V)"}
        if kind in ("E_t", "EI_t", "E_Q"):
            for k in es:
                out[names[k]] = d[k].to_numpy()
        if kind in ("I_t", "EI_t") and "I_mA" in d:
            out["I (mA)"] = d["I_mA"].to_numpy()
        qk = self.qsrc.currentData()
        if kind in ("E_Q", "Q_t") and qk:
            qs, qunit = self._qscale()
            out[f"Q ({qunit}) [{dict(QSOURCES)[qk]}]"] = d[qk].to_numpy() * qs
        out["during EIS"] = d["is_eis"].to_numpy()
        return {dict(PLOTS)[kind]: out}

    def _info(self):
        d = self.state.info()
        qs, qunit = self._qscale()
        d.update({"plot": self.kind.currentText(), "capacity source": self.qsrc.currentText(),
                  "capacity unit": qunit, "active mass (mg)": self.mass.text() or "not given",
                  "cycle filter": f"{self.cyc_text.text()} (by {self.cyc_by.currentText()})",
                  "EIS points hidden": self.sw_eis.isChecked()})
        return d

    def refresh_theme(self):
        self.redraw()
