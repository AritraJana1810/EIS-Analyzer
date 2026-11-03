"""Data page: Nyquist + Bode of the selected spectra and the spectra table."""
from __future__ import annotations

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QFileDialog, QSplitter, QTableView, QAbstractItemView, QHeaderView

from .. import io as eio
from ..export import write_excel
from .common import Page, add_colorbar, spectrum_colors
from .state import META_LABELS
from .widgets import Card, PandasModel, PlotCard, Switch, button, label


def spectra_long(spectra) -> pd.DataFrame:
    rows = []
    for s in spectra:
        d = pd.DataFrame({"spectrum #": s.index, "freq (Hz)": s.freq, "Z' (Ohm)": s.Z.real, "-Z'' (Ohm)": -s.Z.imag,
                          "|Z| (Ohm)": np.abs(s.Z), "phase (deg)": np.degrees(np.angle(s.Z))})
        for k in ("cycle number", "Ewe_V", "Ece_V", "time_h", "Q_cum_mAh"):
            if k in s.meta:
                d.insert(1, k, s.meta[k])
        rows.append(d)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def spectra_wide(spectra, what="nyquist") -> pd.DataFrame:
    cols = {}
    for s in spectra:
        if what == "nyquist":
            cols[f"#{s.index} freq (Hz)"] = s.freq
            cols[f"#{s.index} Z' (Ohm)"] = s.Z.real
            cols[f"#{s.index} -Z'' (Ohm)"] = -s.Z.imag
        else:
            cols[f"#{s.index} freq (Hz)"] = s.freq
            cols[f"#{s.index} |Z| (Ohm)"] = np.abs(s.Z)
            cols[f"#{s.index} -phase (deg)"] = -np.degrees(np.angle(s.Z))
    n = max((len(v) for v in cols.values()), default=0)
    return pd.DataFrame({k: np.r_[v, np.full(n - len(v), np.nan)] for k, v in cols.items()})


class DataPage(Page):
    def __init__(self, state):
        super().__init__(state)
        st = self.state
        # ---------------- content
        vsplit = QSplitter(Qt.Vertical)
        hsplit = QSplitter(Qt.Horizontal)
        self.nyq = PlotCard("Nyquist")
        self.bode = PlotCard("Bode")
        hsplit.addWidget(self.nyq)
        hsplit.addWidget(self.bode)
        hsplit.setSizes([600, 480])
        hsplit.setHandleWidth(12)
        self.table_card = Card("Spectra in file")
        self.table = QTableView()
        self.model = PandasModel()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.doubleClicked.connect(lambda idx: st.set_current(int(self.model.df().iat[idx.row(), 0])))
        self.table_card.vbox.addWidget(self.table)
        vsplit.addWidget(hsplit)
        vsplit.addWidget(self.table_card)
        vsplit.setSizes([620, 240])
        vsplit.setHandleWidth(12)
        self.content.addWidget(vsplit, 1)

        for card in (self.nyq, self.bode):
            card.info_provider = st.info
        self.nyq.data_provider = lambda: self._frames("nyq")
        self.bode.data_provider = lambda: self._frames("bode")

        # ---------------- inspector
        self.section("Plots")
        self.inspector.addWidget(label("Left plot", "secondary"))
        self.nyq_mode = QComboBox()
        self.nyq_mode.addItem("Nyquist impedance  (−Z″ vs Z′)", "Z")
        self.nyq_mode.addItem("Nyquist admittance  (Y″ vs Y′)", "Y")
        self.inspector.addWidget(self.nyq_mode)
        self.inspector.addWidget(label("Right plot", "secondary"))
        self.bode_mode = QComboBox()
        self.bode_mode.addItem("Bode impedance  (|Z|, phase vs f)", "Z")
        self.bode_mode.addItem("Bode admittance  (|Y|, phase vs f)", "Y")
        self.bode_mode.addItem("Black impedance  (|Z| vs phase)", "black")
        self.inspector.addWidget(self.bode_mode)
        self.sw_overlay = Switch("Compare WE, CE and Cell (current spectrum)", False)
        self.sw_overlay.setToolTip("Overlays all impedance channels recorded in the file for the spectrum selected "
                                   "in the sidebar (3-electrode cells: Z_cell = Z_WE + Z_CE).")
        self.inspector.addWidget(self.sw_overlay)
        for w in (self.nyq_mode, self.bode_mode):
            w.currentIndexChanged.connect(self.redraw)
        self.sw_overlay.toggled.connect(self.redraw)
        st.currentChanged.connect(lambda: self.sw_overlay.isChecked() and self.redraw())

        self.section("Display")
        self.inspector.addWidget(label("Colour spectra by", "secondary"))
        self.color_by = QComboBox()
        self.inspector.addWidget(self.color_by)
        self.sw_markers = Switch("Show markers", True)
        self.sw_equal = Switch("Equal axis scaling (Nyquist)", True)
        self.sw_legend = Switch("Legend (≤ 12 spectra)", True)
        for w in (self.sw_markers, self.sw_equal, self.sw_legend):
            self.inspector.addWidget(w)
            w.toggled.connect(self.redraw)
        self.color_by.currentIndexChanged.connect(self.redraw)

        self.section("Export")
        self.inspector.addWidget(label("Selected spectra with their metadata, in long and wide formats.", "secondary", wrap=True))
        b = button("Export Selected Spectra…", "ph.table")
        b.clicked.connect(self.export_spectra)
        self.inspector.addWidget(b)

        self.section("Checks")
        self.checks = label("", "secondary", wrap=True)
        self.inspector.addWidget(self.checks)

        self.section("File")
        self.file_info = label("", "secondary", wrap=True)
        self.file_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.inspector.addWidget(self.file_info)
        self.finish_inspector()

        st.spectraChanged.connect(self.on_spectra)

    # ------------------------------------------------------------------
    def on_spectra(self):
        st = self.state
        keys = st.meta_keys()
        cur = self.color_by.currentData()
        self.color_by.blockSignals(True)
        self.color_by.clear()
        for k in keys:
            self.color_by.addItem(META_LABELS.get(k, k), k)
        i = self.color_by.findData(cur)
        self.color_by.setCurrentIndex(i if i >= 0 else 0)
        self.color_by.blockSignals(False)
        tbl = eio.spectra_table(st.spectra_all) if st.spectra_all else pd.DataFrame()
        if len(tbl):
            sel = {s.index for s in st.selected}
            tbl.insert(1, "selected", tbl["spectrum #"].isin(sel))
        self.model.set_df(tbl)
        from ..io import spectrum_warnings
        msgs = []
        for s in st.selected:
            for wmsg in spectrum_warnings(s):
                msgs.append(f"#{s.index}: {wmsg}")
        if st.ef is not None:
            msgs += [f"{ch}: {n}" for ch, n in st.ef.channel_notes().items() if ch == st.channel]
        self.checks.setObjectName("warning" if msgs else "ok")
        self.checks.setText("\n\n".join("⚠ " + m for m in msgs[:6]) + (f"\n\n… and {len(msgs) - 6} more" if len(msgs) > 6 else "")
                            if msgs else "✓ No plausibility issues detected in the selected spectra.")
        self.checks.style().unpolish(self.checks)
        self.checks.style().polish(self.checks)
        ef = st.ef
        if ef is not None:
            wrapped = st.active.replace("_", "_\u200b")
            self.file_info.setText(f"{wrapped}\nTechnique: {ef.technique or '?'}\n"
                                   f"Rows: {len(ef.data):,}\nSpectra: {len(st.spectra_all)}\n"
                                   f"Channels: {', '.join(ef.available_channels())}")
        self.redraw()

    def color_key(self):
        return self.color_by.currentData() or "spectrum #"

    # ------------------------------------------------------------------
    CH_STYLE = {"WE (Ewe/I)": ("#007AFF", "-"), "CE (Ece/I)": ("#34C759", "--"), "Cell (WE-CE)": ("#AF52DE", ":")}

    def _curves(self):
        """List of (label, colour, linestyle, freq, Z) to draw."""
        st = self.state
        if self.sw_overlay.isChecked() and st.current is not None and st.ef is not None:
            out = []
            for ch in st.ef.available_channels():
                sp = eio.split_spectra(st.ef, ch, st.split_method)
                s = next((x for x in sp if x.index == st.current.index), None)
                if s is None:
                    continue
                s = eio.trim_spectrum(s, st.fmin, st.fmax, st.drop_inductive)
                c, ls = self.CH_STYLE.get(ch, ("#8E8E93", "-"))
                out.append((f"#{s.index} {ch}", c, ls, s.freq, s.Z))
            return out, None, None
        sp = st.selected
        cols, vals, rng = spectrum_colors(sp, self.color_key())
        return [(f"#{s.index}", c, "-", s.freq, s.Z) for s, c in zip(sp, cols)], vals, rng

    @staticmethod
    def _nyq_xy(Z, mode):
        if mode == "Y":
            Y = eio.admittance(Z)
            return Y.real, Y.imag
        return Z.real, -Z.imag

    @staticmethod
    def _bode_xy(Z, mode):
        if mode == "Y":
            Y = eio.admittance(Z)
            return np.abs(Y), np.degrees(np.angle(Y))
        return np.abs(Z), -np.degrees(np.angle(Z))

    def redraw(self):
        st = self.state
        curves, vals, rng = self._curves()
        if not curves:
            self.nyq.placeholder("No spectra selected")
            self.bode.placeholder("")
            return
        overlay = vals is None
        key = self.color_key()
        nm, bm = self.nyq_mode.currentData(), self.bode_mode.currentData()
        n = len(curves)
        mk = "o" if self.sw_markers.isChecked() else None
        ms = 3.2 if n > 20 else 4
        lw = 0.9 if n > 20 else 1.4
        ax = self.nyq.new()
        xs, ys, labs = [], [], []
        unit = "S" if nm == "Y" else "Ω"
        for lab, c, ls, f, Z in curves:
            x, y = self._nyq_xy(Z, nm)
            ax.plot(x, y, marker=mk, ms=ms, lw=lw, color=c, ls=ls, label=lab)
            xs += list(x)
            ys += list(y)
            q = "Y" if nm == "Y" else "Z"
            labs += [f"{lab} · f = {fi:.4g} Hz\n{q}′ = {xi:.4g} {unit}\n{'' if nm == 'Y' else '−'}{q}″ = {yi:.4g} {unit}"
                     for fi, xi, yi in zip(f, x, y)]
        ax.set_xlabel("Y′ (S)" if nm == "Y" else "Z′ (Ω)")
        ax.set_ylabel("Y″ (S)" if nm == "Y" else "−Z″ (Ω)")
        if self.sw_equal.isChecked():
            ax.set_aspect("equal", adjustable="datalim")
        if not overlay and n > 1:
            add_colorbar(self.nyq.fig, ax, key, rng)
        if overlay or (self.sw_legend.isChecked() and 1 < n <= 12):
            ax.legend(ncol=1 if overlay else 2)
        self.nyq.add_hover(ax, xs, ys, labs)
        self.nyq.setTitle("Nyquist admittance" if nm == "Y" else "Nyquist impedance")
        self.nyq.draw()

        if bm == "black":
            ax = self.bode.new()
            for lab, c, ls, f, Z in curves:
                ax.semilogy(-np.degrees(np.angle(Z)), np.abs(Z), marker=mk, ms=ms * 0.85, lw=lw, color=c, ls=ls,
                            label=lab)
            ax.set_xlabel("−phase(Z) (°)")
            ax.set_ylabel("|Z| (Ω)")
            if overlay:
                ax.legend()
            self.bode.setTitle("Black impedance")
        else:
            a1, a2 = self.bode.new(2, 1, sharex=True)
            for lab, c, ls, f, Z in curves:
                mag, ph = self._bode_xy(Z, bm)
                a1.loglog(f, mag, marker=mk, ms=ms * 0.85, lw=lw, color=c, ls=ls, label=lab)
                a2.semilogx(f, ph, marker=mk, ms=ms * 0.85, lw=lw, color=c, ls=ls)
            a1.set_ylabel("|Y| (S)" if bm == "Y" else "|Z| (Ω)")
            a2.set_ylabel("phase(Y) (°)" if bm == "Y" else "−phase(Z) (°)")
            a2.set_xlabel("f (Hz)")
            if overlay:
                a1.legend()
            self.bode.setTitle("Bode admittance" if bm == "Y" else "Bode impedance")
        self.bode.draw()

    def _frames(self, which):
        """Exactly what is plotted, as a long table (one row per point) plus the
        spectrum metadata."""
        curves, _, _ = self._curves()
        if not curves:
            return {}
        rows = []
        nm, bm = self.nyq_mode.currentData(), self.bode_mode.currentData()
        for lab, c, ls, f, Z in curves:
            d = pd.DataFrame({"curve": lab, "freq (Hz)": f})
            if which == "nyq":
                x, y = self._nyq_xy(Z, nm)
                if nm == "Y":
                    d["Y' (S)"], d["Y'' (S)"] = x, y
                else:
                    d["Z' (Ohm)"], d["-Z'' (Ohm)"] = x, y
            elif bm == "black":
                d["-phase(Z) (deg)"], d["|Z| (Ohm)"] = -np.degrees(np.angle(Z)), np.abs(Z)
            else:
                mag, ph = self._bode_xy(Z, bm)
                if bm == "Y":
                    d["|Y| (S)"], d["phase(Y) (deg)"] = mag, ph
                else:
                    d["|Z| (Ohm)"], d["-phase(Z) (deg)"] = mag, ph
            rows.append(d)
        title = self.nyq.title_label.text() if which == "nyq" else self.bode.title_label.text()
        out = {title: pd.concat(rows, ignore_index=True)}
        if not self.sw_overlay.isChecked():
            out["Spectrum metadata"] = eio.spectra_table(self.state.selected)
        return out

    def export_spectra(self):
        st = self.state
        if not st.selected:
            return
        fn, _ = QFileDialog.getSaveFileName(self, "Export spectra", f"{(st.active or 'spectra').rsplit('.', 1)[0]}_spectra.xlsx",
                                            "Excel workbook (*.xlsx)")
        if fn:
            write_excel(fn if fn.endswith(".xlsx") else fn + ".xlsx",
                        {"Spectra (long format)": spectra_long(st.selected),
                         "Nyquist (wide)": spectra_wide(st.selected, "nyquist"),
                         "Bode (wide)": spectra_wide(st.selected, "bode"),
                         "Spectrum metadata": eio.spectra_table(st.selected)}, st.info())
