import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from eisanalyzer import project  # noqa: E402
from eisanalyzer.circuits import Circuit  # noqa: E402
from eisanalyzer.drt import compute_drt  # noqa: E402
from eisanalyzer.fitting import fit_circuit, fit_many  # noqa: E402
from eisanalyzer.io import Spectrum  # noqa: E402
from eisanalyzer.kk import lin_kk  # noqa: E402

F = np.logspace(5, -1, 40)


def test_round_trip(tmp_path):
    c = Circuit("R0-p(R1,CPE1)")
    Z = c.impedance([2, 10, 1e-5, 0.85], F)
    s = Spectrum(3, F, Z, {"Ewe_V": 3.7, "cycle number": 3}, "x.mpr", {"THD Ewe": np.ones(len(F))})
    fit = fit_circuit(c, F, Z, [2, 10, 1e-5, 0.85], [1e-6] * 3 + [0.3], [1e6] * 3 + [1])
    res, table = fit_many(c, [s], [2, 10, 1e-5, 0.85], [1e-6] * 3 + [0.3], [1e6] * 3 + [1])
    d = compute_drt(F, Z, lam=1e-3)
    k = lin_kk(F, Z)
    results = {"fit_single": (("x.mpr", "WE (Ewe/I)"), fit),
               "fit_batch": {("x.mpr", "WE (Ewe/I)"): {"circuit": c.text, "results": res, "table": table}},
               "drt": d, "kk": k, "spectra": [s], "nan": float("nan")}
    p = project.save_project(str(tmp_path / "a.eisproj"), {"x.mpr": b"\x00\x01raw"}, {"channel": "WE (Ewe/I)"}, results)
    files, settings, r2 = project.load_project(p)
    assert files == {"x.mpr": b"\x00\x01raw"} and settings == {"channel": "WE (Ewe/I)"}
    key, f2 = r2["fit_single"]
    assert key == ("x.mpr", "WE (Ewe/I)")
    np.testing.assert_allclose(f2.values, fit.values)
    np.testing.assert_allclose(f2.Zfit, fit.Zfit)
    b = r2["fit_batch"][("x.mpr", "WE (Ewe/I)")]
    pd.testing.assert_frame_equal(b["table"].reset_index(drop=True), table.reset_index(drop=True), check_dtype=False)
    np.testing.assert_allclose(r2["drt"].gamma_fine, d.gamma_fine)
    assert r2["drt"].peaks() == d.peaks()
    np.testing.assert_allclose(r2["kk"].res_re, k.res_re)
    s2 = r2["spectra"][0]
    np.testing.assert_allclose(s2.Z, Z)
    assert s2.meta == s.meta and np.allclose(s2.extra["THD Ewe"], 1)
    assert np.isnan(r2["nan"])


def test_rejects_unknown_types_and_unsafe_names(tmp_path):
    import json
    import zipfile
    p = tmp_path / "evil.eisproj"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("project.json", json.dumps({"format": project.FORMAT, "version": 1, "settings": {},
                                              "results": {"__type__": "os.system", "fields": {}}, "files": []}))
    with pytest.raises(ValueError, match="Unknown object type"):
        project.load_project(str(p))
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("project.json", json.dumps({"format": project.FORMAT, "version": 1, "settings": {},
                                              "results": {}, "files": ["../../x"]}))
    with pytest.raises(ValueError, match="Unsafe"):
        project.load_project(str(p))
