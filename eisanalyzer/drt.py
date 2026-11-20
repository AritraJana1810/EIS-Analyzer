"""
Distribution of relaxation times (DRT) by Tikhonov (ridge) regularisation.

Model
-----
    Z(f) = R_inf + j 2 pi f L + integral gamma(ln tau) / (1 + j 2 pi f tau) d ln tau

gamma is expanded in Gaussian radial basis functions centred on the
collocation points ``tau_k = 1/f_k``:

    gamma(ln tau) = sum_k x_k exp(-(eps (ln tau - ln tau_k))^2)

and the coefficients are obtained from the non-negatively constrained
problem

    min_{x >= 0}  || A x - b ||^2  +  lambda x^T M x

where b stacks Re(Z) and Im(Z), A the corresponding discretisation matrices
and M is the Gram matrix of the 1st (or 2nd) derivative of the RBFs, i.e.
x^T M x = integral (d^m gamma / d ln tau^m)^2 d ln tau.

This discretisation, the shape-factor rule (``eps = coeff * 2 sqrt(ln 2) /
mean(Delta ln tau)``, default coeff = 0.5) and the GCV score are those of
DRTtools / pyDRTtools:

  [1] T. H. Wan, M. Saccoccio, C. Chen, F. Ciucci, Electrochim. Acta 184 (2015)
      483-499.  doi:10.1016/j.electacta.2015.09.097
  [2] A. Maradesa, B. Py, T. H. Wan, M. B. Effat, F. Ciucci, J. Electrochem.
      Soc. 170 (2023) 030502.  doi:10.1149/1945-7111/acbca4
  [3] G. H. Golub, M. Heath, G. Wahba, Technometrics 21 (1979) 215-223 (GCV).
      doi:10.1080/00401706.1979.10489751
  [4] P. C. Hansen, D. P. O'Leary, SIAM J. Sci. Comput. 14 (1993) 1487-1503
      (L-curve).  doi:10.1137/0914086
  [5] Y.-J. Kim, C. Gu, J. R. Stat. Soc. B 66 (2004) 337-356 (modified GCV).
  [6] M. A. Lukas, F. R. de Hoog, R. S. Anderssen, Comput. Stat. 31 (2016)
      269-289 (robust GCV).

tests/test_drt.py checks A, M, the GCV score and the final DRT against
pyDRTtools 0.2, and checks the DRT of analytical ZARC elements.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


# scipy is imported on first use, not at start-up (it is large: faster app launch)

def lsq_linear(*args, **kwargs):
    from scipy.optimize import lsq_linear as _f
    return _f(*args, **kwargs)


def minimize_scalar(*args, **kwargs):
    from scipy.optimize import minimize_scalar as _f
    return _f(*args, **kwargs)


def find_peaks(*args, **kwargs):
    from scipy.signal import find_peaks as _f
    return _f(*args, **kwargs)



FWHM_GAUSS = 2.0 * np.sqrt(np.log(2.0))  # FWHM of exp(-x^2)


# --------------------------------------------------------------------------
# Discretisation
# --------------------------------------------------------------------------

def shape_factor(freq, coeff=0.5):
    delta = abs(np.mean(np.diff(np.log(1.0 / np.asarray(freq, float)))))
    return coeff * FWHM_GAUSS / delta


def _xgrid(eps, n=4001):
    # exp(-(eps x)^2) < 1e-18 for |eps x| > 6.5
    L = 6.5 / eps
    return np.linspace(-L, L, n)


_A_CACHE: dict = {}


def assemble_A_cached(freq, tau, eps, nquad=4001):
    key = (np.asarray(freq, float).tobytes(), np.asarray(tau, float).tobytes(), float(eps), nquad)
    if key not in _A_CACHE:
        if len(_A_CACHE) > 64:
            _A_CACHE.clear()
        _A_CACHE[key] = assemble_A(freq, tau, eps, nquad)
    return _A_CACHE[key]


def assemble_A(freq, tau, eps, nquad=4001):
    """A_re, A_im of shape (len(freq), len(tau)).

    A_re[i,k] =  int phi(x) / (1 + (w_i tau_k e^x)^2) dx
    A_im[i,k] = -int phi(x) w_i tau_k e^x / (1 + (w_i tau_k e^x)^2) dx
    """
    w = 2 * np.pi * np.asarray(freq, float)
    tau = np.asarray(tau, float)
    x = _xgrid(eps, nquad)
    phi = np.exp(-(eps * x) ** 2)
    ex = np.exp(x)
    A_re = np.empty((len(w), len(tau)))
    A_im = np.empty((len(w), len(tau)))
    for k, tk in enumerate(tau):
        a = np.outer(w * tk, ex)  # (N, nx)
        den = 1.0 + a * a
        A_re[:, k] = np.trapezoid(phi / den, x, axis=1)
        A_im[:, k] = -np.trapezoid(phi * a / den, x, axis=1)
    return A_re, A_im


def assemble_M(tau, eps, order=1):
    """Gram matrix of the m-th derivative of Gaussian RBFs (closed form).

    For phi(y) = exp(-eps^2 y^2) and a = eps * (ln tau_i - ln tau_j):
      1st derivative:  eps sqrt(pi/2) (1 - a^2) exp(-a^2/2)
      2nd derivative:  eps^3 sqrt(pi/2) (3 - 6 a^2 + a^4) exp(-a^2/2)
    (verified against numerical quadrature in the tests).
    """
    y = np.log(np.asarray(tau, float))
    a = eps * (y[:, None] - y[None, :])
    e = np.exp(-a * a / 2)
    if order == 1:
        return eps * np.sqrt(np.pi / 2) * (1 - a * a) * e
    if order == 2:
        return eps ** 3 * np.sqrt(np.pi / 2) * (3 - 6 * a * a + a ** 4) * e
    raise ValueError("order must be 1 or 2")


def rbf_matrix(tau_out, tau, eps):
    return np.exp(-(eps * (np.log(tau_out)[:, None] - np.log(tau)[None, :])) ** 2)


# --------------------------------------------------------------------------
# Regularisation-parameter selection
# --------------------------------------------------------------------------

def _ridge_solution(K, b, M, lam):
    H = K.T @ K + lam * M
    H = 0.5 * (H + H.T)
    try:
        c = np.linalg.cholesky(H)
        Hinv = np.linalg.solve(c.T, np.linalg.solve(c, np.eye(len(H))))
    except np.linalg.LinAlgError:
        Hinv = np.linalg.pinv(H)
    return Hinv


def cv_score(K, b, M, lam, kind="gcv"):
    """GCV-type scores (formulas identical to pyDRTtools / ref. [2]).

    gcv : (1/n ||(I-H) b||^2) / ((1/n) tr(I-H))^2                 (Golub et al. 1979)
    mgcv: as gcv with tr(I - rho H), rho = 1.3 (n < 50) else 2     (Kim & Gu 2004)
    rgcv: gcv * (xi + (1-xi) tr(H^T H)/n), xi = 0.2 (n < 100) else 0.3
                                                                   (Lukas et al. 2016)
    with H = K (K^T K + lam M)^-1 K^T and n = len(b).
    """
    n = len(b)
    Hinv = _ridge_solution(K, b, M, lam)
    infl = K @ Hinv @ K.T
    r = b - infl @ b
    num = r @ r / n
    I = np.eye(n)
    if kind == "gcv":
        return float(num / (np.trace(I - infl) / n) ** 2)
    if kind == "mgcv":
        rho = 1.3 if n < 50 else 2.0
        return float(num / (np.trace(I - rho * infl) / n) ** 2)
    if kind == "rgcv":
        xi = 0.2 if n < 100 else 0.3
        mu2 = np.trace(infl.T @ infl) / n
        return float((xi + (1 - xi) * mu2) * num / (np.trace(I - infl) / n) ** 2)
    raise ValueError(kind)


def gcv_score(K, b, M, lam):
    return cv_score(K, b, M, lam, "gcv")


def lcurve_points(K, b, M, lams):
    rho, eta = [], []
    for lam in lams:
        x = _ridge_solution(K, b, M, lam) @ (K.T @ b)
        rho.append(np.linalg.norm(K @ x - b))
        eta.append(np.sqrt(max(x @ M @ x, 1e-300)))
    return np.array(rho), np.array(eta)


def lcurve_corner(K, b, M, lams):
    """Index of maximum curvature of the (log rho, log eta) curve."""
    rho, eta = lcurve_points(K, b, M, lams)
    t = np.log(lams)
    xr, ye = np.log(rho), np.log(eta)
    dx, dy = np.gradient(xr, t), np.gradient(ye, t)
    ddx, ddy = np.gradient(dx, t), np.gradient(dy, t)
    kappa = (dx * ddy - ddx * dy) / np.power(dx * dx + dy * dy, 1.5)
    kappa[~np.isfinite(kappa)] = -np.inf
    kappa[[0, -1]] = -np.inf
    return int(np.argmax(kappa)), kappa


# --------------------------------------------------------------------------
# Main entry point
# --------------------------------------------------------------------------

@dataclass
class DRTResult:
    freq: np.ndarray
    Z: np.ndarray
    tau: np.ndarray          # collocation points
    x: np.ndarray            # RBF coefficients
    eps: float
    lam: float
    lam_method: str
    R_inf: float
    L: float
    tau_fine: np.ndarray
    gamma_fine: np.ndarray   # Ohm
    Z_fit: np.ndarray
    nrmse: float
    R_pol: float             # integral of gamma d ln tau
    lam_grid: np.ndarray = field(default_factory=lambda: np.array([]))
    lam_score: np.ndarray = field(default_factory=lambda: np.array([]))
    meta: dict = field(default_factory=dict)
    lam_at_bound: bool = False   # automatic lambda ended on the edge of the search range

    def peaks(self, prominence=0.02):
        """Peaks of gamma.  ``area_approx`` integrates gamma between the
        neighbouring minima – an approximate per-process resistance."""
        g = self.gamma_fine
        if g.max() <= 0:
            return []
        idx, _ = find_peaks(g, prominence=prominence * g.max())
        y = np.log(self.tau_fine)
        mins, _ = find_peaks(-g)
        out = []
        for i in idx:
            left = mins[mins < i]
            right = mins[mins > i]
            a = left[-1] if len(left) else 0
            b = right[0] if len(right) else len(g) - 1
            area = float(np.trapezoid(g[a:b + 1], y[a:b + 1]))
            tp = float(self.tau_fine[i])
            out.append({"tau_peak (s)": tp, "f_peak (Hz)": 1 / (2 * np.pi * tp),
                        "gamma_peak (Ohm)": float(g[i]), "area_approx (Ohm)": area})
        return out


def compute_drt(freq, Z, lam="mgcv", order=1, coeff=0.5, inductance=False,
                weighting="none", lam_bounds=(1e-10, 10.0), n_fine_factor=10,
                nquad=4001) -> DRTResult:
    """Tikhonov DRT.

    lam: ``"gcv"`` | ``"mgcv"`` | ``"rgcv"`` | ``"lcurve"`` | float
    inductance: include a series inductance (constrained >= 0)
    weighting: ``"none"`` (as DRTtools) or ``"modulus"`` (rows / |Z|)
    """
    freq = np.asarray(freq, float)
    Z = np.asarray(Z, complex)
    o = np.argsort(freq)[::-1]  # high -> low f, tau ascending
    freq, Z = freq[o], Z[o]
    tau = 1.0 / freq
    eps = shape_factor(freq, coeff)
    A_re, A_im = assemble_A_cached(freq, tau, eps, nquad)
    Mt = assemble_M(tau, eps, order)
    nRL = 2 if inductance else 1
    N, Mn = len(freq), len(tau)
    Kre = np.zeros((N, Mn + nRL))
    Kim = np.zeros((N, Mn + nRL))
    Kre[:, nRL:] = A_re
    Kim[:, nRL:] = A_im
    if inductance:
        Kim[:, 0] = 2 * np.pi * freq  # L
        Kre[:, 1] = 1.0                # R_inf
    else:
        Kre[:, 0] = 1.0
    M = np.zeros((Mn + nRL, Mn + nRL))
    M[nRL:, nRL:] = Mt
    K = np.vstack([Kre, Kim])
    b = np.concatenate([Z.real, Z.imag])
    if weighting == "modulus":
        w = np.concatenate([np.abs(Z), np.abs(Z)])
        Kw, bw = K / w[:, None], b / w
    elif weighting == "none":
        Kw, bw = K, b
    else:
        raise ValueError(weighting)

    n_grid = int(round(8 * np.log10(lam_bounds[1] / lam_bounds[0]))) + 1  # 8 points per decade
    lam_grid = np.logspace(np.log10(lam_bounds[0]), np.log10(lam_bounds[1]), n_grid)
    lam_score = np.array([])
    if isinstance(lam, str):
        method = lam.lower()
        if method in ("gcv", "mgcv", "rgcv"):
            lam_score = np.array([cv_score(Kw, bw, M, l, method) for l in lam_grid])
            i = int(np.argmin(lam_score))
            lo = np.log(lam_grid[max(i - 1, 0)])
            hi = np.log(lam_grid[min(i + 1, len(lam_grid) - 1)])
            r = minimize_scalar(lambda t: cv_score(Kw, bw, M, np.exp(t), method), bounds=(lo, hi),
                                method="bounded", options={"xatol": 1e-4})
            lam_val = float(np.exp(r.x)) if r.fun <= lam_score[i] else float(lam_grid[i])
        elif method in ("lcurve", "l-curve", "lc"):
            i, lam_score = lcurve_corner(Kw, bw, M, lam_grid)
            lam_val = float(lam_grid[i])
        else:
            raise ValueError(f"Unknown lambda method {lam!r}")
    else:
        method = "manual"
        lam_val = float(lam)
        if lam_val < 0:
            raise ValueError("lambda must be >= 0")

    # non-negative ridge regression:  [Kw; sqrt(lam) Lm] x ~ [bw; 0],  Lm^T Lm = M
    ev, V = np.linalg.eigh(M)
    Lm = (np.sqrt(np.clip(ev, 0, None))[:, None] * V.T)
    Aug = np.vstack([Kw, np.sqrt(lam_val) * Lm])
    rhs = np.concatenate([bw, np.zeros(len(M))])
    sol = lsq_linear(Aug, rhs, bounds=(0, np.inf), method="bvls", tol=1e-14, max_iter=10000)
    xall = sol.x
    if inductance:
        Lval, Rinf = xall[0], xall[1]
    else:
        Lval, Rinf = 0.0, xall[0]
    x = xall[nRL:]
    Zfit = (Kre @ xall) + 1j * (Kim @ xall)
    tau_fine = np.logspace(np.log10(tau.min()) - 0.5, np.log10(tau.max()) + 0.5, n_fine_factor * N)
    gamma = rbf_matrix(tau_fine, tau, eps) @ x
    R_pol = float(np.sum(x) * np.sqrt(np.pi) / eps)  # exact integral of the RBF expansion
    from .fitting import nrmse as _nrmse
    at_bound = method != "manual" and (lam_val <= lam_grid[1] * 1.0001 or lam_val >= lam_grid[-2] * 0.9999)
    return DRTResult(freq, Z, tau, x, eps, lam_val, method, float(Rinf), float(Lval),
                     tau_fine, gamma, Zfit, _nrmse(Z, Zfit), R_pol, lam_grid, lam_score, lam_at_bound=bool(at_bound))


def compute_drt_batch(spectra, lam="mgcv", common_lambda=True, progress=None, **kw):
    """DRT of many spectra.

    If ``common_lambda`` and ``lam`` is an automatic rule, lambda is first selected
    for every spectrum and the *median* of those values is then applied to all
    spectra, so that trends across a DEIS series are not distorted by
    spectrum-to-spectrum changes in regularisation strength.
    Returns (list of DRTResult, list of per-spectrum automatic lambdas or None).
    """
    auto = isinstance(lam, str)
    n = len(spectra)
    if auto and common_lambda:
        lams = []
        for i, s in enumerate(spectra):
            lams.append(compute_drt(s.freq, s.Z, lam=lam, **kw).lam)
            if progress:
                progress(i + 1, 2 * n)
        lam_c = float(np.median(lams))
        out = []
        for i, s in enumerate(spectra):
            r = compute_drt(s.freq, s.Z, lam=lam_c, **kw)
            r.lam_method = f"common median {lam}"
            out.append(r)
            if progress:
                progress(n + i + 1, 2 * n)
        return out, lams
    out = []
    for i, s in enumerate(spectra):
        out.append(compute_drt(s.freq, s.Z, lam=lam, **kw))
        if progress:
            progress(i + 1, n)
    return out, None


# --------------------------------------------------------------------------
# Peak tracking across a series of DRTs (e.g. DEIS)
# --------------------------------------------------------------------------

def track_peaks(results, x=None, max_jump_decades: float = 0.35, prominence: float = 0.05,
                min_area_frac: float = 0.03):
    """Follow DRT peaks through a series of spectra.

    Peaks of consecutive spectra are linked to an existing track when their
    log10(tau) differs by less than ``max_jump_decades`` from that track's most
    recent position (closest pairs first, each peak/track used once); unlinked
    peaks start new tracks.  Tracks are numbered by increasing median tau.
    Peaks holding less than ``min_area_frac`` of the spectrum's R_pol are
    ignored (small edge artefacts at the ends of the measured tau range would
    otherwise form spurious tracks).

    Returns a long table: track, x, spectrum position, tau, f, gamma, area.
    """
    x = np.arange(len(results)) if x is None else np.asarray(x, float)
    tracks = []          # list of dicts: last_logtau, rows
    for n, r in enumerate(results):
        pk = [p for p in r.peaks(prominence) if p["area_approx (Ohm)"] >= min_area_frac * r.R_pol]
        lt = np.array([np.log10(p["tau_peak (s)"]) for p in pk])
        pairs = sorted(((abs(lt[i] - tr["last"]), i, j) for i in range(len(pk))
                        for j, tr in enumerate(tracks)), key=lambda z: z[0])
        used_p, used_t = set(), set()
        for d, i, j in pairs:
            if d > max_jump_decades or i in used_p or j in used_t:
                continue
            used_p.add(i)
            used_t.add(j)
            tracks[j]["last"] = lt[i]
            tracks[j]["rows"].append((n, pk[i]))
        for i in range(len(pk)):
            if i not in used_p:
                tracks.append({"last": lt[i], "rows": [(n, pk[i])]})
    order = sorted(range(len(tracks)), key=lambda j: np.median([np.log10(p["tau_peak (s)"])
                                                                for _, p in tracks[j]["rows"]]))
    rows = []
    for new_id, j in enumerate(order, start=1):
        for n, p in tracks[j]["rows"]:
            rows.append({"track": new_id, "x": x[n], "spectrum position": n, **p})
    import pandas as pd
    return pd.DataFrame(rows)
