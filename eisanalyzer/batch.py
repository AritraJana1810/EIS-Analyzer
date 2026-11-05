"""
Batch processing of many files with the same settings.

For every file: load it, split it into spectra, select spectra, apply the
frequency filter and electrode-area normalisation, then run any of
  * Lin-KK test,
  * equivalent-circuit fit (one circuit for all spectra),
  * DRT,
  * cycle summary (files with current data).
Results are returned as one table per analysis, each row tagged with the
file name, so they can be written to a single Excel workbook.
"""
from __future__ import annotations

import os
import traceback

import numpy as np
import pandas as pd

from . import io as eio
from .analysis import cycle_summary
from .circuits import Circuit
from .drt import compute_drt_batch
from .fitting import fit_many
from .kk import lin_kk


def run_batch(paths, channel="WE (Ewe/I)", selection="all", select_by="index", fmin=None, fmax=None,
              drop_inductive=False, area_cm2=None, kk=None, fit=None, drt=None, cycles=None,
              progress=None) -> dict:
    """paths: files to process.  kk / drt: keyword dicts for lin_kk / compute_drt
    (None = skip).  fit: dict(circuit, p0, lower, upper, fixed, weighting,
    nrmse_norm, propagate).  cycles: dict(first_sign, voltage, mass_mg)."""
    out = {"KK": [], "Circuit fit": [], "DRT": [], "Cycle summary": [], "Files": [], "Errors": []}
    for n, path in enumerate(paths, start=1):
        name = os.path.basename(path)
        try:
            f = eio.load_file(path)
            chans = f.available_channels()
            out["Files"].append({"file": name, "technique": f.technique, "rows": len(f.data),
                                 "channels": ", ".join(chans)})
            if cycles is not None and "time" in f.data:
                ts = eio.time_series(f)
                if "I_mA" in ts and ts["I_mA"].abs().max() > 0:
                    v = cycles.get("voltage", "E_WE_V")
                    cs = cycle_summary(ts, cycles.get("first_sign", 1), v if v in ts else "E_WE_V",
                                       cycles.get("mass_mg"))
                    if len(cs):
                        cs.insert(0, "file", name)
                        out["Cycle summary"].append(cs)
            if channel in chans and (kk is not None or fit is not None or drt is not None):
                sp = eio.split_spectra(f, channel)
                sp = eio.select_spectra(sp, selection, by=select_by)
                sp = [eio.trim_spectrum(s, fmin, fmax, drop_inductive) for s in sp]
                if area_cm2:
                    sp = [s.copy_with(s.freq, s.Z * area_cm2) for s in sp]
                sp = [s for s in sp if len(s.freq) >= 5]
                if kk is not None:
                    kkw = {k: v for k, v in kk.items() if k in ("c", "max_M", "fit_type", "add_cap")}
                    thr = kk.get("threshold_pct", 1.0)
                    for s in sp:
                        r = lin_kk(s.freq, s.Z, **kkw)
                        w = r.valid_range(thr)
                        out["KK"].append({"file": name, "spectrum #": s.index, **s.meta, "M": r.M, "mu": r.mu,
                                          "RMS residual (%)": r.rms_pct, "max |residual| (%)": r.max_pct,
                                          "pseudo chi2": r.chi2_ps, f"points > {thr:g} %": int(r.flagged(thr).sum()),
                                          "valid f_min (Hz)": w[0] if w else np.nan,
                                          "valid f_max (Hz)": w[1] if w else np.nan})
                if fit is not None and sp:
                    _, table = fit_many(Circuit(fit["circuit"]), sp, fit["p0"], fit["lower"], fit["upper"],
                                        fit.get("fixed"), fit.get("weighting", "modulus"),
                                        fit.get("nrmse_norm", "range"), fit.get("propagate", True))
                    table.insert(0, "file", name)
                    table.insert(1, "circuit", fit["circuit"])
                    out["Circuit fit"].append(table)
                if drt is not None and sp:
                    kw = dict(drt)
                    lam = kw.pop("lam", "mgcv")
                    common = kw.pop("common_lambda", True)
                    res, _ = compute_drt_batch(sp, lam=lam, common_lambda=common, **kw)
                    for s, r in zip(sp, res):
                        pk = r.peaks(0.05)
                        out["DRT"].append({"file": name, "spectrum #": s.index, **s.meta, "lambda": r.lam,
                                           "lambda method": r.lam_method, "R_inf": r.R_inf, "R_pol": r.R_pol,
                                           "L (H)": r.L, "NRMSE (%)": 100 * r.nrmse, "n peaks": len(pk),
                                           "peak tau (s)": "; ".join(f"{p['tau_peak (s)']:.3g}" for p in pk),
                                           "peak area (Ohm)": "; ".join(f"{p['area_approx (Ohm)']:.3g}" for p in pk)})
            elif channel not in chans and (kk is not None or fit is not None or drt is not None) and chans:
                out["Errors"].append({"file": name, "error": f"channel {channel} not in file ({', '.join(chans)})"})
        except Exception as e:  # noqa: BLE001
            out["Errors"].append({"file": name, "error": f"{type(e).__name__}: {e}",
                                  "detail": traceback.format_exc(limit=2)})
        if progress:
            progress(n, len(paths))
    tables = {}
    for k, v in out.items():
        if not v:
            continue
        tables[k] = pd.concat(v, ignore_index=True) if isinstance(v[0], pd.DataFrame) else pd.DataFrame(v)
    return tables
