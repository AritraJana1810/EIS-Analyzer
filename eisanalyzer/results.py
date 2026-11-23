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
