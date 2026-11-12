"""
Comparison of DRT spectra and equivalent-circuit fits between files.

Entries are ``(label, file, spectrum #, result)`` tuples, one per compared
spectrum, where *result* is a :class:`~eisanalyzer.fitting.FitResult` or a
:class:`~eisanalyzer.drt.DRTResult`.

DRT
---
For a fair comparison all spectra should be regularised equally:
:func:`drt_common` selects lambda automatically for every compared spectrum
(all files together) and applies the *median* to all of them, exactly as the
batch DRT does within one file.  :func:`drt_peak_table` lists the peaks of
every spectrum and assigns a ``process`` number by linking peaks whose
log10(tau) agree within ``max_jump_decades`` (closest pairs first, see
:func:`eisanalyzer.drt.track_peaks`), so that e.g. the SEI peak of cell A and
cell B carry the same number.  Process numbers are a grouping aid, not an
assignment of physical meaning.

Circuit fits
------------
Parameters are only comparable between fits of the *same* circuit; the table
records the circuit of every fit and :func:`fit_param_table` refuses to mix
circuits unless asked to.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .drt import compute_drt_batch, track_peaks


# --------------------------------------------------------------------------- DRT
def drt_common(spectra, lam="mgcv", common_lambda=True, progress=None, **kw):
    """DRT of spectra from several files with one shared lambda (median of the
    per-spectrum automatic choices) when ``common_lambda`` and *lam* is a rule.

    Returns (results, per-spectrum automatic lambdas or None)."""
    return compute_drt_batch(spectra, lam=lam, common_lambda=common_lambda, progress=progress, **kw)


def drt_summary_table(entries) -> pd.DataFrame:
    rows = []
    for lab, f, idx, r in entries:
        rows.append({"label": lab, "file": f, "spectrum #": idx, "lambda": r.lam, "lambda method": r.lam_method,
                     "R_inf (Ohm)": r.R_inf, "R_pol (Ohm)": r.R_pol, "NRMSE DRT (%)": 100 * r.nrmse})
    return pd.DataFrame(rows)


def drt_peak_table(entries, prominence=0.05, max_jump_decades=0.35, min_area_frac=0.03) -> pd.DataFrame:
    """Peaks of every compared DRT, with a ``process`` number shared by peaks
    at similar tau in different spectra/files.

    Peaks holding less than ``min_area_frac`` of their spectrum's R_pol are
    omitted (as in DRT peak tracking)."""
    if not entries:
        return pd.DataFrame()
    results = [e[3] for e in entries]
    tr = track_peaks(results, x=np.arange(len(results)), max_jump_decades=max_jump_decades,
                     prominence=prominence, min_area_frac=min_area_frac)
    if tr is None or len(tr) == 0:
        return pd.DataFrame()
    rows = []
    for _, t in tr.iterrows():
        k = int(t["spectrum position"])
        lab, f, idx, r = entries[k]
        rows.append({"label": lab, "file": f, "spectrum #": idx, "process": int(t["track"]),
                     "tau_peak (s)": t["tau_peak (s)"], "f_peak (Hz)": t["f_peak (Hz)"],
                     "gamma_peak (Ohm)": t["gamma_peak (Ohm)"], "area_approx (Ohm)": t["area_approx (Ohm)"],
                     "area / R_pol (%)": 100 * t["area_approx (Ohm)"] / r.R_pol if r.R_pol > 0 else np.nan,
                     "lambda": r.lam})
    return pd.DataFrame(rows).sort_values(["process", "label"]).reset_index(drop=True)


# --------------------------------------------------------------------------- circuit fits
def circuits_of(entries) -> dict:
    """{circuit text: number of fits}, most frequent first."""
    cnt = {}
    for *_, r in entries:
        cnt[r.circuit] = cnt.get(r.circuit, 0) + 1
    return dict(sorted(cnt.items(), key=lambda kv: -kv[1]))


def fit_param_table(entries, circuit=None) -> pd.DataFrame:
    """One row per fit: label, file, spectrum #, circuit, every parameter with
    its linearised standard error, NRMSE and the parameters at a bound.

    If the fits use different circuits, *circuit* selects which to keep
    (default: the most frequent); a ValueError is raised for an unknown one."""
    if not entries:
        return pd.DataFrame()
    circs = circuits_of(entries)
    circuit = circuit or next(iter(circs))
    if circuit not in circs:
        raise ValueError(f"No fit uses circuit {circuit}")
    rows = []
    for lab, f, idx, r in entries:
        if r.circuit != circuit:
            continue
        row = {"label": lab, "file": f, "spectrum #": idx, "circuit": r.circuit}
        for n, v, e, fx in zip(r.names, r.values, r.stderr, r.fixed):
            row[n] = v
            row[n + " stderr"] = e
            row[n + " fixed"] = bool(fx)
        row["NRMSE (%)"] = 100 * r.nrmse
        row["NRMSE normalisation"] = r.nrmse_norm
        row["converged"] = r.success
        row["at bound"] = ", ".join(r.at_bound)
        rows.append(row)
    return pd.DataFrame(rows)


def fit_files(circuit, groups, p0, lower, upper, fixed, weighting="modulus", nrmse_norm="range",
              propagate=True, progress=None):
    """Fit the same circuit to the spectra of several files.

    groups: list of (file, [Spectrum, ...]).  Every file starts from *p0* (so
    no file's result biases another's); within a file each spectrum may start
    from the previous optimum (``propagate``), as in a batch fit.
    Returns {(file, spectrum #): FitResult}."""
    from .fitting import fit_many
    out = {}
    n_tot = sum(len(sp) for _, sp in groups)
    done = 0
    for f, sp in groups:
        if not sp:
            continue

        def prog(i, n, _d=done):
            if progress:
                progress(_d + i, n_tot)
        res, _ = fit_many(circuit, sp, p0, lower, upper, fixed, weighting, nrmse_norm, propagate, prog)
        for s, r in zip(sp, res):
            out[(f, s.index)] = r
        done += len(sp)
        if progress:
            progress(done, n_tot)
    return out
