import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from eisanalyzer import io  # noqa: E402

DATA = os.path.join(ROOT, "sample_data")
F01 = os.path.join(DATA, "20261003_Graphite_LCO_DEIS_Post_Formation_LiRef_01_GEIS_C05.mpr")
F02 = os.path.join(DATA, "20261003_Graphite_LCO_DEIS_Post_Formation_LiRef_02_MB_C05.mpr")
have_data = pytest.mark.skipif(not os.path.exists(F01), reason="sample data not present")


@have_data
def test_geis_split_matches_cycle_number():
    f = io.load_file(F01)
    sp = io.split_spectra(f, "WE (Ewe/I)")
    assert len(sp) == 179
    # every spectrum has exactly one EC-Lab cycle number and they run 1..179
    assert [s.meta["cycle number"] for s in sp] == list(range(1, 180))
    assert sum(len(s.freq) for s in sp) == len(f.data)
    # frequencies decrease monotonically inside each spectrum
    assert all(np.all(np.diff(s.freq) < 0) for s in sp)
    # the three split methods agree on this file
    assert len(io.split_spectra(f, "WE (Ewe/I)", "sweep")) == 179
    assert len(io.split_spectra(f, "WE (Ewe/I)", "cycle number")) == 179


@have_data
@pytest.mark.parametrize("path", [F01, F02])
def test_cell_equals_we_plus_ce(path):
    """EC-Lab: Z(we-ce) = Z(we) + Z(ce).  Holds to float32 precision only if
    every column was decoded/assigned correctly."""
    f = io.load_file(path)
    m = f.data["freq"].to_numpy() > 0
    zwe = f.impedance("WE (Ewe/I)")[m]
    zce = f.impedance("CE (Ece/I)")[m]
    zc = f.impedance("Cell (WE-CE)")[m]
    assert np.max(np.abs(zwe + zce - zc) / np.abs(zc)) < 1e-5


@have_data
def test_modulus_phase_convention():
    """Z = |Z| exp(j phase) reproduces the stored Re/-Im columns (used when only
    |Z| and phase are stored, as for the WE in Modulo Bat files)."""
    f = io.load_file(F02)
    d = f.data[f.data["freq"] > 0]
    z1 = d["Re(Zce)"].to_numpy() - 1j * d["-Im(Zce)"].to_numpy()
    z2 = d["|Zce|"].to_numpy() * np.exp(1j * np.deg2rad(d["Phase(Zce)"].to_numpy()))
    assert np.max(np.abs(z1 - z2) / np.abs(z1)) < 1e-5


@have_data
def test_against_galvani():
    """Independent decoder: galvani (patched only with yadg's dtypes for column
    IDs galvani does not know) must give bit-identical values."""
    B = pytest.importorskip("galvani.BioLogic")
    from yadg.extractors.eclab.mpr_columns import data_columns
    for k, (dt, name, _u) in data_columns.items():
        B.VMPdata_colID_dtype_map.setdefault(k, ("yadg:" + name, dt))
    g = B.MPRfile(F01).data
    f = io.load_file(F01)
    for gn, yn in [("freq/Hz", "freq"), ("Re(Z)/Ohm", "Re(Z)"), ("-Im(Z)/Ohm", "-Im(Z)"),
                   ("time/s", "time"), ("cycle number", "cycle number"), ("<Ewe>/V", "<Ewe>"),
                   ("<I>/mA", "<I>")]:
        np.testing.assert_array_equal(np.asarray(g[gn], float), f.data[yn].to_numpy(float))


@have_data
def test_cumulative_charge():
    f = io.load_file(F01)
    sp = io.split_spectra(f, "WE (Ewe/I)")
    t = f.data["time"].to_numpy()
    i = f.data["<I>"].to_numpy()
    expected = np.trapezoid(i, t) / 3600  # mA h up to the last row
    # last spectrum start <= total; and value monotonic for constant positive current
    q = [s.meta["Q_cum_mAh"] for s in sp]
    assert np.all(np.diff(q) > 0)
    assert q[-1] < expected


def test_parse_selection():
    av = list(range(1, 180))
    assert io.parse_selection("all", av) == av
    assert io.parse_selection("", av) == av
    assert io.parse_selection("5", av) == [5]
    assert io.parse_selection("1,3, 7-9", av) == [1, 3, 7, 8, 9]
    assert io.parse_selection("1-179:50", av) == [1, 51, 101, 151]
    assert io.parse_selection("170-200", av) == list(range(170, 180))
    assert io.parse_selection("last", av) == [179]
    with pytest.raises(ValueError):
        io.parse_selection("abc", av)


def _write_mpt(path, df, decimal_comma=False):
    cols = ["freq/Hz", "Re(Z)/Ohm", "-Im(Z)/Ohm", "time/s", "<Ewe>/V", "cycle number"]
    header = ["EC-Lab ASCII FILE", "Nb header lines : 6", "", "Galvano Electrochemical Impedance Spectroscopy", ""]
    lines = header + ["\t".join(cols) + "\t"]
    for r in df:
        s = "\t".join(f"{v:.7E}" for v in r) + "\t"
        if decimal_comma:
            s = s.replace(".", ",")
        lines.append(s)
    with open(path, "w", encoding="cp1252", newline="\r\n") as fh:
        fh.write("\n".join(lines) + "\n")


@pytest.mark.parametrize("comma", [False, True])
def test_mpt_reader(tmp_path, comma):
    f = np.logspace(5, -1, 13)
    rows = []
    for cyc in (1, 2):
        for k, fk in enumerate(f):
            rows.append([fk, 1 + k, 0.5 * k, 10 * k + 1000 * cyc, 3.7, cyc])
    p = tmp_path / "x.mpt"
    _write_mpt(p, rows, comma)
    e = io.load_file(str(p))
    assert {"freq", "Re(Z)", "-Im(Z)", "cycle number"} <= set(e.data.columns)
    sp = io.split_spectra(e, "WE (Ewe/I)")
    assert len(sp) == 2
    np.testing.assert_allclose(sp[1].freq, f, rtol=1e-6)
    np.testing.assert_allclose(sp[0].Z, np.arange(1, 14) - 1j * 0.5 * np.arange(13), rtol=1e-6)


def test_sweep_boundaries_ascending():
    f = np.r_[np.logspace(-1, 5, 10), np.logspace(-1, 5, 10)]
    np.testing.assert_array_equal(io.sweep_boundaries(f), [0, 10])


SIGR_FORM = os.path.join(DATA, "20260625_LCO_SiGr_FEC_25degC_Formation_1_C05.mpr")
SIGR_CYC = os.path.join(DATA, "20260708_LCO_SiGr_FEC_25degC_Formation_45degCycling_C05_C06.mpr")


@pytest.mark.skipif(not os.path.exists(SIGR_CYC), reason="Si-Gr sample data not present")
def test_modulo_bat_two_electrode_files():
    """Modulo Bat files of 2-electrode Si-Gr cells: only |Z|/phase stored, EIS
    steps embedded in cycling.  Verified against galvani and split by sweep."""
    for path, n, npts in ((SIGR_FORM, 7, 81), (SIGR_CYC, 30, 51)):
        f = io.load_file(path)
        assert f.available_channels() == ["WE (Ewe/I)"]
        sp = io.split_spectra(f, "WE (Ewe/I)")
        assert len(sp) == n and {len(s.freq) for s in sp} == {npts}
        assert [s.meta["z cycle"] for s in sp] == list(range(n))
        B = pytest.importorskip("galvani.BioLogic")
        from yadg.extractors.eclab.mpr_columns import data_columns
        for k, (dt, name, _u) in data_columns.items():
            B.VMPdata_colID_dtype_map.setdefault(k, ("yadg:" + name, dt))
        g = B.MPRfile(path).data
        for gn, yn in [("freq/Hz", "freq"), ("|Z|/Ohm", "|Z|"), ("Phase(Z)/deg", "Phase(Z)"), ("half cycle", "half cycle")]:
            np.testing.assert_array_equal(np.asarray(g[gn], float), f.data[yn].to_numpy(float))


NVP = os.path.join(DATA, "20250707_NVP_FEC_NaMetalPresodiated_16mgElWt_PostFormation_0SoC_C09.mpr")
NVP_ZFIT = os.path.join(DATA, "20250707_NVP_FEC_NaMetalPresodiated_16mgElWt_PostFormation_0SoC_C09_zfit.mpr")
NVP_CV = os.path.join(DATA, "20250707_NVP_FEC_NaMetalPresodiated_16mgElWt_PostFormation_CV_3Cycles_C09.mpr")
NVP_PRISTINE = os.path.join(DATA, "20250709_NVP_FEC_NaMetalPresodiated_14.9mgElWt_Pristine_C06.mpr")


@pytest.mark.skipif(not os.path.exists(NVP_ZFIT), reason="NVP sample data not present")
def test_zfit_file_is_refused_with_explanation():
    with pytest.raises(io.UnsupportedFileError, match="Z Fit"):
        io.load_file(NVP_ZFIT)


@pytest.mark.skipif(not os.path.exists(NVP_CV), reason="NVP sample data not present")
def test_file_without_impedance():
    f = io.load_file(NVP_CV)
    assert f.technique == "CV" and f.available_channels() == []


@pytest.mark.skipif(not os.path.exists(NVP_PRISTINE), reason="NVP sample data not present")
def test_two_electrode_ce_channel_flagged():
    notes = io.load_file(NVP_PRISTINE).channel_notes()
    assert "CE (Ece/I)" in notes
    # a genuine 3-electrode file must not be flagged
    assert io.load_file(F01).channel_notes() == {}


@pytest.mark.skipif(not os.path.exists(NVP), reason="NVP sample data not present")
def test_peis_single_spectrum():
    f = io.load_file(NVP)
    sp = io.split_spectra(f, "WE (Ewe/I)")
    assert f.technique == "PEIS" and len(sp) == 1 and len(sp[0].freq) == 81


HC = {n: os.path.join(DATA, f"20250602_{n}.mpr") for n in
      ("NVP_HC_15.5mgElwt_PF6inG2_Run1_C06", "NVP_HC_15.5mgElwt_PF6inG2_Run2_C02", "NVP_HC_PF6inG2_FEC_Run1_C06")}


@pytest.mark.skipif(not all(os.path.exists(p) for p in HC.values()), reason="NVP-HC sample data not present")
def test_harmonics_and_plausibility_checks():
    normal = io.split_spectra(io.load_file(HC["NVP_HC_15.5mgElwt_PF6inG2_Run1_C06"]), "WE (Ewe/I)")[0]
    assert normal.extra == {} and io.spectrum_warnings(normal) == []
    c02 = io.split_spectra(io.load_file(HC["NVP_HC_15.5mgElwt_PF6inG2_Run2_C02"]), "WE (Ewe/I)")[0]
    assert set(c02.extra) == set(io.HARMONIC_COLUMNS) and len(c02.extra["THD Ewe"]) == len(c02.freq)
    assert any("Re(Z) < 0" in w for w in io.spectrum_warnings(c02))
    t = io.trim_spectrum(c02, fmax=1000)          # harmonics follow the frequency filter
    assert len(t.extra["NSR Ewe"]) == len(t.freq)
    short = io.split_spectra(io.load_file(HC["NVP_HC_PF6inG2_FEC_Run1_C06"]), "WE (Ewe/I)")[0]
    assert any("short" in w for w in io.spectrum_warnings(short))


def test_time_series_capacity_matches_eclab():
    """Computed ∫I dt must agree with EC-Lab's own charge counters."""
    path = os.path.join(DATA, "20260625_LCO_SiGr_FEC_25degC_Formation_1_C05.mpr")
    if not os.path.exists(path):
        pytest.skip("Si-Gr sample data not present")
    pytest.importorskip("yadg", reason="yadg (.mpr reader) not installed in this Python environment")
    ts = io.time_series(io.load_file(path))
    # cumulative: vs (Q-Qo) (mA h); limited by the 30 s sampling of the record
    span = np.ptp(ts["Q_file_mAh"])
    assert np.max(np.abs((ts["Q_int_mAh"] - ts["Q_int_mAh"][0]) - (ts["Q_file_mAh"] - ts["Q_file_mAh"][0]))) < 0.01 * span
    # EC-Lab's per-half-cycle charge equals our own integral restarted at each half cycle
    f = io.load_file(path)
    hc = f.data["half cycle"].to_numpy()
    dq = np.r_[0, np.diff(ts["Q_int_mAh"])]
    seg = np.r_[0, np.cumsum(hc[1:] != hc[:-1])]
    qh = np.zeros(len(dq))
    for s in np.unique(seg):
        m = np.where(seg == s)[0]
        qh[m] = np.abs(np.cumsum(np.r_[0, dq[m[1:]]]))
    big = ts["Q_half_mAh"] > 0.05 * ts["Q_half_mAh"].max()
    assert np.allclose(np.median(ts["Q_half_mAh"][big] / qh[big]), 1.0, atol=0.01)


def test_time_series_cell_voltage_and_units(tmp_path):
    p = os.path.join(DATA, "20261003_Graphite_LCO_DEIS_Post_Formation_LiRef_02_MB_C05.mpr")
    if not os.path.exists(p):
        pytest.skip("sample data not present")
    pytest.importorskip("yadg", reason="yadg (.mpr reader) not installed in this Python environment")
    ts = io.time_series(io.load_file(p))
    np.testing.assert_allclose(ts["E_Cell_V"], ts["E_WE_V"] - ts["E_CE_V"])
    assert {"t_s", "I_mA", "Q_int_mAh", "is_eis"} <= set(ts.columns)


def test_admittance():
    Z = np.array([2 - 1j, 10 + 0j])
    np.testing.assert_allclose(io.admittance(Z), [1 / (2 - 1j), 0.1])
