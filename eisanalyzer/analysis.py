"""
Time-domain analysis: current segments, cycle summary, differential capacity
(dQ/dV) and GITT diffusion coefficients.

All functions take the tidy table returned by :func:`eisanalyzer.io.time_series`
(columns t_s, E_*_V, I_mA, Q_int_mAh, is_eis, ...).

Sign convention: EC-Lab reports I > 0 for oxidation at the working electrode
(charging a cathode / full cell; de-lithiation of a Si-Gr anode vs. Li) and
I < 0 for reduction.

References
  A. Savitzky, M. J. E. Golay, Anal. Chem. 36 (1964) 1627-1639 (smoothing and
  differentiation by least squares; used for dQ/dV).
  W. Weppner, R. A. Huggins, J. Electrochem. Soc. 124 (1977) 1569-1578 (GITT).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


# scipy is imported on first use, not at start-up (it is large: faster app launch)

def savgol_filter(*args, **kwargs):
    from scipy.signal import savgol_filter as _f
    return _f(*args, **kwargs)




# --------------------------------------------------------------------------
# Segments of constant current sign
# --------------------------------------------------------------------------

def current_segments(ts: pd.DataFrame, min_frac: float = 0.01, min_points: int = 3,
                     exclude_eis: bool = True) -> list[dict]:
    """Runs of rows with the same current sign.

    |I| below ``min_frac`` x max|I| counts as rest (sign 0).  Rows recorded
    during impedance measurements are treated as rest if ``exclude_eis``.
    Returns dicts with sign (+1/-1), i0, i1 (inclusive row indices), Q_mAh
    (|charge| passed), t0_s, t1_s.
    """
    i = ts["I_mA"].to_numpy(float)
    imax = np.nanmax(np.abs(i)) if len(i) else 0.0
    thr = min_frac * imax
    sign = np.where(i > thr, 1, np.where(i < -thr, -1, 0))
    if exclude_eis and "is_eis" in ts:
        sign[ts["is_eis"].to_numpy(bool)] = 0
    q = ts["Q_int_mAh"].to_numpy(float)
    t = ts["t_s"].to_numpy(float)
    segs = []
    n = len(sign)
    k = 0
    while k < n:
        if sign[k] == 0:
            k += 1
            continue
        j = k
        while j + 1 < n and sign[j + 1] == sign[k]:
            j += 1
        if j - k + 1 >= min_points:
            # include the half interval before the first and after the last point
            qa = q[k - 1] if k > 0 else q[k]
            qb = q[j + 1] if j + 1 < n else q[j]
            q_seg = abs(0.5 * (q[k] + qa) - 0.5 * (q[j] + qb))
            segs.append({"sign": int(sign[k]), "i0": k, "i1": j, "Q_mAh": float(q_seg),
                         "t0_s": float(t[k]), "t1_s": float(t[j])})
        k = j + 1
    return segs


def _merge_same_sign(segs):
    """Merge consecutive segments of equal sign (e.g. CC followed by CV hold,
    or a step interrupted by a rest/EIS)."""
    out = []
    for s in segs:
        if out and out[-1][-1]["sign"] == s["sign"]:
            out[-1].append(s)
        else:
            out.append([s])
    return out


def _energy_mWh(ts, segs, ecol):
    e = ts[ecol].to_numpy(float)
    i = ts["I_mA"].to_numpy(float)
    t = ts["t_s"].to_numpy(float)
    tot = 0.0
    for s in segs:
        sl = slice(s["i0"], s["i1"] + 1)
        p = e[sl] * i[sl]  # V * mA = mW
        tot += abs(np.trapezoid(p, t[sl])) / 3600.0
    return tot


def _mean_voltage(ts, segs, ecol):
    """Charge-weighted mean voltage of a group of segments."""
    e = ts[ecol].to_numpy(float)
    q = ts["Q_int_mAh"].to_numpy(float)
    num = den = 0.0
    for s in segs:
        sl = slice(s["i0"], s["i1"] + 1)
        dq = np.abs(np.diff(q[sl]))
        em = 0.5 * (e[sl][1:] + e[sl][:-1])
        num += np.sum(em * dq)
        den += np.sum(dq)
    return num / den if den > 0 else np.nan


def cycle_summary(ts: pd.DataFrame, first_sign: int = 1, voltage: str = "E_WE_V",
                  mass_mg: float | None = None, min_frac: float = 0.01) -> pd.DataFrame:
    """One row per cycle.

    A cycle starts with a step of current sign ``first_sign`` (+1: positive /
    oxidation current first, e.g. charging a full cell; -1: negative current
    first, e.g. lithiating a Si-Gr electrode vs Li) and ends with the following
    step(s) of the opposite sign.  Consecutive steps of the same sign are
    merged (CC + CV, interruptions).

    Columns: cycle, Q_in, Q_out (mA h, or mA h g-1 if ``mass_mg``),
    coulombic efficiency CE = Q_out/Q_in, energy in/out (mW h), energy
    efficiency EE, charge-weighted mean voltages and their difference
    (voltage hysteresis), capacity retention of Q_out relative to cycle 1.
    """
    groups = _merge_same_sign(current_segments(ts, min_frac=min_frac))
    # drop leading groups of the other sign (e.g. a partial step before cycle 1)
    while groups and groups[0][0]["sign"] != first_sign:
        groups.pop(0)
    scale = 1000.0 / mass_mg if mass_mg else 1.0
    rows = []
    k = 0
    cyc = 1
    while k < len(groups):
        g_in = groups[k]
        g_out = groups[k + 1] if k + 1 < len(groups) and groups[k + 1][0]["sign"] == -first_sign else None
        q_in = sum(s["Q_mAh"] for s in g_in)
        q_out = sum(s["Q_mAh"] for s in g_out) if g_out else np.nan
        e_in = _energy_mWh(ts, g_in, voltage) if voltage in ts else np.nan
        e_out = _energy_mWh(ts, g_out, voltage) if (g_out and voltage in ts) else np.nan
        v_in = _mean_voltage(ts, g_in, voltage) if voltage in ts else np.nan
        v_out = _mean_voltage(ts, g_out, voltage) if (g_out and voltage in ts) else np.nan
        rows.append({"cycle": cyc, "t_start (h)": g_in[0]["t0_s"] / 3600.0,
                     "Q_in": q_in * scale, "Q_out": q_out * scale,
                     "CE (%)": 100.0 * q_out / q_in if q_in > 0 else np.nan,
                     "E_in (mW h)": e_in, "E_out (mW h)": e_out,
                     "EE (%)": 100.0 * e_out / e_in if e_in and e_in > 0 else np.nan,
                     "V_in mean (V)": v_in, "V_out mean (V)": v_out,
                     "hysteresis (V)": abs(v_in - v_out) if np.isfinite(v_out) else np.nan})
        k += 2 if g_out else 1
        cyc += 1
    df = pd.DataFrame(rows)
    if len(df):
        ref = df["Q_out"].iloc[0]
        df["retention (%)"] = 100.0 * df["Q_out"] / ref if ref and np.isfinite(ref) else np.nan
        unit = "mA h g-1" if mass_mg else "mA h"
        df = df.rename(columns={"Q_in": f"Q_in ({unit})", "Q_out": f"Q_out ({unit})"})
    return df


# --------------------------------------------------------------------------
# Differential capacity
# --------------------------------------------------------------------------

def dqdv_segment(E, Q, dV: float = 0.005, window: int = 9, poly: int = 2):
    """dQ/dV of one monotonic (dis)charge segment.

    The cumulative charge Q(E) is interpolated onto a uniform voltage grid of
    step ``dV`` and differentiated with a Savitzky-Golay filter (``window``
    grid points, polynomial order ``poly``); window <= 2 disables smoothing.
    Non-monotonic voltage noise is removed by keeping only points that advance
    in the segment's direction.  Returns (E_grid, dQdV) in the units of Q per V.
    """
    E = np.asarray(E, float)
    Q = np.abs(np.asarray(Q, float) - Q[0])
    ok = np.isfinite(E) & np.isfinite(Q)
    E, Q = E[ok], Q[ok]
    if len(E) < 5:
        return np.array([]), np.array([])
    direction = 1.0 if E[-1] >= E[0] else -1.0
    Ed = direction * E
    keep = np.r_[True, np.diff(np.maximum.accumulate(Ed)) > 0]
    Ed, Qd = Ed[keep], Q[keep]
    if len(Ed) < 5 or Ed[-1] - Ed[0] < 3 * dV:
        return np.array([]), np.array([])
    grid = np.arange(Ed[0], Ed[-1], dV)
    qg = np.interp(grid, Ed, Qd)
    if window > 2 and len(grid) > window:
        w = window if window % 2 else window + 1
        d = savgol_filter(qg, w, min(poly, w - 1), deriv=1, delta=dV)
    else:
        d = np.gradient(qg, dV)
    return direction * grid, d


def dqdv(ts: pd.DataFrame, voltage: str = "E_WE_V", dV: float = 0.005, window: int = 9, poly: int = 2,
         mass_mg: float | None = None, min_frac: float = 0.01) -> pd.DataFrame:
    """dQ/dV for every constant-sign current step (long table: step, sign,
    E (V), dQ/dV).  Units: mA h V-1, or mA h g-1 V-1 with ``mass_mg``.

    The magnitude is |dQ/dV|; its sign follows the current of the step
    (I < 0 steps negative), the usual way of showing both directions on one
    plot."""
    scale = 1000.0 / mass_mg if mass_mg else 1.0
    out = []
    for n, s in enumerate(current_segments(ts, min_frac=min_frac), start=1):
        sl = slice(s["i0"], s["i1"] + 1)
        e = ts[voltage].to_numpy(float)[sl]
        q = ts["Q_int_mAh"].to_numpy(float)[sl]
        g, d = dqdv_segment(e, q, dV, window, poly)
        if len(g):
            out.append(pd.DataFrame({"step": n, "sign": s["sign"], "E (V)": g, "dQdV": s["sign"] * np.abs(d) * scale,
                                     "t_start (h)": s["t0_s"] / 3600.0}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["step", "sign", "E (V)", "dQdV"])


# --------------------------------------------------------------------------
# GITT
# --------------------------------------------------------------------------

def gitt(ts: pd.DataFrame, L_um: float, voltage: str = "E_WE_V", min_frac: float = 0.01,
         method: str = "sqrt", mass_mg: float | None = None) -> pd.DataFrame:
    """Chemical diffusion coefficients from a GITT experiment (Weppner & Huggins).

        D = 4 / (pi tau) * L^2 * (dE_s / dE_t)^2          (valid for tau << L^2/D)

    L: diffusion length (cm) - for a film electrode its thickness (equivalently
       V_M m_B / (M_B S)); tau: pulse duration (s);
    dE_s: change of the relaxed (equilibrium) potential across the pulse
          (end of the rest after the pulse minus end of the rest before it);
    dE_t: potential change during the pulse without the IR drop:
          * method "sqrt" (default): slope of E vs sqrt(t - t_pulse_start)
            times sqrt(tau) (linear least squares over the pulse) - this
            removes the IR step and is the usual way to apply the equation;
          * method "ends": E(last pulse point) - E(first pulse point).
    Each pulse must be preceded and followed by a rest (I ~ 0).  The table also
    reports the R^2 of the E-vs-sqrt(t) fit and D*tau/L^2 (should be << 1).
    The unrecorded switch-on time is estimated as the instant (between the last
    rest point and the first pulse point) that makes E most linear in sqrt(t).
    """
    L = L_um * 1e-4
    t = ts["t_s"].to_numpy(float)
    e = ts[voltage].to_numpy(float)
    q = ts["Q_int_mAh"].to_numpy(float)
    segs = current_segments(ts, min_frac=min_frac)
    rows = []
    for k, s in enumerate(segs):
        i0, i1 = s["i0"], s["i1"]
        nxt = segs[k + 1]["i0"] if k + 1 < len(segs) else len(t)
        if i0 == 0 or i1 + 1 >= nxt:          # need a rest before and after
            continue
        prev_end = segs[k - 1]["i1"] if k > 0 else -1
        if i0 - 1 <= prev_end:
            continue
        e0 = e[i0 - 1]                        # relaxed potential before the pulse
        e3 = e[nxt - 1]                       # relaxed potential at the end of the following rest
        # The switch-on time lies between the last rest point and the first pulse
        # point; it is estimated as the time that makes E linear in sqrt(t - t0)
        # (the defining behaviour of the GITT transient).
        y = e[i0:i1 + 1]
        best = (np.inf, t[i0], np.nan, np.nan)
        for t0 in np.linspace(t[i0 - 1], t[i0], 41):
            x = np.sqrt(np.clip(t[i0:i1 + 1] - t0, 0, None))
            if len(x) < 3 or np.ptp(x) == 0:
                continue
            A = np.vstack([x, np.ones_like(x)]).T
            coef, *_ = np.linalg.lstsq(A, y, rcond=None)
            res = float(np.sum((y - A @ coef) ** 2))
            if res < best[0]:
                ss = np.sum((y - y.mean()) ** 2)
                best = (res, t0, coef[0], 1 - res / ss if ss > 0 else np.nan)
        _, tstart, slope, r2 = best
        tau = t[i1] - tstart
        det_sqrt = slope * np.sqrt(tau) if np.isfinite(slope) else np.nan
        det = det_sqrt if method == "sqrt" else (e[i1] - e[i0])
        des = e3 - e0
        D = 4.0 / (np.pi * tau) * L ** 2 * (des / det) ** 2 if det else np.nan
        rows.append({"pulse": len(rows) + 1, "sign": s["sign"], "t_start (h)": t[i0] / 3600.0,
                     "Q (mA h)": q[i1] - q[0], "E_relaxed_before (V)": e0, "E_relaxed_after (V)": e3,
                     "tau (s)": tau, "dE_s (V)": des, "dE_t (V)": det, "R2 E vs sqrt(t)": r2,
                     "D (cm2 s-1)": D, "D tau / L2": D * tau / L ** 2 if np.isfinite(D) else np.nan})
    df = pd.DataFrame(rows)
    if mass_mg and len(df):
        df[f"Q (mA h g-1)"] = df["Q (mA h)"] * 1000.0 / mass_mg
    return df
