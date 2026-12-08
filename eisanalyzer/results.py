"""
Accumulating batch results and describing what they contain.

Batch analyses (circuit fit, DRT, KK) are stored per file and channel.  Running
a batch on another selection of the same file (e.g. first the charge spectra,
then the discharge spectra) *adds* its spectra to the stored batch instead of
replacing it, provided the analysis settings and the data settings (frequency
filter, area, spectrum split) are the same; a spectrum analysed again replaces
its earlier result.  If the settings differ, results would not be comparable,
so the new batch replaces the old one and the caller is told why.
"""
from __future__ import annotations

import pandas as pd

from .io import DIRECTION_NAMES


# --------------------------------------------------------------------------- labels
def step_name(meta: dict) -> str:
    d = meta.get("direction")
    return DIRECTION_NAMES.get(d, "") if d is not None else ""


def _ranges(idx):
    idx = sorted(idx)
    out, start, prev = [], None, None
    for i in idx:
        if start is None:
            start = prev = i
        elif i == prev + 1:
            prev = i
        else:
            out.append((start, prev))
            start = prev = i
    if start is not None:
        out.append((start, prev))
    return ", ".join(f"#{a}" if a == b else f"#{a}–{b}" for a, b in out)


def describe(spectra) -> str:
    """'126 charge (#150–275) · 149 discharge (#1–149)' for a list of Spectrum
    (or of (index, meta) pairs).  Without direction information: 'N spectra (#…)'."""
    items = [(s.index, s.meta) if hasattr(s, "meta") else s for s in spectra]
    if not items:
        return "none"
    groups = {}
    for i, m in items:
        groups.setdefault(step_name(m), []).append(i)
    if list(groups) == [""]:
        return f"{len(items)} spectra ({_ranges(groups[''])})"
    order = ["charge", "discharge", "rest", ""]
    return " · ".join(f"{len(groups[k])} {k or 'other'} ({_ranges(groups[k])})" for k in order if k in groups)


def add_step_column(df: pd.DataFrame) -> pd.DataFrame:
    """Insert a 'step' column (charge / discharge / rest) after 'spectrum #'."""
    if df is None or len(df) == 0 or "direction" not in df.columns or "step" in df.columns:
        return df
    df = df.copy()
    step = df["direction"].map(lambda d: DIRECTION_NAMES.get(d, "") if pd.notna(d) else "")
    pos = list(df.columns).index("spectrum #") + 1 if "spectrum #" in df.columns else 0
    df.insert(pos, "step", step)
    return df


# --------------------------------------------------------------------------- merging
def _why_not(old, new, keys) -> str:
    for k, label in keys:
        if old.get(k) is None and new.get(k) is not None:
            return "the earlier batch has no record of its settings (made by an older version)"
        if old.get(k) != new.get(k):
            return label
    return ""


def merge_by_index(old_items, new_items):
    """[(index, ...), ...] merged: new entries replace old ones with the same
    index; result sorted by index."""
    d = {it[0]: it for it in old_items}
    d.update({it[0]: it for it in new_items})
    return [d[k] for k in sorted(d)]


def merge_fit_batch(old: dict | None, new: dict):
    """Returns (batch, note).  Batches are dicts with circuit, results, table,
    settings and data (data settings)."""
    if not old:
        return new, ""
    why = _why_not(old, new, [("circuit", "a different circuit"), ("settings", "different fit options"),
                              ("data", "a different frequency filter, area or spectrum split")])
    if why:
        return new, f"previous batch ({describe(_fit_items(old))}) replaced: {why}"
    items = merge_by_index([(r.meta.get("spectrum #"), r, row) for r, row in _rows(old)],
                           [(r.meta.get("spectrum #"), r, row) for r, row in _rows(new)])
    table = pd.DataFrame([row for _, _, row in items])
    merged = dict(new, results=[r for _, r, _ in items], table=add_step_column(table))
    return merged, ""


def _rows(b):
    t = b["table"]
    return [(r, t.iloc[i].to_dict()) for i, r in enumerate(b["results"])]


def _fit_items(b):
    return [(r.meta.get("spectrum #"), r.meta) for r in b["results"]]


def merge_drt_batch(old: dict | None, new: dict):
    """DRT batches: dicts with spectra, results, auto_lams, settings, data."""
    if not old:
        return new, ""
    why = _why_not(old, new, [("settings", "different DRT settings"),
                              ("data", "a different frequency filter, area or spectrum split")])
    if why:
        return new, f"previous batch ({describe(old['spectra'])}) replaced: {why}"
    items = merge_by_index([(s.index, s, r) for s, r in zip(old["spectra"], old["results"])],
                           [(s.index, s, r) for s, r in zip(new["spectra"], new["results"])])
    lams = None
    if old.get("auto_lams") is not None and new.get("auto_lams") is not None:
        la = {s.index: l for s, l in zip(old["spectra"], old["auto_lams"])}
        la.update({s.index: l for s, l in zip(new["spectra"], new["auto_lams"])})
        lams = [la[i] for i, _, _ in items]
    return dict(new, spectra=[s for _, s, _ in items], results=[r for _, _, r in items], auto_lams=lams), ""


def merge_kk_batch(old: dict | None, new: dict):
    """KK batches: dicts with spectra, results, settings, data."""
    if not old:
        return new, ""
    why = _why_not(old, new, [("settings", "different KK settings"),
                              ("data", "a different frequency filter, area or spectrum split")])
    if why:
        return new, f"previous batch ({describe(old['spectra'])}) replaced: {why}"
    items = merge_by_index([(s.index, s, r) for s, r in zip(old["spectra"], old["results"])],
                           [(s.index, s, r) for s, r in zip(new["spectra"], new["results"])])
    return dict(new, spectra=[s for _, s, _ in items], results=[r for _, _, r in items]), ""


# --------------------------------------------------------------------------- quality summaries (reports)
NRMSE_FACTOR = 2.0      # a fit is flagged when its NRMSE exceeds this multiple of the batch median
MAX_LISTED = 15         # at most this many problem spectra are listed (worst first)


def _by_step(df, col, fmt):
    """'charge: …; discharge: …' or a single value when there is no step column."""
    if "step" not in df.columns or df["step"].nunique() <= 1:
        return fmt(df[col])
    return "; ".join(f"{k}: {fmt(g[col])}" for k, g in df.groupby("step", sort=False) if k)


def _q(x):
    x = x.dropna()
    return (f"median {x.median():.3g} %, 90th percentile {x.quantile(0.9):.3g} %, max {x.max():.3g} %"
            if len(x) else "—")


def fit_quality(table: pd.DataFrame):
    """(summary dict, problems DataFrame) for a batch-fit table.

    Problems: fit not converged; a parameter at a bound; NRMSE > NRMSE_FACTOR x
    the batch median.  Sorted worst (highest NRMSE) first, at most MAX_LISTED."""
    t = table.copy()
    med = float(t["NRMSE (%)"].median())
    groups = {}                      # reason -> [(index, meta)]
    reasons = []
    for _, r in t.iterrows():
        why = []
        if not bool(r.get("converged", True)):
            why.append("not converged")
        if isinstance(r.get("at bound"), str) and r["at bound"]:
            why += [f"{p} at bound" for p in r["at bound"].split(", ")]
        if r["NRMSE (%)"] > NRMSE_FACTOR * med:
            why.append(f"NRMSE > {NRMSE_FACTOR:g}× median")
        for w in why:
            groups.setdefault(w, []).append((int(r["spectrum #"]), {"direction": r.get("direction")}))
        reasons.append(", ".join(why))
    t["problem"] = reasons
    bad = t[t["problem"] != ""].sort_values("NRMSE (%)", ascending=False)
    cols = ["spectrum #"] + [c for c in ("step", "Ewe_V") if c in t] + ["NRMSE (%)", "problem"]
    summary = {
        "spectra fitted": describe([(int(r["spectrum #"]), {"direction": r.get("direction")}) for _, r in t.iterrows()]),
        "NRMSE": _by_step(t, "NRMSE (%)", _q),
        "spectra flagged": f"{len(bad)} of {len(t)}: not converged, a parameter at a bound, or NRMSE > "
                           f"{NRMSE_FACTOR:g} × median (= {NRMSE_FACTOR * med:.3g} %)",
    }
    for w, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        summary[f"  {w}"] = describe(items)
    out = bad[cols].head(MAX_LISTED).reset_index(drop=True)
    out.attrs["n_flagged"] = len(bad)       # the listed rows are capped at MAX_LISTED
    return summary, out


def kk_quality(summary_table: pd.DataFrame, threshold_pct: float):
    """(summary dict, problems DataFrame): spectra whose largest KK residual
    exceeds the threshold, worst first."""
    t = summary_table
    bad = t[t["max |residual| (%)"] > threshold_pct].sort_values("max |residual| (%)", ascending=False)
    cols = ["spectrum #"] + [c for c in ("step", "Ewe_V") if c in t] + \
           ["max |residual| (%)", "RMS residual (%)", "valid f_min (Hz)", "valid f_max (Hz)"]
    summary = {
        "spectra tested": describe([(int(r["spectrum #"]), {"direction": r.get("direction")}) for _, r in t.iterrows()]),
        "RMS residual": _by_step(t, "RMS residual (%)", _q),
        "spectra above threshold": f"{len(bad)} of {len(t)} have a residual > {threshold_pct:g} %"
                                   + (f": {describe([(int(r['spectrum #']), {'direction': r.get('direction')}) for _, r in bad.iterrows()])}" if len(bad) else ""),
    }
    out = bad[[c for c in cols if c in t]].head(MAX_LISTED).reset_index(drop=True)
    out.attrs["n_flagged"] = len(bad)       # the listed rows are capped at MAX_LISTED
    return summary, out


def drt_quality(summary_table: pd.DataFrame, at_bound: list):
    """(summary dict, problems DataFrame) for a DRT batch: lambda at the edge of
    its search range, or DRT reconstruction NRMSE > NRMSE_FACTOR x median."""
    t = summary_table.copy()
    med = float(t["NRMSE DRT (%)"].median())
    why = []
    for (_, r), ab in zip(t.iterrows(), at_bound):
        w = []
        if ab:
            w.append("λ at the edge of the search range")
        if r["NRMSE DRT (%)"] > NRMSE_FACTOR * med:
            w.append(f"reconstruction NRMSE {r['NRMSE DRT (%)']:.3g} % > {NRMSE_FACTOR:g} × median")
        why.append("; ".join(w))
    t["problem"] = why
    bad = t[t["problem"] != ""].sort_values("NRMSE DRT (%)", ascending=False)
    lam = t["lambda"]
    summary = {
        "spectra": describe([(int(r["spectrum #"]), {"direction": r.get("direction")}) for _, r in t.iterrows()]),
        "λ": f"{lam.iloc[0]:.3g} (all spectra)" if lam.nunique() == 1 else f"{lam.min():.3g} – {lam.max():.3g}",
        "R_pol (Ohm)": _by_step(t, "R_pol (Ohm)", lambda x: f"{x.min():.4g} – {x.max():.4g}"),
        "reconstruction NRMSE": _by_step(t, "NRMSE DRT (%)", _q),
        "spectra flagged": f"{len(bad)} of {len(t)}",
    }
    cols = ["spectrum #"] + [c for c in ("step", "Ewe_V") if c in t] + ["lambda", "NRMSE DRT (%)", "problem"]
    out = bad[cols].head(MAX_LISTED).reset_index(drop=True)
    out.attrs["n_flagged"] = len(bad)       # the listed rows are capped at MAX_LISTED
    return summary, out
