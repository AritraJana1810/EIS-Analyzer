"""
Complex non-linear least-squares (CNLS) fitting of equivalent circuits.

Objective (minimised with scipy.optimize.least_squares, trust-region-reflective):

    S(p) = sum_i [ (Z'_i - Z'_model,i)^2 + (Z''_i - Z''_model,i)^2 ] / w_i^2

weighting:
  * "modulus"      w_i = |Z_i|              (default; common choice for EIS)
  * "unit"         w_i = 1
  * "proportional" separate w for Z' and Z'': |Z'_i| and |Z''_i|

Parameters whose lower bound is > 0 are optimised as log10(p), which keeps
quantities spanning many decades (Q, C, tau) well conditioned.

Error metric reported for every fit
-----------------------------------
    RMSE  = sqrt( (1/N) * sum_i |Z_i - Z_model,i|^2 )      [Ohm]
    NRMSE = RMSE / (max_i |Z_i| - min_i |Z_i|)              ("range", default)
         or RMSE / mean_i |Z_i|                             ("mean")

i.e. the root-mean-square magnitude of the complex residual normalised by
the range (or mean) of the measured impedance modulus.  It is reported as a
percentage.  Note that the literature uses several NRMSE normalisations; the
one used is always stated in the exported tables.

Parameter standard errors are from the linearised covariance
``cov = s^2 (J^T J)^-1`` with ``s^2 = S_min / (2N - k)`` (J = Jacobian of the
weighted residuals at the optimum); they assume the model is correct and the
residuals are independent, so treat them as indicative only.  For parameters
that finish on (within 0.1 % in log10 of) a bound the standard error is set to
NaN and the parameter is listed in ``at_bound``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


# scipy is imported on first use, not at start-up (it is large: faster app launch)

def least_squares(*args, **kwargs):
    from scipy.optimize import least_squares as _f
    return _f(*args, **kwargs)



from .circuits import Circuit


def nrmse(Z, Zfit, norm: str = "range") -> float:
    Z, Zfit = np.asarray(Z), np.asarray(Zfit)
    rmse = np.sqrt(np.mean(np.abs(Z - Zfit) ** 2))
    mod = np.abs(Z)
    if norm == "mean":
        den = np.mean(mod)
    elif norm == "range":
        den = np.max(mod) - np.min(mod)
    else:
        raise ValueError(norm)
    return float(rmse / den)


@dataclass
class FitResult:
    circuit: str
    names: list
    values: np.ndarray
    stderr: np.ndarray
    fixed: np.ndarray
    freq: np.ndarray
    Z: np.ndarray
    Zfit: np.ndarray
    nrmse: float
    nrmse_norm: str
    chi2_red: float
    success: bool
    message: str
    meta: dict = field(default_factory=dict)
    at_bound: list = field(default_factory=list)

    def as_row(self) -> dict:
        r = {}
        for n, v, e in zip(self.names, self.values, self.stderr):
            r[n] = v
            r[n + " stderr"] = e
        r["NRMSE (%)"] = 100 * self.nrmse
        r["NRMSE normalisation"] = self.nrmse_norm
        r["chi2_red (weighted)"] = self.chi2_red
        r["converged"] = self.success
        r["at bound"] = ", ".join(self.at_bound)
        return r


def _weights(Z, weighting):
    if weighting == "unit":
        w = np.ones(len(Z))
        return w, w
    if weighting == "modulus":
        w = np.abs(Z)
        return w, w
    if weighting == "proportional":
        floor = 1e-6 * np.max(np.abs(Z))
        return np.maximum(np.abs(Z.real), floor), np.maximum(np.abs(Z.imag), floor)
    raise ValueError(weighting)


def fit_circuit(circuit, freq, Z, p0, lower=None, upper=None, fixed=None,
                weighting="modulus", nrmse_norm="range", max_nfev=20000) -> FitResult:
    c = circuit if isinstance(circuit, Circuit) else Circuit(circuit)
    freq = np.asarray(freq, float)
    Z = np.asarray(Z, complex)
    n = len(c.params)
    p0 = np.asarray(p0, float)
    lower = np.full(n, -np.inf) if lower is None else np.asarray(lower, float)
    upper = np.full(n, np.inf) if upper is None else np.asarray(upper, float)
    fixed = np.zeros(n, bool) if fixed is None else np.asarray(fixed, bool)
    if np.any(lower >= upper):
        raise ValueError("Every lower bound must be smaller than its upper bound")
    p0 = np.clip(p0, lower, upper)
    free = ~fixed
    logp = (lower > 0) & free
    wr, wi = _weights(Z, weighting)

    def to_p(q):
        p = p0.copy()
        qq = q.copy()
        lp = logp[free]
        qq[lp] = 10.0 ** qq[lp]
        p[free] = qq
        return p

    def resid(q):
        Zm = c.impedance(to_p(q), freq)
        r = np.concatenate([(Zm.real - Z.real) / wr, (Zm.imag - Z.imag) / wi])
        r[~np.isfinite(r)] = 1e10
        return r

    q0 = p0[free].copy()
    lo = lower[free].copy()
    hi = upper[free].copy()
    lp = logp[free]
    q0[lp], lo[lp], hi[lp] = np.log10(q0[lp]), np.log10(lo[lp]), np.log10(hi[lp])
    # keep q0 strictly inside the bounds for TRF
    span = hi - lo
    eps = np.where(np.isfinite(span), 1e-9 * span, 1e-9)
    q0 = np.clip(q0, lo + eps, hi - eps)

    if free.sum() == 0:
        p = p0.copy()
        res = None
        success, msg = True, "all parameters fixed"
    else:
        res = least_squares(resid, q0, bounds=(lo, hi), method="trf", x_scale="jac",
                            ftol=1e-12, xtol=1e-12, gtol=1e-12, max_nfev=max_nfev)
        p = to_p(res.x)
        success, msg = bool(res.success), res.message

    Zfit = c.impedance(p, freq)
    k = int(free.sum())
    dof = max(2 * len(freq) - k, 1)
    r_final = resid(res.x) if res is not None else np.concatenate(
        [(Zfit.real - Z.real) / wr, (Zfit.imag - Z.imag) / wi])
    s2 = float(np.sum(r_final ** 2) / dof)
    stderr = np.full(n, np.nan)
    stderr[fixed] = 0.0
    if res is not None:
        J = res.jac
        try:
            cov = np.linalg.pinv(J.T @ J) * s2
            sq = np.sqrt(np.clip(np.diag(cov), 0, None))
            pf = p[free]
            se = np.where(lp, pf * np.log(10) * sq, sq)
            stderr[free] = se
        except np.linalg.LinAlgError:  # pragma: no cover
            pass
    # parameters that ended on a bound: the linearised error is meaningless
    at_bound = []
    for i in np.where(free)[0]:
        lo_i, hi_i, v = lower[i], upper[i], p[i]
        if logp[i]:
            near = (np.log10(v) - np.log10(lo_i) < 1e-3) or (np.isfinite(hi_i) and np.log10(hi_i) - np.log10(v) < 1e-3)
        else:
            span_i = (hi_i - lo_i) if np.isfinite(hi_i - lo_i) else max(abs(v), 1.0)
            near = (v - lo_i < 1e-6 * span_i) or (hi_i - v < 1e-6 * span_i)
        if near:
            at_bound.append(c.param_names[i])
            stderr[i] = np.nan
    return FitResult(c.text, c.param_names, p, stderr, fixed, freq, Z, Zfit,
                     nrmse(Z, Zfit, nrmse_norm), nrmse_norm, s2, success, msg, at_bound=at_bound)


def fit_many(circuit, spectra, p0, lower=None, upper=None, fixed=None, weighting="modulus",
             nrmse_norm="range", propagate=True, progress=None) -> tuple[list[FitResult], pd.DataFrame]:
    """Fit a list of :class:`eisanalyzer.io.Spectrum`.

    If ``propagate`` is True the optimum of spectrum *k* is used as the starting
    point for spectrum *k+1* (useful for DEIS where neighbouring spectra are
    similar).  If a fit fails, the next one restarts from ``p0``.
    """
    c = circuit if isinstance(circuit, Circuit) else Circuit(circuit)
    results, rows = [], []
    start = np.asarray(p0, float)
    for i, s in enumerate(spectra):
        r = fit_circuit(c, s.freq, s.Z, start, lower, upper, fixed, weighting, nrmse_norm)
        r.meta = dict(s.meta, **{"spectrum #": s.index, "source": s.source})
        results.append(r)
        row = {"spectrum #": s.index}
        row.update(s.meta)
        row.update(r.as_row())
        rows.append(row)
        if propagate and r.success and np.all(np.isfinite(r.values)):
            start = r.values.copy()
        else:
            start = np.asarray(p0, float)
        if progress:
            progress(i + 1, len(spectra))
    return results, pd.DataFrame(rows)
