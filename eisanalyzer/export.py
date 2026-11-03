"""Export of plotted data and results to Excel workbooks (.xlsx).

Every sheet is a plain rectangular table (one header row, numbers below),
so it can be read directly by Excel, Origin, Python (pandas.read_excel),
MATLAB (readtable), R (readxl) etc.
"""
from __future__ import annotations

import datetime as _dt
import re

import numpy as np
import pandas as pd


def _sheet_name(name: str, used: set) -> str:
    s = re.sub(r"[\[\]\*\?/\\:]", "_", str(name)).strip() or "Sheet"
    s = s[:31]
    base, k = s, 2
    while s.lower() in used:
        suffix = f" ({k})"
        s = base[: 31 - len(suffix)] + suffix
        k += 1
    used.add(s.lower())
    return s


def write_excel(path: str, sheets: dict, info: dict | None = None) -> str:
    """Write ``{sheet name: DataFrame}`` to *path*.  An ``Info`` sheet with
    *info* key/value pairs (source file, channel, settings…) is added first."""
    used: set = set()
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        meta = {"created": _dt.datetime.now().isoformat(timespec="seconds"), "software": "EIS Analyzer"}
        meta.update(info or {})
        pd.DataFrame({"key": list(meta), "value": [str(v) for v in meta.values()]}).to_excel(
            xw, sheet_name=_sheet_name("Info", used), index=False)
        for name, df in sheets.items():
            if df is None or len(df) == 0:
                continue
            df.to_excel(xw, sheet_name=_sheet_name(name, used), index=False)
        for ws in xw.book.worksheets:
            ws.freeze_panes = "A2"
            for col in ws.columns:
                width = max(len(str(c.value)) if c.value is not None else 0 for c in list(col)[:200])
                ws.column_dimensions[col[0].column_letter].width = min(max(10, width + 2), 45)
    return path


def _col_label(axis_label: str, fallback: str) -> str:
    s = (axis_label or "").strip()
    return s if s else fallback


def figure_to_frames(fig) -> dict:
    """Generic extraction of everything drawn in a matplotlib figure.

    * Line2D           -> columns  [<series> x-label, <series> y-label]
    * scatter / errorbar points -> same, error bars included when present
    * QuadMesh / image -> long table x, y, value
    One sheet per axes (named after the axes title or 'Plot n')."""
    from matplotlib.collections import PathCollection, QuadMesh, LineCollection
    from matplotlib.container import ErrorbarContainer
    from matplotlib.image import AxesImage

    frames = {}
    k = 0
    for ax in fig.axes:
        if not ax.get_visible() or ax.get_label() == "<colorbar>":
            continue
        xl = _col_label(ax.get_xlabel(), "x")
        yl = _col_label(ax.get_ylabel(), "y")
        cols = {}
        err_lines = set()
        for cont in ax.containers:
            if isinstance(cont, ErrorbarContainer):
                data_line, caps, bars = cont.lines
                lab = cont.get_label() or f"series {len(cols) // 2 + 1}"
                if data_line is not None:
                    x = np.asarray(data_line.get_xdata(), float)
                    y = np.asarray(data_line.get_ydata(), float)
                    cols[f"{lab} | {xl}"] = x
                    cols[f"{lab} | {yl}"] = y
                    err_lines.add(id(data_line))
                    for bc in bars:
                        if isinstance(bc, LineCollection):
                            segs = bc.get_segments()
                            if len(segs) == len(y):
                                half = np.array([abs(s[1][1] - s[0][1]) / 2 if len(s) == 2 else np.nan for s in segs])
                                cols[f"{lab} | {yl} error (±)"] = half
        for i, ln in enumerate(ax.get_lines()):
            if id(ln) in err_lines:
                continue
            lab = ln.get_label()
            if not lab or lab.startswith("_"):
                lab = f"series {i + 1}"
            x = np.asarray(ln.get_xdata(), float)
            y = np.asarray(ln.get_ydata(), float)
            if len(x) < 2 and not np.any(np.isfinite(y)):
                continue
            key = lab
            n = 2
            while f"{key} | {xl}" in cols:
                key = f"{lab} ({n})"
                n += 1
            cols[f"{key} | {xl}"] = x
            cols[f"{key} | {yl}"] = y
        for i, c in enumerate(ax.collections):
            if isinstance(c, PathCollection):
                off = np.asarray(c.get_offsets(), float)
                if off.size == 0:
                    continue
                lab = c.get_label()
                if not lab or lab.startswith("_"):
                    lab = f"points {i + 1}"
                cols[f"{lab} | {xl}"] = off[:, 0]
                cols[f"{lab} | {yl}"] = off[:, 1]
        title = ax.get_title() or ax.get_title(loc="left") or ax.get_title(loc="right") or f"Plot {k + 1}"
        if cols:
            n = max(len(v) for v in cols.values())
            df = pd.DataFrame({c: np.r_[v, np.full(n - len(v), np.nan)] for c, v in cols.items()})
            frames[title] = df
            k += 1
        for c in ax.collections:
            if isinstance(c, QuadMesh):
                coords = c.get_coordinates()  # (ny+1, nx+1, 2) corners
                arr = np.asarray(c.get_array()).reshape(coords.shape[0] - 1, coords.shape[1] - 1)
                xc = 0.5 * (coords[0, 1:, 0] + coords[0, :-1, 0])
                yc = 0.5 * (coords[1:, 0, 1] + coords[:-1, 0, 1])
                X, Y = np.meshgrid(xc, yc)
                frames[f"{title} map"] = pd.DataFrame({xl: X.ravel(), yl: Y.ravel(), "value": arr.ravel()})
                k += 1
        for im in ax.images:
            if isinstance(im, AxesImage):
                a = np.asarray(im.get_array())
                frames[f"{title} image"] = pd.DataFrame(a)
                k += 1
    return frames
