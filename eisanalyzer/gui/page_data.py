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
        self.nyq.data_provider = lambda: {"Spectra (long format)": spectra_long(st.selected),
                                          "Nyquist (wide)": spectra_wide(st.selected, "nyquist")}
        self.bode.data_provider = lambda: {"Spectra (long format)": spectra_long(st.selected),
                                           "Bode (wide)": spectra_wide(st.selected, "bode")}

        # ---------------- inspector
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

    def redraw(self):
        st = self.state
        sp = st.selected
        if not sp:
            self.nyq.placeholder("No spectra selected")
            self.bode.placeholder("")
            return
        key = self.color_key()
        cols, vals, rng = spectrum_colors(sp, key)
        mk = "o" if self.sw_markers.isChecked() else None
        ms = 3.2 if len(sp) > 20 else 4
        lw = 0.9 if len(sp) > 20 else 1.4
        ax = self.nyq.new()
        xs, ys, labs = [], [], []
        for s, c in zip(sp, cols):
            ax.plot(s.Z.real, -s.Z.imag, marker=mk, ms=ms, lw=lw, color=c, label=f"#{s.index}")
            xs += list(s.Z.real)
            ys += list(-s.Z.imag)
            labs += [f"#{s.index} · f = {f:.4g} Hz\nZ′ = {z.real:.4g} Ω\n−Z″ = {-z.imag:.4g} Ω" for f, z in zip(s.freq, s.Z)]
        ax.set_xlabel("Z′ (Ω)")
        ax.set_ylabel("−Z″ (Ω)")
        if self.sw_equal.isChecked():
            ax.set_aspect("equal", adjustable="datalim")
        if len(sp) > 1:
            add_colorbar(self.nyq.fig, ax, key, rng)
        if self.sw_legend.isChecked() and 1 < len(sp) <= 12:
            ax.legend(ncol=2)
        self.nyq.add_hover(ax, xs, ys, labs)
        self.nyq.draw()

        a1, a2 = self.bode.new(2, 1, sharex=True)
        for s, c in zip(sp, cols):
            a1.loglog(s.freq, np.abs(s.Z), marker=mk, ms=ms * 0.85, lw=lw, color=c)
            a2.semilogx(s.freq, -np.degrees(np.angle(s.Z)), marker=mk, ms=ms * 0.85, lw=lw, color=c)
        a1.set_ylabel("|Z| (Ω)")
        a2.set_ylabel("−phase (°)")
        a2.set_xlabel("f (Hz)")
        self.bode.draw()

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
