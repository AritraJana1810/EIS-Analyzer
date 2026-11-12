"""Comparison of DRT spectra and circuit fits between files (eisanalyzer.compare)."""
import numpy as np
import pytest

from eisanalyzer.circuits import Circuit
from eisanalyzer.compare import circuits_of, drt_common, drt_peak_table, drt_summary_table, fit_files, fit_param_table
from eisanalyzer.fitting import fit_circuit
from eisanalyzer.io import Spectrum

F = np.logspace(5, -2, 71)
CIRC = Circuit("R0-p(R1,CPE1)-p(R2,CPE2)")
TAU1, TAU2, A = 1e-4, 1e-1, 0.9


def _params(r0, r1, r2):
    # Q from tau = (R Q)^(1/a)  ->  Q = tau^a / R
    return [r0, r1, TAU1 ** A / r1, A, r2, TAU2 ** A / r2, A]


def _file(name, r0, r1, r2, n=3, noise=0.002, seed=0):
    rng = np.random.default_rng(seed)
    sp = []
    for k in range(1, n + 1):
        Z = CIRC.impedance(_params(r0, r1, r2), F)
        Z = Z + noise * np.abs(Z) * (rng.normal(size=len(F)) + 1j * rng.normal(size=len(F)))
        sp.append(Spectrum(k, F, Z, {}, name))
    return sp


TRUE = {"A.mpr": (2.0, 10.0, 40.0), "B.mpr": (3.0, 20.0, 80.0)}


@pytest.fixture(scope="module")
def groups():
    return [(f, _file(f, *p, seed=i)) for i, (f, p) in enumerate(TRUE.items())]


def test_fit_files_recovers_each_file(groups):
    p0 = _params(1.0, 15.0, 50.0)
    lo = [1e-3, 1e-3, 1e-9, 0.5, 1e-3, 1e-9, 0.5]
    hi = [1e3, 1e3, 1e1, 1.0, 1e3, 1e1, 1.0]
    fits = fit_files(CIRC, groups, p0, lo, hi, [False] * 7)
    assert len(fits) == 6
    for (f, idx), r in fits.items():
        r0, r1, r2 = TRUE[f]
        np.testing.assert_allclose(r.values[[0, 1, 4]], [r0, r1, r2], rtol=0.03)
        assert r.nrmse < 0.01
    entries = [(f[0], f, idx, r) for (f, idx), r in fits.items()]
    t = fit_param_table(entries)
    assert len(t) == 6 and set(t["circuit"]) == {CIRC.text}
    for c in ("R1", "R1 stderr", "NRMSE (%)", "at bound"):
        assert c in t.columns
    assert t.groupby("label")["R2"].mean().round(0).to_dict() == {"A": 40.0, "B": 80.0}


def test_fit_param_table_does_not_mix_circuits(groups):
    s = groups[0][1][0]
    good = fit_circuit(CIRC, s.freq, s.Z, _params(2, 10, 40))
    other = fit_circuit("R0-p(R1,CPE1)", s.freq, s.Z, [2, 50, 1e-4, 0.8])
    entries = [("A", "A.mpr", 1, good), ("A", "A.mpr", 2, good), ("B", "B.mpr", 1, other)]
    assert circuits_of(entries) == {CIRC.text: 2, "R0-p(R1,CPE1)": 1}
    assert len(fit_param_table(entries)) == 2                       # most frequent circuit
    assert list(fit_param_table(entries, "R0-p(R1,CPE1)")["label"]) == ["B"]
    with pytest.raises(ValueError):
        fit_param_table(entries, "R0-C1")


def test_drt_common_lambda_and_matched_processes(groups):
    spectra = [s for _, sp in groups for s in sp]
    res, lams = drt_common(spectra, lam="mgcv", common_lambda=True)
    assert len(lams) == 6
    assert all(np.isclose(r.lam, np.median(lams)) for r in res)       # one lambda for every file
    entries = [(s.source[0], s.source, s.index, r) for s, r in zip(spectra, res)]
    summ = drt_summary_table(entries)
    for f, (r0, r1, r2) in TRUE.items():
        rp = summ.loc[summ["file"] == f, "R_pol (Ohm)"]
        np.testing.assert_allclose(rp, r1 + r2, rtol=0.03)
    pk = drt_peak_table(entries)
    # exactly two processes are found in every spectrum of both files; anything
    # else is a small noise peak (here one of ~3 % of R_pol in a single spectrum)
    counts = pk.groupby("process")["spectrum #"].count()
    main = sorted(counts[counts == 6].index)
    assert len(main) == 2
    assert (pk.loc[~pk["process"].isin(main), "area / R_pol (%)"] < 5).all()
    for proc, tau, key in ((main[0], TAU1, 1), (main[1], TAU2, 2)):
        g = pk[pk["process"] == proc]
        assert np.all(np.abs(np.log10(g["tau_peak (s)"] / tau)) < 0.15)   # within 0.15 decades
        for f, p in TRUE.items():
            np.testing.assert_allclose(g.loc[g["file"] == f, "area_approx (Ohm)"], p[key], rtol=0.1)


def test_empty_inputs():
    assert drt_peak_table([]).empty
    assert fit_param_table([]).empty
