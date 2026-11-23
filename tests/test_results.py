"""Batch results accumulate across runs (charge, then discharge) and are
described by step (eisanalyzer.results)."""
import numpy as np
import pandas as pd

from eisanalyzer.circuits import Circuit
from eisanalyzer.drt import compute_drt
from eisanalyzer.fitting import fit_many
from eisanalyzer.io import Spectrum
from eisanalyzer.kk import lin_kk
from eisanalyzer.results import (add_step_column, describe, merge_drt_batch, merge_fit_batch, merge_kk_batch,
                                 step_name)

F = np.logspace(4, -1, 31)
C = Circuit("R0-p(R1,CPE1)")


def _spectra():
    """#1-3 discharge, #4 rest, #5-6 charge; R1 = 10 x index."""
    dirs = {1: -1, 2: -1, 3: -1, 4: 0, 5: 1, 6: 1}
    out = []
    for i, d in dirs.items():
        Z = C.impedance([2.0, 10.0 * i, 1e-4, 0.9], F)
        out.append(Spectrum(i, F, Z, {"direction": d, "direction #": i, "I_mA": 0.1 * d}))
    return out


SP = _spectra()
DATA = {"fmin": None, "fmax": None, "drop_inductive": False, "area": None, "split": "auto"}
OPT = {"weighting": "modulus", "nrmse_norm": "range"}


def _fit(spectra, circuit=C, settings=OPT, data=DATA):
    res, df = fit_many(circuit, spectra, [2, 20, 1e-4, 0.9], [1e-3, 1e-3, 1e-9, 0.5], [1e3, 1e4, 1, 1])
    return {"circuit": circuit.text, "results": res, "table": add_step_column(df), "settings": settings, "data": data}


def test_describe_and_step_column():
    assert describe(SP) == "2 charge (#5–6) · 3 discharge (#1–3) · 1 rest (#4)"
    assert describe([Spectrum(k, F, F + 0j) for k in (1, 2, 3, 7)]) == "4 spectra (#1–3, #7)"
    assert describe([]) == "none"
    assert step_name({"direction": 1}) == "charge" and step_name({}) == ""
    df = add_step_column(pd.DataFrame({"spectrum #": [1, 5], "direction": [-1, 1], "x": [0, 0]}))
    assert list(df.columns[:2]) == ["spectrum #", "step"] and list(df["step"]) == ["discharge", "charge"]


def test_fit_batches_accumulate_and_refits_replace():
    dis = _fit(SP[:3])
    chg = _fit(SP[4:])
    merged, note = merge_fit_batch(dis, chg)
    assert note == ""
    assert [r.meta["spectrum #"] for r in merged["results"]] == [1, 2, 3, 5, 6]
    assert list(merged["table"]["spectrum #"]) == [1, 2, 3, 5, 6]
    assert list(merged["table"]["step"]) == ["discharge"] * 3 + ["charge"] * 2
    np.testing.assert_allclose(merged["table"]["R1"], [10, 20, 30, 50, 60], rtol=1e-4)
    # fitting #2 again replaces only #2
    again, _ = merge_fit_batch(merged, _fit([SP[1]]))
    assert [r.meta["spectrum #"] for r in again["results"]] == [1, 2, 3, 5, 6]
    assert again["results"][1] is not merged["results"][1]


def test_fit_batch_replaced_when_not_comparable():
    dis = _fit(SP[:3])
    other_circ = dict(_fit(SP[4:]), circuit="R0-p(R1,C1)")
    m, note = merge_fit_batch(dis, other_circ)
    assert len(m["results"]) == 2 and "different circuit" in note and "3 discharge (#1–3)" in note
    m, note = merge_fit_batch(dis, _fit(SP[4:], settings={"weighting": "unit", "nrmse_norm": "range"}))
    assert len(m["results"]) == 2 and "fit options" in note
    m, note = merge_fit_batch(dis, _fit(SP[4:], data=dict(DATA, fmax=1e3)))
    assert len(m["results"]) == 2 and "frequency filter" in note
    old = dict(dis)
    old.pop("data")                                   # batch from an older version / project
    m, note = merge_fit_batch(old, _fit(SP[4:]))
    assert len(m["results"]) == 2 and "older version" in note


def test_drt_and_kk_batches_accumulate():
    def drt(sp, lam):
        return {"spectra": sp, "results": [compute_drt(s.freq, s.Z, lam=lam) for s in sp], "auto_lams": None,
                "settings": {"lam": lam}, "data": DATA}
    m, note = merge_drt_batch(drt(SP[4:], 1e-3), drt(SP[:3], 1e-3))
    assert note == "" and [s.index for s in m["spectra"]] == [1, 2, 3, 5, 6]
    np.testing.assert_allclose([r.R_pol for r in m["results"]], [10, 20, 30, 50, 60], rtol=0.03)
    m, note = merge_drt_batch(drt(SP[4:], 1e-3), drt(SP[:3], 1e-2))
    assert [s.index for s in m["spectra"]] == [1, 2, 3] and "DRT settings" in note

    def kk(sp):
        return {"spectra": sp, "results": [lin_kk(s.freq, s.Z) for s in sp], "settings": {"c": 0.85}, "data": DATA}
    m, note = merge_kk_batch(kk(SP[:3]), kk(SP[3:]))
    assert note == "" and [s.index for s in m["spectra"]] == [1, 2, 3, 4, 5, 6]
