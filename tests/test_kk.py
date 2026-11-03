import contextlib
import io as _io
import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from eisanalyzer import kk  # noqa: E402
from eisanalyzer.circuits import Circuit  # noqa: E402

F = np.logspace(5, -2, 71)


def _z(freq, noise=0.0, seed=0):
    Z = Circuit("L0-R0-p(R1,CPE1)-p(R2,CPE2)-Wo1").impedance([2e-7, 2, 5, 1e-5, 0.85, 12, 1e-3, 0.75, 8, 20], freq)
    if noise:
        rng = np.random.default_rng(seed)
        Z = Z + noise * np.abs(Z) * (rng.standard_normal(len(freq)) + 1j * rng.standard_normal(len(freq)))
    return Z


@pytest.mark.parametrize("fit_type", ["complex", "real", "imag"])
@pytest.mark.parametrize("add_cap", [False, True])
def test_matches_impedance_py(fit_type, add_cap):
    """Same M, mu, fit and residuals as impedance.py's linKK (independent code)."""
    val = pytest.importorskip("impedance.validation")
    # impedance.py 1.7.1 eval()s repr(np.float64) strings, which needs "np" with NumPy >= 2
    val.circuit_elements.setdefault("np", np)
    Z = _z(F, 0.003)
    with contextlib.redirect_stdout(_io.StringIO()):
        M, mu, Zfit, rr, ri = val.linKK(F, Z, c=0.85, max_M=50, fit_type=fit_type, add_cap=add_cap)
    r = kk.lin_kk(F, Z, c=0.85, max_M=50, fit_type=fit_type, add_cap=add_cap)
    assert r.M == M
    assert np.isclose(r.mu, mu, rtol=1e-6, atol=1e-9)
    np.testing.assert_allclose(r.Z_fit, Zfit, rtol=1e-6, atol=1e-9 * np.abs(Z).max())
    np.testing.assert_allclose(r.res_re, rr, atol=1e-8)
    np.testing.assert_allclose(r.res_im, ri, atol=1e-8)


def test_valid_data_residuals_at_noise_level():
    noise = 0.005
    r = kk.lin_kk(F, _z(F, noise, seed=3))
    # relative residuals per component should be ~ noise (each component has sd = noise)
    assert 0.5 * noise < r.rms_pct / 100 < 1.5 * noise
    assert r.mu <= 0.85


def test_series_capacitance_needed_for_blocking_spectra():
    """Without series C, valid data with a capacitive low-frequency tail
    (reflective Warburg) produce large residuals; with C they do not."""
    Z = _z(F)
    assert kk.lin_kk(F, Z, add_cap=False).max_pct > 5
    assert kk.lin_kk(F, Z, add_cap=True).max_pct < 0.5


def test_drifting_data_is_detected():
    """Non-stationary spectrum: R2 grows by 30 % during the sweep (high->low f)."""
    c = Circuit("R0-p(R1,CPE1)-p(R2,CPE2)-Wo1")
    p = np.array([2, 5, 1e-5, 0.85, 12, 1e-3, 0.75, 8, 20.0])
    Zd = []
    for i, f in enumerate(F):
        q = p.copy()
        q[4] *= 1 + 0.3 * i / (len(F) - 1)
        Zd.append(c.impedance(q, [f])[0])
    Zd = np.array(Zd)
    good = kk.lin_kk(F, c.impedance(p, F))
    bad = kk.lin_kk(F, Zd)
    assert good.max_pct < 0.2
    assert bad.max_pct > 5 * good.max_pct and bad.max_pct > 1.0
    rng = bad.valid_range(1.0)
    assert rng is not None and rng[1] == F.max()  # the valid window starts at high frequency


def test_flagging_and_valid_range():
    r = kk.lin_kk(F, _z(F, 0.002, seed=1))
    assert r.flagged(100).sum() == 0
    lo, hi, n = r.valid_range(100)
    assert n == len(F) and lo == F.min() and hi == F.max()
