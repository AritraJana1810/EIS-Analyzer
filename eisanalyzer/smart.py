"""
"Smart" equivalent-circuit suggestion.

1. Structure hints from the data
   * number of DRT peaks (mGCV-regularised DRT)  ->  number of R||CPE arcs
   * low-frequency behaviour: phase of the lowest-frequency points
       > ~70 deg rising -> blocking / reflective diffusion (Wo or series CPE)
       ~45 deg          -> semi-infinite / transmissive diffusion (W, Ws)
   * inductive points at high frequency (-Z'' < 0) -> series L
2. A family of candidate circuits around those hints is fitted by CNLS with
   several starting points (initial values derived from the DRT peaks:
   R_k = peak area, Q_k = tau_k^a / R_k).
3. Candidates are ranked by the Bayesian information criterion

        BIC = n ln(S/n) + k ln n        (S = weighted residual sum of squares,
                                         n = 2N residuals, k = free parameters)

   and the Akaike information criterion AIC = n ln(S/n) + 2k is reported too.
   Fits that did not converge, hit a bound, or have parameters with relative
   standard error > 100 % are flagged as poorly determined and ranked after the
   well-determined ones.

A good statistical score does not prove a circuit is physically right: the
ranking is a recommendation that the user must judge (e.g. against the DRT,
SOC dependence, three-electrode data).

References
  H. Akaike, IEEE Trans. Autom. Control 19 (1974) 716-723.
  G. Schwarz, Ann. Stat. 6 (1978) 461-464.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .circuits import Circuit
from .drt import compute_drt
from .fitting import fit_circuit


@dataclass
class Suggestion:
    circuit: str
    k: int
    nrmse: float
    S: float
    aic: float
    bic: float
    flags: list
    result: object
    description: str = ""

    @property
    def well_determined(self):
        return not self.flags


@dataclass
class SmartReport:
    hints: dict
    suggestions: list = field(default_factory=list)

    def table(self):
        best = min((s.bic for s in self.suggestions), default=0)
        rows = []
        for i, s in enumerate(self.suggestions, 1):
            rows.append({"rank": i, "circuit": s.circuit, "description": s.description, "free params": s.k,
                         "NRMSE (%)": 100 * s.nrmse, "BIC": s.bic, "ΔBIC": s.bic - best, "AIC": s.aic,
                         "flags": "; ".join(s.flags) if s.flags else "OK"})
        return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
def _tail_angle(z, nlow):
    """Angle (deg) of the low-frequency Nyquist tail: slope of -Z'' vs Z' over
    the last *nlow* points (45 deg ~ semi-infinite diffusion, ~90 deg ~ blocking,
    < 0 deg ~ arc closing onto the real axis)."""
    x, y = z.real[-nlow:], -z.imag[-nlow:]
    if np.ptp(x) < 1e-12:
        return 90.0
    slope = np.polyfit(x, y, 1)[0]
    ang = float(np.degrees(np.arctan(slope)))
    if x[-1] < x[0]:  # tail bending backwards
        ang = 180 - ang if ang > 0 else ang
    return ang


def structure_hints(freq, Z, drt_kwargs=None) -> dict:
    o = np.argsort(freq)[::-1]
    f, z = np.asarray(freq)[o], np.asarray(Z)[o]
    inductive = bool(np.any(z.imag > 0))
    cap = z.imag < 0
    fc, zc = f[cap], z[cap]
    r = compute_drt(fc, zc, **(drt_kwargs or {"lam": "mgcv"}))
    nlow = max(4, len(fc) // 10)
    ang = _tail_angle(zc, nlow)
    if ang > 65:
        tail = "blocking"
    elif ang > 25:
        tail = "diffusion"
    else:
        tail = "resistive"
    tmin, tmax = 1 / (2 * np.pi * fc.max()), 1 / (2 * np.pi * fc.min())
    pk = [p for p in r.peaks(0.05) if tmin <= p["tau_peak (s)"] <= tmax
          and p["area_approx (Ohm)"] >= 0.05 * max(r.R_pol, 1e-12)]
    pk = sorted(pk, key=lambda p: p["tau_peak (s)"])
    n_arc_peaks = len(pk)
    if tail != "resistive" and n_arc_peaks > 1:
        n_arc_peaks -= 1  # the longest-tau peak usually represents the tail
    return {"n_peaks": n_arc_peaks, "peaks": pk, "tail_angle_deg": ang, "tail": tail,
            "inductive": inductive, "R_inf": r.R_inf, "R_pol": r.R_pol, "drt": r}


TAIL_DESC = {"": "", "W": " + semi-inf. Warburg", "Wo": " + finite-space Warburg",
             "Ws": " + finite-length Warburg", "Q": " + series CPE"}


def _candidates(h, max_arcs=4):
    n0 = max(1, min(h["n_peaks"], max_arcs))
    arcs = sorted({max(1, n0 - 1), n0, min(n0 + 1, max_arcs)})
    tails = ["", "W", "Wo", "Ws", "Q"]
    ls = [True, False] if h["inductive"] else [False]
    out = []
    for L in ls:
        for n in arcs:
            for t in tails:
                parts = (["L0"] if L else []) + ["R0"] + [f"p(R{i},CPE{i})" for i in range(1, n + 1)]
                if t == "Q":
                    parts.append("CPEt")
                elif t:
                    parts.append(f"{t}1")
                desc = f"{n} arc{'s' if n > 1 else ''}" + TAIL_DESC[t] + (" + L" if L else "")
                out.append(("-".join(parts), desc))
    return out


def _guesses(c: Circuit, f, Z, h, rng, n_random=2):
    """DRT-informed start + a few random perturbations."""
    base, lo, hi = c.default_guess(f, Z)
    names = c.param_names
    pk = sorted(h["peaks"], key=lambda p: p["tau_peak (s)"])
    g = base.copy()
    for i, nm in enumerate(names):
        if nm == "R0":
            g[i] = max(h["R_inf"], 1e-4)
        if nm == "L0":
            g[i] = 1e-7
    narcs = sum(1 for n in names if n.startswith("CPE") and n.endswith("_Q") and n != "CPEt_Q")
    span = max(np.ptp(np.real(Z)), 1e-3)
    for a in range(1, narcs + 1):
        if a <= len(pk):
            R = max(pk[a - 1]["area_approx (Ohm)"], 1e-3)
            tau = pk[a - 1]["tau_peak (s)"]
        else:
            R = span / (narcs + 1)
            tau = 10 ** np.interp(a, [1, narcs + 1], [np.log10(1 / (2 * np.pi * f.max())) + 1,
                                                       np.log10(1 / (2 * np.pi * f.min()))])
        alpha = 0.85
        if f"R{a}" in names:
            g[names.index(f"R{a}")] = R
        if f"CPE{a}_Q" in names:
            g[names.index(f"CPE{a}_Q")] = tau ** alpha / R
            g[names.index(f"CPE{a}_a")] = alpha
    for nm in ("Wo1_tau", "Ws1_tau"):
        if nm in names:
            g[names.index(nm)] = 1 / (2 * np.pi * f.min())
    g = np.clip(g, lo * 1.0001, hi * 0.9999)
    starts = [g]
    for _ in range(n_random):
        s = g.copy()
        for i, nm in enumerate(names):
            if nm.endswith("_a"):
                s[i] = np.clip(s[i] + rng.normal(0, 0.07), 0.45, 0.99)
            else:
                s[i] = s[i] * 10 ** rng.normal(0, 0.5)
        starts.append(np.clip(s, lo * 1.0001, hi * 0.9999))
    return starts, lo, hi


def _score(r, n):
    k = int((~r.fixed).sum())
    S = max(r.chi2_red * max(n - k, 1), 1e-300)
    flags = []
    if not r.success:
        flags.append("not converged")
    if r.at_bound:
        flags.append("on bound: " + ", ".join(r.at_bound))
    with np.errstate(divide="ignore", invalid="ignore"):
        rel = r.stderr / np.abs(r.values)
    bad = [nm for nm, v in zip(r.names, rel) if np.isfinite(v) and v > 1.0]
    if bad:
        flags.append("poorly determined: " + ", ".join(bad))
    return k, S, n * np.log(S / n) + 2 * k, n * np.log(S / n) + k * np.log(n), flags


def suggest_circuits(freq, Z, weighting="modulus", max_arcs=4, n_random=2, extra=None, progress=None,
                     seed=0, n_refine=6) -> SmartReport:
    """Screen all candidates with short fits, refine the best *n_refine*."""
    freq = np.asarray(freq, float)
    Z = np.asarray(Z, complex)
    h = structure_hints(freq, Z)
    cands = _candidates(h, max_arcs)
    for e in extra or []:
        cands.append((e, "user"))
    rng = np.random.default_rng(seed)
    n = 2 * len(freq)
    total = len(cands) + n_refine
    screened = []
    for i, (text, desc) in enumerate(cands):
        c = Circuit(text)
        starts, lo, hi = _guesses(c, freq, Z, h, rng, n_random)
        best = None
        for st in starts:
            try:
                r = fit_circuit(c, freq, Z, st, lo, hi, weighting=weighting, max_nfev=400)
            except Exception:  # noqa: BLE001
                continue
            k, S, aic, bic, flags = _score(r, n)
            if best is None or bic < best[1]:
                best = (r, bic)
        if best is not None:
            screened.append((best[1], text, desc, best[0], lo, hi))
        if progress:
            progress(i + 1, total)
    screened.sort(key=lambda t: t[0])
    out = []
    for j, (bic0, text, desc, r0, lo, hi) in enumerate(screened):
        r = r0
        if j < n_refine:
            try:
                r = fit_circuit(Circuit(text), freq, Z, r0.values, lo, hi, weighting=weighting, max_nfev=20000)
            except Exception:  # noqa: BLE001
                r = r0
            if progress:
                progress(len(cands) + j + 1, total)
        k, S, aic, bic, flags = _score(r, n)
        if j >= n_refine:
            flags = ["screening fit only"] + flags
        out.append(Suggestion(text, k, r.nrmse, S, aic, bic, flags, r, desc))
    out.sort(key=lambda s: (0 if s.well_determined else 1, s.bic))
    return SmartReport(h, out)
