import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from eisanalyzer import batch, io  # noqa: E402
from eisanalyzer.circuits import Circuit  # noqa: E402
from eisanalyzer.fitting import fit_circuit  # noqa: E402
from eisanalyzer.kk import lin_kk  # noqa: E402

DATA = os.path.join(ROOT, "sample_data")
FILES = [os.path.join(DATA, n) for n in (
    "20260625_LCO_SiGr_FEC_25degC_Formation_1_C05.mpr",
    "20250707_NVP_FEC_NaMetalPresodiated_16mgElWt_PostFormation_0SoC_C09.mpr",
    "20250707_NVP_FEC_NaMetalPresodiated_16mgElWt_PostFormation_CV_3Cycles_C09.mpr",
    "20250707_NVP_FEC_NaMetalPresodiated_16mgElWt_PostFormation_0SoC_C09_zfit.mpr")]


def test_batch_synthetic_csv():
    p = os.path.join(ROOT, "examples", "synthetic_spectrum.csv")
    c = Circuit("L0-R0-p(R1,CPE1)-p(R2,CPE2)-Wo1")
    p0 = [2e-7, 2, 5, 1e-5, 0.85, 12, 1e-3, 0.75, 8, 20]
    lo = [1e-12, 1e-6, 1e-6, 1e-12, 0.3, 1e-6, 1e-12, 0.3, 1e-6, 1e-6]
    hi = [1e-2, 1e6, 1e6, 1e2, 1, 1e6, 1e2, 1, 1e6, 1e6]
    t = batch.run_batch([p], kk={"c": 0.85}, fit=dict(circuit=c.text, p0=p0, lower=lo, upper=hi),
                        drt={"lam": 1e-3}, area_cm2=2.0)
    assert set(t) >= {"KK", "Circuit fit", "DRT", "Files"}
    # identical to running the steps by hand (with Z scaled by the area)
    s = io.split_spectra(io.load_file(p), "WE (Ewe/I)")[0]
    r = lin_kk(s.freq, s.Z * 2.0)
    assert np.isclose(t["KK"]["RMS residual (%)"][0], r.rms_pct)
    f = fit_circuit(c, s.freq, s.Z * 2.0, p0, lo, hi)
    np.testing.assert_allclose(t["Circuit fit"]["R1"][0], f.values[2], rtol=1e-6)
    assert abs(t["Circuit fit"]["R1"][0] - 10.0) < 0.5   # R1 = 5 Ohm x 2 cm2


@pytest.mark.skipif(not all(os.path.exists(f) for f in FILES), reason="sample data not present")
def test_batch_mixed_real_files():
    t = batch.run_batch(FILES, kk={}, drt={"lam": "mgcv"}, cycles={"first_sign": 1})
    assert len(t["Files"]) == 3                                   # zfit refused -> Errors
    assert any("Z Fit" in e for e in t["Errors"]["error"])
    assert set(t["KK"]["file"]) == {os.path.basename(FILES[0]), os.path.basename(FILES[1])}
    assert len(t["KK"]) == 7 + 1
    assert set(t["Cycle summary"]["file"]) >= {os.path.basename(FILES[0]), os.path.basename(FILES[2])}
