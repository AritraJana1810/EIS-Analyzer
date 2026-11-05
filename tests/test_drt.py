import os
import sys

import numpy as np
import pytest
from scipy.integrate import quad

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from eisanalyzer import drt  # noqa: E402

F = np.logspace(6, -2, 81)  # 10 points/decade, high -> low


def zarc(f, R, tau0, phi):
    return R / (1 + (1j * 2 * np.pi * f * tau0) ** phi)


def zarc_gamma(tau, R, tau0, phi):
    """Analytical DRT of a ZARC (Cole-Cole) element, gamma(ln tau)."""
    s = np.log(tau / tau0)
    return R / (2 * np.pi) * np.sin((1 - phi) * np.pi) / (np.cosh(phi * s) - np.cos((1 - phi) * np.pi))


def test_zarc_reference_is_self_consistent():
    """The analytical gamma used below must reproduce Z_ZARC by direct integration."""
    R, tau0, phi = 10.0, 1e-3, 0.8
    for f in (1e-1, 10.0, 159.0, 1e4):
        w = 2 * np.pi * f
        re = quad(lambda y: zarc_gamma(np.exp(y), R, tau0, phi) / (1 + (w * np.exp(y)) ** 2), -60, 60, limit=500)[0]
        im = quad(lambda y: -zarc_gamma(np.exp(y), R, tau0, phi) * w * np.exp(y) / (1 + (w * np.exp(y)) ** 2), -60, 60, limit=500)[0]
        np.testing.assert_allclose(re + 1j * im, zarc(f, R, tau0, phi), rtol=1e-6)


# ---------------------------------------------------------------- pyDRTtools
def _pdt():
    return pytest.importorskip("pyDRTtools.basics", reason="pyDRTtools not installed")


@pytest.mark.parametrize("freq", [F, np.logspace(6, -1.3, 44)])
def test_A_matrices_match_pydrttools(freq):
    pdt = _pdt()
    tau = 1 / freq
    eps = drt.shape_factor(freq, 0.5)
    assert np.isclose(eps, pdt.compute_epsilon(freq, 0.5, "Gaussian", "FWHM Coefficient"))
    Are, Aim = drt.assemble_A(freq, tau, eps)
    np.testing.assert_allclose(Are, pdt.assemble_A_re(freq, tau, eps, "Gaussian"), atol=1e-9, rtol=1e-7)
    np.testing.assert_allclose(Aim, pdt.assemble_A_im(freq, tau, eps, "Gaussian"), atol=1e-9, rtol=1e-7)


@pytest.mark.parametrize("order", [1, 2])
def test_M_matches_pydrttools_and_quadrature(order):
    pdt = _pdt()
    freq = np.logspace(6, -1.3, 44)
    tau = 1 / freq
    eps = drt.shape_factor(freq, 0.5)
    M = drt.assemble_M(tau, eps, order)
    ref = (pdt.assemble_M_1 if order == 1 else pdt.assemble_M_2)(tau, eps, "Gaussian")
    np.testing.assert_allclose(M, ref, rtol=1e-8, atol=1e-10)
    # independent numerical check of the closed form
    y = np.log(tau)
    d1 = lambda x, c: -2 * eps ** 2 * (x - c) * np.exp(-(eps * (x - c)) ** 2)
    d2 = lambda x, c: (4 * eps ** 4 * (x - c) ** 2 - 2 * eps ** 2) * np.exp(-(eps * (x - c)) ** 2)
    d = d1 if order == 1 else d2
    for i, j in [(0, 0), (3, 4), (10, 12)]:
        val = quad(lambda x: d(x, y[i]) * d(x, y[j]), y[i] - 20, y[i] + 20, limit=400)[0]
        assert np.isclose(M[i, j], val, rtol=1e-7, atol=1e-10)


def _synthetic(freq, noise=0.0, seed=1):
    Z = 1.5 + zarc(freq, 4.0, 1e-5, 0.85) + zarc(freq, 10.0, 1e-2, 0.75)
    if noise:
        rng = np.random.default_rng(seed)
        Z = Z + noise * np.abs(Z) * (rng.standard_normal(len(freq)) + 1j * rng.standard_normal(len(freq)))
    return Z


def test_gcv_score_matches_pydrttools():
    _pdt()
    from pyDRTtools import parameter_selection as ps
    freq = np.logspace(6, -1.3, 44)
    Z = _synthetic(freq, 0.005)
    tau = 1 / freq
    eps = drt.shape_factor(freq)
    Are, Aim = drt.assemble_A(freq, tau, eps)
    M1 = drt.assemble_M(tau, eps, 1)
    Kre = np.c_[np.ones(len(freq)), Are]
    Kim = np.c_[np.zeros(len(freq)), Aim]
    M = np.zeros((len(tau) + 1,) * 2)
    M[1:, 1:] = M1
    K = np.vstack([Kre, Kim])
    b = np.r_[Z.real, Z.imag]
    for lam in (1e-6, 1e-4, 1e-2, 1e-1):
        ref = ps.compute_GCV(np.log(lam), Kre, Kim, Z.real, Z.imag, M, "Combined Re-Im Data", 0)
        assert np.isclose(drt.gcv_score(K, b, M, lam), ref, rtol=1e-6)


@pytest.mark.parametrize("induct", [False, True])
def test_full_drt_matches_pydrttools_simple_run(induct):
    pytest.importorskip("cvxopt")
    from pyDRTtools.runs import EIS_object, simple_run
    import contextlib, io as _io
    freq = np.logspace(6, -1.3, 44)
    Z = _synthetic(freq, 0.003) + (1j * 2 * np.pi * freq * 2e-7 if induct else 0)
    lam = 1e-3
    e = EIS_object(freq, Z.real, Z.imag)
    with contextlib.redirect_stdout(_io.StringIO()):
        from cvxopt import solvers
        solvers.options["show_progress"] = False
        solvers.options["abstol"] = solvers.options["reltol"] = solvers.options["feastol"] = 1e-12
        e = simple_run(e, rbf_type="Gaussian", data_used="Combined Re-Im Data",
                       induct_used=1 if induct else 0, der_used="1st order", cv_type="custom",
                       reg_param=lam, shape_control="FWHM Coefficient", coeff=0.5)
    r = drt.compute_drt(freq, Z, lam=lam, inductance=induct)
    g_ref = np.asarray(e.gamma).ravel()
    np.testing.assert_allclose(r.tau_fine, np.asarray(e.out_tau_vec).ravel(), rtol=1e-12)
    assert np.max(np.abs(r.gamma_fine - g_ref)) < 1e-4 * g_ref.max()
    assert np.isclose(r.R_inf, e.R, rtol=1e-4)
    if induct:
        assert np.isclose(r.L, e.L, rtol=1e-3)


# ---------------------------------------------------------------- physics
def test_single_zarc_against_analytical_drt():
    R, tau0, phi = 10.0, 1e-3, 0.8
    Z = 2.0 + zarc(F, R, tau0, phi)
    r = drt.compute_drt(F, Z, lam=1e-6)
    g_true = zarc_gamma(r.tau_fine, R, tau0, phi)
    inside = (r.tau_fine > 1e-5) & (r.tau_fine < 1e-1)
    assert np.max(np.abs(r.gamma_fine - g_true)[inside]) < 0.03 * g_true.max()
    assert abs(r.R_pol - R) < 0.01 * R
    assert abs(r.R_inf - 2.0) < 0.01
    pk = r.peaks()
    assert len(pk) == 1 and abs(np.log10(pk[0]["tau_peak (s)"] / tau0)) < 0.05
    assert r.nrmse < 1e-3


@pytest.mark.parametrize("method", ["gcv", "mgcv", "rgcv", "lcurve"])
def test_two_zarcs_auto_lambda(method):
    """All automatic rules must recover the two processes and R_pol.  (GCV is
    known here to under-regularise, so small extra peaks are tolerated with
    a stricter prominence threshold.)"""
    Z = _synthetic(F, noise=0.005)
    r = drt.compute_drt(F, Z, lam=method)
    assert 1e-10 <= r.lam <= 10 and not r.lam_at_bound
    pk = sorted(r.peaks(prominence=0.05), key=lambda p: -p["gamma_peak (Ohm)"])[:2]
    pk = sorted(pk, key=lambda p: p["tau_peak (s)"])
    assert abs(np.log10(pk[0]["tau_peak (s)"] / 1e-5)) < 0.15
    assert abs(np.log10(pk[1]["tau_peak (s)"] / 1e-2)) < 0.15
    assert abs(r.R_pol - 14.0) < 0.05 * 14
    assert abs(r.R_inf - 1.5) < 0.1
    # per-peak areas (split at the minimum between peaks) are approximate
    assert abs(pk[0]["area_approx (Ohm)"] - 4.0) < 0.2 * 4
    assert abs(pk[1]["area_approx (Ohm)"] - 10.0) < 0.2 * 10


def test_lcurve_rarely_produces_spurious_peaks():
    wrong = 0
    for seed in range(10):
        Z = _synthetic(F, noise=0.005, seed=seed)
        wrong += len(drt.compute_drt(F, Z, lam="lcurve").peaks(prominence=0.05)) != 2
    assert wrong <= 2


@pytest.mark.parametrize("kind", ["mgcv", "rgcv"])
def test_mgcv_rgcv_match_pydrttools(kind):
    _pdt()
    from pyDRTtools import parameter_selection as ps
    fn = ps.compute_mGCV if kind == "mgcv" else ps.compute_rGCV
    for freq in (np.logspace(6, -1.3, 20), np.logspace(6, -1.3, 44), F):  # n<50, n<100, n>100 branches
        Z = _synthetic(freq, 0.005)
        tau = 1 / freq
        eps = drt.shape_factor(freq)
        Are, Aim = drt.assemble_A(freq, tau, eps)
        Kre = np.c_[np.ones(len(freq)), Are]
        Kim = np.c_[np.zeros(len(freq)), Aim]
        M = np.zeros((len(tau) + 1,) * 2)
        M[1:, 1:] = drt.assemble_M(tau, eps, 1)
        K = np.vstack([Kre, Kim])
        b = np.r_[Z.real, Z.imag]
        for lam in (1e-5, 1e-3, 1e-1):
            ref = fn(np.log(lam), Kre, Kim, Z.real, Z.imag, M, "Combined Re-Im Data", 0)
            assert np.isclose(drt.cv_score(K, b, M, lam, kind), ref, rtol=1e-6)


def test_gcv_global_search_not_worse_than_pydrttools():
    pytest.importorskip("cvxopt")
    from pyDRTtools.runs import EIS_object, simple_run
    import contextlib, io as _io
    freq = np.logspace(6, -1.3, 44)
    Z = _synthetic(freq, 0.005)
    e = EIS_object(freq, Z.real, Z.imag)
    with contextlib.redirect_stdout(_io.StringIO()):
        from cvxopt import solvers
        solvers.options["show_progress"] = False
        e = simple_run(e, induct_used=0, cv_type="GCV", reg_param=1e-3)
    r = drt.compute_drt(freq, Z, lam="gcv")
    i = int(np.argmin(r.lam_score))
    K_score_mine = r.lam_score[i]
    # recompute both scores with the same function
    tau = 1 / freq
    eps = drt.shape_factor(freq)
    Are, Aim = drt.assemble_A(freq, tau, eps)
    K = np.vstack([np.c_[np.ones(len(freq)), Are], np.c_[np.zeros(len(freq)), Aim]])
    M = np.zeros((len(tau) + 1,) * 2)
    M[1:, 1:] = drt.assemble_M(tau, eps, 1)
    b = np.r_[Z.real, Z.imag]
    assert drt.gcv_score(K, b, M, r.lam) <= drt.gcv_score(K, b, M, e.lambda_value) * (1 + 1e-6)
    assert K_score_mine > 0


def test_batch_common_lambda():
    from eisanalyzer.io import Spectrum
    sp = [Spectrum(k, F, _synthetic(F, 0.005, seed=k)) for k in range(1, 6)]
    res, lams = drt.compute_drt_batch(sp, lam="mgcv", common_lambda=True)
    assert len(lams) == 5
    assert all(np.isclose(r.lam, np.median(lams)) for r in res)
    res2, l2 = drt.compute_drt_batch(sp, lam=1e-3)
    assert l2 is None and all(r.lam == 1e-3 for r in res2)


SAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sample_data",
                      "20261003_Graphite_LCO_DEIS_Post_Formation_LiRef_01_GEIS_C05.mpr")


@pytest.mark.skipif(not os.path.exists(SAMPLE), reason="sample data not present")
def test_real_deis_mgcv_lambda_is_stable():
    """On the supplied graphite (CE) DEIS data the per-spectrum mGCV lambda must
    stay within one decade (the L-curve was found to jump between two corners)."""
    from eisanalyzer import io
    sp = io.split_spectra(io.load_file(SAMPLE), "CE (Ece/I)")
    lams = [drt.compute_drt(s.freq, s.Z, lam="mgcv").lam for s in sp[10:170:10]]
    assert max(lams) / min(lams) < 10


SIGR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sample_data",
                    "20260625_LCO_SiGr_FEC_25degC_Formation_1_C05.mpr")


@pytest.mark.skipif(not os.path.exists(SIGR), reason="Si-Gr sample data not present")
def test_sigr_formed_cell_lambda_is_interior():
    """For the formed Si-Gr cell the mGCV optimum must lie inside the (widened)
    search range; the fresh blocking cell (#1) must be flagged as on the bound."""
    from eisanalyzer import io
    sp = io.split_spectra(io.load_file(SIGR), "WE (Ewe/I)")
    r1 = drt.compute_drt(sp[0].freq, sp[0].Z, lam="mgcv")
    assert r1.lam_at_bound
    for s in sp[1:]:
        t = io.trim_spectrum(s, drop_inductive=True)
        assert not drt.compute_drt(t.freq, t.Z, lam="mgcv").lam_at_bound


def test_peak_tracking_follows_drifting_processes():
    """Ten spectra; process A drifts from tau = 1e-5 to 3e-5 s with R 4 -> 6 Ohm,
    process B from 1e-2 to 5e-3 s with R 10 -> 8 Ohm: two tracks recovered."""
    res = []
    n = 10
    for k in range(n):
        f = k / (n - 1)
        tA, RA = 1e-5 * 3 ** f, 4 + 2 * f
        tB, RB = 1e-2 * 0.5 ** f, 10 - 2 * f
        Z = 1.5 + zarc(F, RA, tA, 0.85) + zarc(F, RB, tB, 0.8)
        res.append(drt.compute_drt(F, Z, lam=1e-4))
    tr = drt.track_peaks(res, x=np.arange(n), prominence=0.05)
    assert sorted(tr["track"].unique()) == [1, 2]
    a = tr[tr.track == 1].sort_values("x")
    b = tr[tr.track == 2].sort_values("x")
    assert len(a) == n and len(b) == n
    np.testing.assert_allclose(np.log10(a["tau_peak (s)"]), np.log10(1e-5 * 3 ** np.linspace(0, 1, n)), atol=0.08)
    np.testing.assert_allclose(np.log10(b["tau_peak (s)"]), np.log10(1e-2 * 0.5 ** np.linspace(0, 1, n)), atol=0.08)
    assert np.all(np.diff(a["area_approx (Ohm)"]) > -0.2)       # grows ~ 4 -> 6
    assert abs(a["area_approx (Ohm)"].iloc[-1] - 6) < 1.0
