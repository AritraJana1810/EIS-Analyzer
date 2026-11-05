import os
import sys

import numpy as np
import pandas as pd
import pytest
from scipy.linalg import solve_banded

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from eisanalyzer import analysis, io  # noqa: E402

DATA = os.path.join(ROOT, "sample_data")


def _ts(t, E, I):
    t, E, I = map(np.asarray, (t, E, I))
    dq = np.r_[0.0, 0.5 * (I[1:] + I[:-1]) * np.diff(t)] / 3600.0
    return pd.DataFrame({"t_s": t, "E_WE_V": E, "I_mA": I, "Q_int_mAh": np.cumsum(dq), "is_eis": False})


def test_cycle_summary_exact_constant_current():
    """1 mA for 1 h (+), rest 10 min, -0.9 mA for 1 h (-), rest, repeated twice.
    Q_in = 1 mA h, Q_out = 0.9 mA h, CE = 90 %; with E = 3.5 V constant during
    charge and 3.0 V during discharge: E_in = 3.5 mW h, E_out = 2.7 mW h."""
    t, E, I = [], [], []
    tt = 0.0
    for _ in range(2):
        for cur, volt, dur in ((1.0, 3.5, 3600), (0.0, 3.3, 600), (-0.9, 3.0, 3600), (0.0, 3.2, 600)):
            ts_ = np.arange(0, dur, 10.0)
            t += list(tt + ts_)
            E += [volt] * len(ts_)
            I += [cur] * len(ts_)
            tt += dur
    df = analysis.cycle_summary(_ts(t, E, I), first_sign=1)
    assert len(df) == 2
    np.testing.assert_allclose(df["Q_in (mA h)"], 1.0, rtol=0.01)
    np.testing.assert_allclose(df["Q_out (mA h)"], 0.9, rtol=0.01)
    np.testing.assert_allclose(df["CE (%)"], 90.0, rtol=0.01)
    np.testing.assert_allclose(df["E_in (mW h)"], 3.5, rtol=0.01)
    np.testing.assert_allclose(df["E_out (mW h)"], 2.7, rtol=0.01)
    np.testing.assert_allclose(df["hysteresis (V)"], 0.5, atol=1e-9)
    np.testing.assert_allclose(df["retention (%)"], [100, 100], rtol=1e-6)
    # specific capacity
    dm = analysis.cycle_summary(_ts(t, E, I), first_sign=1, mass_mg=10)
    np.testing.assert_allclose(dm["Q_in (mA h g-1)"], 100.0, rtol=0.01)


def test_cycle_summary_negative_first():
    t = np.arange(0, 7200, 10.0)
    I = np.where(t < 3600, -2.0, 1.5)
    df = analysis.cycle_summary(_ts(t, np.full_like(t, 0.2), I), first_sign=-1)
    np.testing.assert_allclose(df["Q_in (mA h)"].iloc[0], 2.0, rtol=0.01)
    np.testing.assert_allclose(df["CE (%)"].iloc[0], 75.0, rtol=0.01)


SIGR = os.path.join(DATA, "20260625_LCO_SiGr_FEC_25degC_Formation_1_C05.mpr")


@pytest.mark.skipif(not os.path.exists(SIGR), reason="Si-Gr sample data not present")
def test_cycle_summary_matches_eclab_half_cycle_charge():
    """Per-step charge must equal EC-Lab's own 'Q charge or discharge' at the
    end of each half cycle (within 1 %)."""
    f = io.load_file(SIGR)
    ts = io.time_series(f)
    df = analysis.cycle_summary(ts, first_sign=1)
    hc = f.data["half cycle"].to_numpy()
    qh = np.abs(f.data["Q charge or discharge"].to_numpy(float))
    ec = [qh[hc == h].max() for h in np.unique(hc)]
    ours = np.r_[df["Q_in (mA h)"].to_numpy(), df["Q_out (mA h)"].to_numpy()]
    for q in ours[np.isfinite(ours)]:
        assert min(abs(q - e) / e for e in ec) < 0.01


def test_dqdv_two_plateaus():
    """Synthetic electrode with two sigmoidal plateaus (E1 = 0.20 V, 1.0 mA h;
    E2 = 0.45 V, 0.5 mA h): peaks at the right voltages, integral = 1.5 mA h."""
    def Q_of_E(E):
        return 1.0 / (1 + np.exp((E - 0.20) / 0.012)) + 0.5 / (1 + np.exp((E - 0.45) / 0.015))
    Eg = np.linspace(0.8, 0.0, 20000)               # discharge (lithiation) from 0.8 V to 0 V
    Qg = Q_of_E(Eg)
    t = np.linspace(0, 3600 * 1.5, 3000)            # constant current: Q linear in time
    q = t / t[-1] * (Qg[-1] - Qg[0]) + Qg[0]
    E = np.interp(q, Qg, Eg)
    E = E + np.random.default_rng(0).normal(0, 0.0005, len(E))
    I = np.full_like(t, -1.0)
    ts = _ts(t, E, I)
    d = analysis.dqdv(ts, dV=0.005, window=9)
    e, y = d["E (V)"].to_numpy(), -d["dQdV"].to_numpy()      # I < 0 step -> negative by convention
    assert (d["dQdV"] <= 1e-9).all()
    from scipy.signal import find_peaks
    pk, _ = find_peaks(y, prominence=0.5)
    found = sorted(e[pk])
    assert len(found) == 2
    assert abs(found[0] - 0.20) < 0.01 and abs(found[1] - 0.45) < 0.01
    area = np.trapezoid(y[np.argsort(e)], np.sort(e))
    assert abs(area - 1.5) < 0.03 * 1.5


def _simulate_gitt(D, L, J, tau, rest, n_pulses, R_ohm=0.0, I_mA=1.0, s=-0.5, nx=200):
    """1-D diffusion in a slab (x=0: flux J into the solid; x=L: no flux),
    backward-Euler finite volumes.  E = E0 + s * c_surface - R*I (IR drop)."""
    dx = L / nx
    c = np.zeros(nx)
    dt = tau / 200
    a = D * dt / dx ** 2
    ab = np.zeros((3, nx))
    ab[0, 1:] = -a
    ab[1, :] = 1 + 2 * a
    ab[2, :-1] = -a
    ab[1, 0] = 1 + a
    ab[1, -1] = 1 + a
    t_all, E_all, I_all = [], [], []
    t = 0.0
    E0 = 0.5

    def record(I):
        t_all.append(t)
        E_all.append(E0 + s * (1.5 * c[0] - 0.5 * c[1]) - R_ohm * I * 1e-3)
        I_all.append(I)

    for _ in range(int(rest / dt)):            # initial rest
        t += dt
        if _ % 20 == 0:
            record(0.0)
    for _p in range(n_pulses):
        for k in range(int(round(tau / dt))):
            rhs = c.copy()
            rhs[0] += J * dt / dx
            c = solve_banded((1, 1), ab, rhs)
            t += dt
            if k % 10 == 0 or k == int(round(tau / dt)) - 1:
                record(I_mA)
        for k in range(int(rest / dt)):
            c = solve_banded((1, 1), ab, c)
            t += dt
            if k % 50 == 0 or k == int(rest / dt) - 1:
                record(0.0)
    return _ts(t_all, E_all, I_all)


@pytest.mark.parametrize("method", ["sqrt", "ends"])
def test_gitt_recovers_known_diffusion_coefficient(method):
    """GITT on a numerically simulated diffusion experiment: the Weppner-Huggins
    analysis must recover the D used in the simulation (tau = 0.02 L^2/D)."""
    D = 1e-10                  # cm2 s-1
    L = 10e-4                  # 10 um
    tau = 0.02 * L ** 2 / D    # 200 s
    rest = 3 * L ** 2 / D      # fully relaxed
    ts = _simulate_gitt(D, L, J=1.0, tau=tau, rest=rest, n_pulses=3, R_ohm=20.0)
    df = analysis.gitt(ts, L_um=10.0, method=method)
    assert len(df) == 3
    np.testing.assert_allclose(df["D (cm2 s-1)"], D, rtol=0.15)
    assert (df["D tau / L2"] < 0.05).all()
    if method == "sqrt":
        assert (df["R2 E vs sqrt(t)"] > 0.99).all()
