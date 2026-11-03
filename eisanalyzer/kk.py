"""
Kramers–Kronig validation by the linear "Lin-KK" test.

Method (Boukamp 1995; Schönleber, Klotz, Ivers-Tiffée 2014)
-----------------------------------------------------------
The spectrum is fitted with a model that satisfies the Kramers–Kronig
relations by construction:

    Z_KK(w) = R0 + j w L [+ 1/(j w C)] + sum_{k=1..M} R_k / (1 + j w tau_k)

with M time constants fixed and logarithmically spaced between
tau_1 = 1/w_max and tau_M = 1/w_min.  Only R0, R_k, L (and C) are free, so
the fit is a *linear* least-squares problem (weights 1/|Z|).

The number of RC elements M is increased from 1 until

    mu = 1 - sum_{R_k < 0} |R_k| / sum_{R_k >= 0} |R_k|   <  c   (c = 0.85)

which guards against over-fitting (Schönleber et al. 2014).

Outputs: relative residuals  dRe = (Z' - Z'_KK)/|Z|,  dIm = (Z'' - Z''_KK)/|Z|,
the pseudo chi-square  chi2_ps = sum(dRe^2 + dIm^2)  (Boukamp 1995) and the
RMS residual.  For data that obey KK, the residuals scatter randomly around
zero at about the noise level; systematic trends (typically at low frequency)
indicate non-stationarity (drift, SOC change during the sweep), non-linearity
or instrumental artefacts.

References
  B. A. Boukamp, J. Electrochem. Soc. 142 (1995) 1885-1894. doi:10.1149/1.2044210
  M. Schönleber, D. Klotz, E. Ivers-Tiffée, Electrochim. Acta 131 (2014) 20-27.
  doi:10.1016/j.electacta.2014.01.034

tests/test_kk.py checks this implementation against impedance.py's linKK.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class KKResult:
    freq: np.ndarray
    Z: np.ndarray
    Z_fit: np.ndarray
    res_re: np.ndarray        # (Z' - Z'_KK)/|Z|
    res_im: np.ndarray        # (Z'' - Z''_KK)/|Z|
    M: int
    mu: float
    tau: np.ndarray
    R: np.ndarray             # R_k of the RC elements
    R0: float
    L: float
    C: float | None
    fit_type: str
    c: float
    chi2_ps: float            # pseudo chi-square (Boukamp 1995)
    rms_pct: float            # RMS of all relative residuals, in %
    max_pct: float            # max |relative residual|, in %
    meta: dict = field(default_factory=dict)

    def flagged(self, threshold_pct: float) -> np.ndarray:
        """Boolean mask of points whose |dRe| or |dIm| exceeds the threshold."""
        return (np.abs(self.res_re) > threshold_pct / 100) | (np.abs(self.res_im) > threshold_pct / 100)

    def valid_range(self, threshold_pct: float):
        """Largest contiguous frequency window (in sweep order) in which all
        residuals stay below the threshold.  Returns (f_low, f_high, n) or None."""
        ok = ~self.flagged(threshold_pct)
        best, start = (0, -1), None
        for i, v in enumerate(np.r_[ok, False]):
            if v and start is None:
                start = i
            elif not v and start is not None:
                if i - start > best[1] - best[0] + 1:
                    best = (start, i - 1)
                start = None
        if best[1] < best[0]:
            return None
        f = self.freq[best[0]:best[1] + 1]
        return float(f.min()), float(f.max()), int(len(f))


def tau_distribution(freq, M):
    w = 2 * np.pi * np.asarray(freq, float)
    t_min, t_max = 1 / w.max(), 1 / w.min()
    if M == 1:
        return np.array([t_max])
    return 10 ** np.linspace(np.log10(t_min), np.log10(t_max), M)


def _design(freq, Z, tau, add_cap):
    w = 2 * np.pi * freq
    mod = np.abs(Z)
    M = len(tau)
    ncol = M + 2 + (1 if add_cap else 0)
    Are = np.zeros((len(freq), ncol))
    Aim = np.zeros((len(freq), ncol))
    Are[:, 0] = 1 / mod                                  # R0
    K = 1 / (1 + 1j * np.outer(w, tau))                  # RC elements, unit R
    Are[:, 1:M + 1] = K.real / mod[:, None]
    Aim[:, 1:M + 1] = K.imag / mod[:, None]
    Aim[:, M + 1] = w / mod                              # L
    if add_cap:
        Aim[:, M + 2] = -1 / (w * mod)                   # 1/C
    return Are, Aim


def _mu(R):
    pos = np.sum(np.abs(R[R >= 0]))
    neg = np.sum(np.abs(R[R < 0]))
    return 1.0 - neg / pos if pos > 0 else -np.inf


def _fit(freq, Z, M, fit_type, add_cap):
    tau = tau_distribution(freq, M)
    Are, Aim = _design(freq, Z, tau, add_cap)
    mod = np.abs(Z)
    bre, bim = Z.real / mod, Z.imag / mod
    if fit_type == "complex":
        x = np.linalg.lstsq(np.vstack([Are, Aim]), np.r_[bre, bim], rcond=None)[0]
    elif fit_type == "real":
        x = np.linalg.lstsq(Are, bre, rcond=None)[0]
        # L (and C) from the imaginary part of the remainder
        Zre_fit = _evaluate(x, tau, freq, add_cap, include_series=False)
        cols = [M + 1] + ([M + 2] if add_cap else [])
        coef = np.linalg.lstsq(Aim[:, cols], (Z.imag - Zre_fit.imag) / mod, rcond=None)[0]
        x[cols] = coef
    elif fit_type == "imag":
        x = np.linalg.lstsq(Aim, bim, rcond=None)[0]
        # R0 from the real part (Boukamp 1995, Eq. 7), weights 1/|Z|^2
        zr = _evaluate(x, tau, freq, add_cap, include_series=False).real
        ws = 1 / mod ** 2
        x[0] = np.sum(ws * (Z.real - zr)) / np.sum(ws)
    else:
        raise ValueError("fit_type must be 'complex', 'real' or 'imag'")
    return x, tau


def _evaluate(x, tau, freq, add_cap, include_series=True):
    w = 2 * np.pi * np.asarray(freq, float)
    M = len(tau)
    Z = (1 / (1 + 1j * np.outer(w, tau))) @ x[1:M + 1]
    if include_series:
        Z = Z + x[0] + 1j * w * x[M + 1]
        if add_cap:
            Z = Z - 1j * x[M + 2] / w
    else:
        Z = Z + 1j * w * x[M + 1] - (1j * x[M + 2] / w if add_cap else 0)
    return Z


def lin_kk(freq, Z, c=0.85, max_M=50, fit_type="complex", add_cap=True, M=None) -> KKResult:
    """Lin-KK test.  If ``M`` is given, the automatic choice is skipped.

    ``add_cap`` (default True) adds a series capacitance, which is required for
    spectra without a low-frequency real-axis intercept (blocking / reflective
    diffusion, e.g. intercalation electrodes).  A capacitor is itself KK
    compliant, so this does not mask KK violations."""
    freq = np.asarray(freq, float)
    Z = np.asarray(Z, complex)
    if M is None:
        m, mu = 0, 1.0
        while mu > c and m < max_M:
            m += 1
            x, tau = _fit(freq, Z, m, fit_type, add_cap)
            mu = _mu(x[1:m + 1])
        M = m
    else:
        x, tau = _fit(freq, Z, int(M), fit_type, add_cap)
        mu = _mu(x[1:M + 1])
    Zfit = _evaluate(x, tau, freq, add_cap)
    err = (Z - Zfit) / np.abs(Z)
    rr, ri = err.real, err.imag
    chi2 = float(np.sum(rr ** 2 + ri ** 2))
    allr = np.r_[rr, ri]
    return KKResult(freq, Z, Zfit, rr, ri, int(M), float(mu), tau, x[1:M + 1].copy(), float(x[0]),
                    float(x[M + 1]), (float(1 / x[M + 2]) if add_cap and x[M + 2] != 0 else None),
                    fit_type, c, chi2, float(100 * np.sqrt(np.mean(allr ** 2))), float(100 * np.max(np.abs(allr))))


def lin_kk_batch(spectra, progress=None, **kw):
    out = []
    for i, s in enumerate(spectra):
        r = lin_kk(s.freq, s.Z, **kw)
        r.meta = {"spectrum #": s.index}
        out.append(r)
        if progress:
            progress(i + 1, len(spectra))
    return out
