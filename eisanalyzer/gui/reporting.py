"""Builds a report (PDF / Word) from what is currently computed in the app."""
from __future__ import annotations

import datetime as _dt
import os
import re

import numpy as np
import pandas as pd

from .. import __version__
from ..report import write_report
from ..results import MAX_LISTED, describe, drt_quality, fit_quality, kk_quality
from . import units


def _refs():
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(here, "METHODS.md"), os.path.join(here, "..", "..", "METHODS.md")):
        if os.path.exists(p):
            txt = open(p, encoding="utf-8").read()
            part = txt.split("## References", 1)[-1]
            refs = []
            for ln in part.splitlines():
                m = re.match(r"\s*\d+\.\s+(.*)", ln)
                if m:
                    refs.append(re.sub(r"[*_]", "", m.group(1)))
            return refs
    return []


def _own(d, common):
    """Settings of one section without the data settings already listed under Data."""
    return {k: v for k, v in d.items() if k not in common}


def _has_data(card):
    return any(ax.has_data() for ax in card.fig.axes)


def build_blocks(win, sections):
    st = win.state
    B = [("title", "EIS Analyzer report"),
         ("text", f"Generated {_dt.datetime.now():%Y-%m-%d %H:%M} with EIS Analyzer {__version__}."),
         ("heading", "Data"), ("kv", st.info())]
    if st.ef is not None and "data" in sections and st.selected:
        B += [("figure", win.data_page.nyq.fig, f"{win.data_page.nyq.title_label.text()} of the selected spectra."),
              ("figure", win.data_page.bode.fig, f"{win.data_page.bode.title_label.text()} of the selected spectra.")]
        B.append(("kv", {"spectra in this report": describe(st.selected)}))
    if "kk" in sections:
        kp = win.kk_page
        s, r = kp._shown()
        if r is not None or kp.batch.get(st.key()):
            B += [("heading", "Kramers–Kronig validation (Lin-KK)"), ("kv", kp.settings())]
            if r is not None:
                B.append(("figure", kp.resid.fig, f"Lin-KK residuals of spectrum #{s.index} (M = {r.M}, μ = {r.mu:.2f})."))
            b = kp.batch.get(st.key())
            if b:
                summ, bad = kk_quality(kp._summary(*b), kp.thr.value())
                B += [("figure", kp.trend.fig, "KK residuals across spectra."), ("kv", summ)]
                if len(bad):
                    B.append(("table", bad, f"Largest KK residuals (up to {MAX_LISTED} worst spectra)"))
    if "fit" in sections:
        fp = win.fit_page
        r = fp._shown_result()
        bf = fp._batch()
        if r is not None or bf:
            B += [("heading", "Equivalent-circuit fitting"),
                  ("kv", {"circuit": fp.circ.text if fp.circ else "", "weighting": fp.weighting.currentText(),
                          "NRMSE normalisation": fp.nnorm.currentText()})]
            if r is not None:
                B += [("figure", fp.nyq.fig, f"Fit of spectrum {r.meta.get('spectrum #', '')} "
                                              f"(NRMSE {100 * r.nrmse:.3f} %)."),
                      ("figure", fp.resid.fig, "Residuals and Bode plot of the fit."),
                      ("table", fp.res_model.df(), "Fitted parameters (± linearised standard error)")]
            if bf:
                summ, bad = fit_quality(bf["table"])
                B += [("figure", fp.trends.fig, f"Fitted parameters across spectra (circuit {bf['circuit']})."),
                      ("kv", {"circuit": bf["circuit"], **summ})]
                if len(bad):
                    B.append(("table", bad, f"Spectra that do not fit well (up to {MAX_LISTED}, highest NRMSE first)"))
            if fp.suggestions:
                B.append(("table", fp.suggestions[1].table().drop(columns=["description"]),
                          "Smart circuit suggestion (ranked by BIC)"))
    if "drt" in sections:
        dp = win.drt_page
        s, r = dp._shown()
        b = dp._batch()
        if r is not None or b:
            B += [("heading", "Distribution of relaxation times"), ("kv", _own(dp._info(), st.info()))]
            if r is not None:
                B += [("figure", dp.gamma.fig, f"DRT of spectrum #{s.index} (λ = {r.lam:.3g}, {r.lam_method})."),
                      ("figure", dp.recon.fig, "Data and DRT reconstruction.")]
            if b:
                summ, bad = drt_quality(dp._summary(), [r.lam_at_bound for r in b["results"]])
                B += [("figure", dp.overlay.fig, "DRT of all computed spectra."), ("kv", summ)]
                if len(bad):
                    B.append(("table", bad, f"DRT spectra to check (up to {MAX_LISTED})"))
                tr = dp._tracks()
                if len(tr):
                    dp.draw_tracks()
                    B.append(("figure", dp.track_plot.fig, "Tracked DRT peaks."))
    if "cycling" in sections and st.ef is not None:
        cp = win.cycling_page
        view0 = cp.view_switch.currentIndex()
        cards = [(cp.plot, "Cycling data"), (cp.dq_plot, "Differential capacity"),
                 (cp.cs_plot, "Cycle summary")]
        if cp.gitt_used:               # GITT only if the user looked at it (meaningless for other experiments)
            cards.append((cp.g_plot, "GITT"))
        added = False
        for i, (card, title) in enumerate(cards):
            cp.view_switch.setCurrentIndex(i)
            if _has_data(card):
                if not added:
                    B += [("heading", "Cycling"), ("kv", _own(cp._info(), st.info()))]
                    added = True
                B.append(("figure", card.fig, title + "."))
        cp.view_switch.setCurrentIndex(view0)
        cs = cp._summary()
        if len(cs):
            B.append(("table", cs, "Cycle summary"))
        g = cp._gitt() if cp.gitt_used else []
        if len(g):
            B.append(("table", g[["pulse", "t_start (h)", "E_relaxed_after (V)", "tau (s)", "D (cm2 s-1)",
                                  "R2 E vs sqrt(t)", "D tau / L2"]], "GITT"))
    if "compare" in sections and len(win.compare_page.chosen()) >= 2:   # a comparison needs two files
        cpg = win.compare_page
        B += [("heading", "Comparison"), ("kv", cpg._info()),
              ("figure", cpg.plot.fig, cpg.plot.title_label.text() + ".")]
        fr = cpg._frames()
        for name, cap in (("Fit parameters", "Fitted parameters of the compared spectra (± linearised standard error)"),
                          ("DRT peaks", "DRT peaks of the compared spectra"),
                          ("DRT summary", "DRT summary of the compared spectra")):
            t = fr.get(name)
            if t is not None and len(t):
                t = t[[c for c in t.columns if not c.endswith(" fixed") and c not in ("file", "NRMSE normalisation")]]
                B.append(("table", t, cap))
    B += [("heading", "Methods"),
          ("text", "Equations, validation and all settings are described in the methods section of EIS Analyzer "
                   "(Help > Methods). Impedance data were read from the original BioLogic files."),
          ("heading", "References"), ("refs", _refs())]
    # units of area-normalised data
    if units.AREA:
        B = [(b[0], units.unit_frames({"t": b[1]})["t"], *b[2:]) if b[0] == "table" else b for b in B]
    return B


def prepare_blocks(win, sections):
    """GUI-thread part of a report: collect the content and take a detached copy
    of every figure (in the light theme), to be rendered in the worker.  The result can be written by
    :func:`eisanalyzer.report.write_report` in a worker thread."""
    from ..report import FigureCopy
    prev = win.appearance
    switched = win.effective_scheme(prev) == "dark"
    if switched:                       # render figures in the light theme
        win._apply_appearance("light", save=False)
    try:
        blocks = build_blocks(win, sections)
        from PySide6.QtWidgets import QApplication
        out = []
        for b in blocks:
            if b[0] == "figure":
                b = (b[0], _copy(b[1], FigureCopy), *b[2:])
                QApplication.processEvents()          # keep the window (and progress dialog) painting
            out.append(b)
        blocks = out
    finally:
        if switched:
            win._apply_appearance(prev, save=False)
    return blocks


def _copy(fig, FigureCopy):
    """Detached copy for the worker thread; if a figure cannot be copied, it is
    rendered here instead (slower, but always correct)."""
    try:
        return FigureCopy(fig)
    except Exception:  # noqa: BLE001
        from ..report import figure_png
        return figure_png(fig)


def make_report(win, path, sections):
    """Synchronous version (self-test, scripts)."""
    write_report(path, prepare_blocks(win, sections))
    return path
