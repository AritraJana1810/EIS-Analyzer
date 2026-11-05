"""Electrode-area normalisation of displayed units.

When the active file has an electrode area A, all impedances are shown as
Z·A (Ohm cm2).  Plots, tables and exports are relabelled centrally here so
that no label anywhere claims plain Ohm for normalised data."""
from __future__ import annotations

import re

AREA: float | None = None   # cm2 of the active file, or None

_RULES_PRETTY = [(re.compile(r"Ω(?!·cm²)"), "Ω·cm²"), (re.compile(r"\(S\)"), "(S·cm⁻²)"),
                 (re.compile(r"\(H\)"), "(H·cm²)"), (re.compile(r"\(F\)"), "(F·cm⁻²)")]
_RULES_ASCII = [(re.compile(r"Ohm(?! cm2)"), "Ohm cm2"), (re.compile(r"\(S\)"), "(S cm-2)"),
                (re.compile(r"\(H\)"), "(H cm2)"), (re.compile(r"\(F\)"), "(F cm-2)")]


def active() -> bool:
    return bool(AREA)


_GLOBAL = object()


def _a(area):
    return AREA if area is _GLOBAL else area


def unitize(text: str, area=_GLOBAL) -> str:
    if not _a(area) or not isinstance(text, str):
        return text
    for rx, rep in _RULES_PRETTY + _RULES_ASCII:
        text = rx.sub(rep, text)
    return text


def unit_frames(frames: dict, area=_GLOBAL) -> dict:
    if not _a(area):
        return frames
    out = {}
    for k, df in frames.items():
        if df is not None and hasattr(df, "rename"):
            df = df.rename(columns=lambda c: unitize(str(c), area))
        out[k] = df
    return out


def relabel_figure(fig, area=_GLOBAL):
    """Apply :func:`unitize` to every text artist of a matplotlib figure."""
    if not _a(area):
        return
    for ax in fig.axes:
        for t in (ax.xaxis.label, ax.yaxis.label, ax.title, ax._left_title, ax._right_title):
            t.set_text(unitize(t.get_text(), area))
        leg = ax.get_legend()
        if leg is not None:
            for t in leg.get_texts():
                t.set_text(unitize(t.get_text(), area))
    for t in fig.texts:
        t.set_text(unitize(t.get_text(), area))


def write_excel(path, frames, info):
    """GUI export: relabel units for area-normalised data and say so."""
    from ..export import write_excel as _w
    info = dict(info or {})
    if AREA:
        info["impedance normalisation"] = f"Z x electrode area, A = {AREA:g} cm2 (Ohm cm2)"
    return _w(path, unit_frames(frames), info)
