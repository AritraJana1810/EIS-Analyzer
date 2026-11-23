"""What File ▸ Export writes, made visible before it is written.

Every result available for the active file and channel becomes a *section*
(spectra, circuit fit, KK, DRT, cycling ...) with a plain-language description
of the spectra it covers, split into charge / discharge / rest.  Analyses that
were not run, and gaps such as "charge spectra fitted, discharge spectra not",
are listed as warnings.  The user ticks the sections to export; the workbook
gets an "Export contents" sheet with the same list.
"""
from __future__ import annotations

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout

from .. import io as eio
from ..results import describe, step_name
from .widgets import button, label, primary_button, section_header


def _metas(items):
    """meta dicts of Spectrum objects or of (index, meta) pairs"""
    return [it.meta if hasattr(it, "meta") else it[1] for it in items]


def _directions(items):
    return {m.get("direction") for m in _metas(items) if m.get("direction") is not None}


def _gap(done, all_spectra, what):
    """Warning if the file has charge and discharge spectra but *done* covers
    only some directions."""
    have = _directions(all_spectra)
    if len(have) < 2:
        return ""
    got = _directions(done)
    missing = [eio.DIRECTION_NAMES[d] for d in sorted(have - got, reverse=True)]
    return f"{what}: no {' or '.join(missing)} spectra" if missing and got else ""


def _current_label(s):
    sn = step_name(s.meta) if s is not None else ""
    return f"spectrum #{s.index}" + (f" ({sn})" if sn else "")


def build_sections(win) -> tuple[list[dict], list[str]]:
    """Returns (sections, warnings).  A section: title, detail, sheets, checked."""
    st = win.state
    key = st.key()
    allsp = st.spectra_all
    sec, warn = [], []

    def add(title, detail, sheets, checked=True):
        sheets = {k: v for k, v in sheets.items() if v is not None and len(v)}
        if sheets:
            sec.append({"title": title, "detail": detail, "sheets": sheets, "checked": checked})
        return bool(sheets)

    # --- measured spectra
    from .page_data import spectra_long
    if st.selected:
        add("Spectra (measured data)", describe(st.selected),
            {"Spectra (long format)": spectra_long(st.selected), "Spectrum metadata": eio.spectra_table(st.selected)})
        g = _gap(st.selected, allsp, "Selected spectra")
        if g:
            warn.append(g + " (change “Select by” in the sidebar to include them)")

    # --- circuit fit
    fp = win.fit_page
    fb = st.fit_batch.get(key)
    if fb:
        fitted = [(r.meta.get("spectrum #"), r.meta) for r in fb["results"]]
        add(f"Circuit fit, batch ({fb['circuit']})", describe(fitted), {"Circuit fit (batch)": fb["table"]})
        g = _gap(fitted, allsp, "Circuit fit")
        if g:
            warn.append(g + " have been fitted")
    cur = fp._frames_current()
    r = fp._shown_result()
    if r is not None:
        add(f"Circuit fit, current spectrum ({r.circuit})", _current_label(st.current),
            {f"Fit current {k}": v for k, v in cur.items() if k != "Data"} | {"Fit current Data": cur.get("Data")})
    if not fb and r is None:
        warn.append("Circuit fit: not run for this file and channel (nothing exported)")

    # --- KK
    kp = win.kk_page
    kb = kp.batch.get(key)
    if kb:
        add("Kramers–Kronig, batch", describe(kb[0]), kp._frames_batch())
        g = _gap(kb[0], allsp, "KK test")
        if g:
            warn.append(g + " have been tested")
    ks, kr = kp._shown()
    if kr is not None:
        add("Kramers–Kronig, current spectrum", _current_label(ks),
            {f"KK current {k}": v for k, v in kp._frames_single().items()})
    if not kb and kr is None:
        warn.append("Kramers–Kronig: not run for this file and channel (nothing exported)")

    # --- DRT
    dp = win.drt_page
    db = st.drt_batch.get(key)
    if db:
        add("DRT, batch", describe(db["spectra"]), {f"DRT batch {k}": v for k, v in dp._frames_batch().items()})
        g = _gap(db["spectra"], allsp, "DRT")
        if g:
            warn.append(g + " have been computed")
    ds, dr = dp._shown()
    if dr is not None:
        add("DRT, current spectrum", _current_label(ds),
            {f"DRT current {k}": v for k, v in dp._frames_single().items()})
    if not db and dr is None:
        warn.append("DRT: not computed for this file and channel (nothing exported)")

    # --- cycling (each view, not only the one on screen)
    cp = win.cycling_page
    for title, fn, pre in (("Cycling: plotted curve", cp._frames_curves, "Cycling "),
                           ("Cycling: dQ/dV", cp._frames_dqdv, "Cycling "),
                           ("Cycling: cycle summary", cp._frames_summary, "Cycling "),
                           ("Cycling: GITT", cp._frames_gitt, "Cycling ")):
        try:
            fr = fn()
        except Exception:  # noqa: BLE001 - e.g. no current data in this file
            fr = {}
        if fr:
            detail = ", ".join(f"{k} ({len(v)} rows)" for k, v in fr.items())
            add(title, detail, {pre + k: v for k, v in fr.items()}, checked=title != "Cycling: GITT")
    return sec, warn


def contents_table(sections, chosen) -> pd.DataFrame:
    return pd.DataFrame([{"section": s["title"], "exported": "yes" if s["title"] in chosen else "no (unticked)",
                          "contents": s["detail"], "sheets": "; ".join(s["sheets"])} for s in sections])


class ExportDialog(QDialog):
    """Shows every section that can be exported; returns the ticked ones."""

    def __init__(self, win, sections, warnings):
        super().__init__(win)
        self.setWindowTitle("Export — contents")
        self.resize(760, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        st = win.state
        lay.addWidget(label(f"File: {st.active}   ·   channel: {st.channel}   ·   spectra in file: "
                            f"{describe(st.spectra_all)}", "secondary", wrap=True))
        lay.addWidget(section_header("Will be exported (untick to leave out)"))
        self.list = QListWidget()
        for s in sections:
            it = QListWidgetItem(f"{s['title']}\n     {s['detail']}\n     sheets: {', '.join(s['sheets'])}")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if s["checked"] else Qt.Unchecked)
            it.setData(Qt.UserRole, s["title"])
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        if warnings:
            lay.addWidget(section_header("Check before exporting"))
            self.warn = label("\n".join("⚠ " + w for w in warnings), "warning", wrap=True)
            lay.addWidget(self.warn)
        lay.addWidget(label("An “Export contents” sheet with this list is added to the workbook.", "tertiary"))
        row = QHBoxLayout()
        row.addStretch(1)
        c = button("Cancel")
        c.clicked.connect(self.reject)
        ok = primary_button("Export…", "ph.export")
        ok.clicked.connect(self.accept)
        row.addWidget(c)
        row.addWidget(ok)
        lay.addLayout(row)

    def chosen(self):
        return {self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked}
