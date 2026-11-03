import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from eisanalyzer.circuits import Circuit  # noqa: E402
from eisanalyzer.fitting import fit_circuit, fit_many, nrmse  # noqa: E402
from eisanalyzer.io import Spectrum  # noqa: E402

F = np.logspace(6, -2, 50)
TEXT = "R0-p(R1,CPE1)-p(R2,CPE2)-Wo1"
TRUE = np.array([2.0, 3.0, 2e-6, 0.9, 8.0, 5e-4, 0.75, 10.0, 20.0])


def test_nrmse_definition():
    Z = np.array([1 - 1j, 2 - 2j, 4 - 1j])
    Zf = Z + np.array([0.1, -0.1j, 0.2 + 0.2j])
    rmse = np.sqrt((0.01 + 0.01 + 0.08) / 3)
    mod = np.abs(Z)
    assert np.isclose(nrmse(Z, Zf, "range"), rmse / (mod.max() - mod.min()))
    assert np.isclose(nrmse(Z, Zf, "mean"), rmse / mod.mean())


@pytest.mark.parametrize("weighting", ["modulus", "unit", "proportional"])
def test_recovers_noise_free_parameters(weighting):
    c = Circuit(TEXT)
    Z = c.impedance(TRUE, F)
    _, lo, hi = c.default_guess(F, Z)
    p0 = TRUE * np.array([1.5, 0.6, 3, 0.95, 1.4, 0.4, 1.1, 0.7, 2])
    r = fit_circuit(c, F, Z, p0, lo, hi, weighting=weighting)
    np.testing.assert_allclose(r.values, TRUE, rtol=1e-5)
    assert r.nrmse < 1e-7


def test_fixed_parameter_is_respected():
    c = Circuit(TEXT)
    Z = c.impedance(TRUE, F)
    _, lo, hi = c.default_guess(F, Z)
    p0 = TRUE * 1.3
    p0[3] = 0.9
    fixed = np.zeros(len(TRUE), bool)
    fixed[3] = True
    r = fit_circuit(c, F, Z, p0, lo, hi, fixed)
    assert r.values[3] == 0.9 and r.stderr[3] == 0
    np.testing.assert_allclose(r.values, TRUE, rtol=1e-5)


def test_stderr_matches_monte_carlo():
    """Linearised standard errors should agree with the scatter of repeated
    fits to independently noised data (within ~35 %)."""
    rng = np.random.default_rng(0)
    c = Circuit("R0-p(R1,CPE1)-W1")
    p = np.array([2.0, 10.0, 1e-5, 0.85, 3.0])
    Z0 = c.impedance(p, F)
    _, lo, hi = c.default_guess(F, Z0)
    est, se = [], []
    for _ in range(150):
        noise = 0.005 * np.abs(Z0) * (rng.standard_normal(len(F)) + 1j * rng.standard_normal(len(F)))
        r = fit_circuit(c, F, Z0 + noise, p, lo, hi)
        est.append(r.values)
        se.append(r.stderr)
    mc = np.std(est, axis=0, ddof=1)
    lin = np.median(se, axis=0)
    np.testing.assert_allclose(lin, mc, rtol=0.35)


def test_fit_many_propagation():
    c = Circuit("R0-p(R1,CPE1)-W1")
    spectra = []
    for k, r1 in enumerate(np.linspace(10, 30, 8), start=1):
        p = [2.0, r1, 1e-5, 0.85, 3.0]
        spectra.append(Spectrum(k, F, c.impedance(p, F), {"Ewe_V": 3.5 + 0.1 * k}))
    g, lo, hi = c.default_guess(F, spectra[0].Z)
    res, df = fit_many(c, spectra, [2, 10, 1e-5, 0.85, 3.0], lo, hi)
    np.testing.assert_allclose(df["R1"].to_numpy(), np.linspace(10, 30, 8), rtol=1e-5)
    assert (df["NRMSE (%)"] < 1e-5).all()
    assert list(df["spectrum #"]) == list(range(1, 9))


def test_parameter_on_bound_is_flagged():
    c = Circuit("R0-p(R1,CPE1)")
    p = np.array([2.0, 10.0, 1e-5, 0.95])
    Z = c.impedance(p, F)
    lo = np.array([1e-6, 1e-6, 1e-12, 0.3])
    hi = np.array([1e6, 1e6, 1e2, 0.9])  # true a=0.95 lies outside -> must hit the bound
    r = fit_circuit(c, F, Z, [2, 10, 1e-5, 0.8], lo, hi)
    assert "CPE1_a" in r.at_bound and np.isnan(r.stderr[3])
    assert np.isclose(r.values[3], 0.9)
    r2 = fit_circuit(c, F, Z, [2, 10, 1e-5, 0.8], lo, np.r_[hi[:3], 1.0])
    assert r2.at_bound == []
