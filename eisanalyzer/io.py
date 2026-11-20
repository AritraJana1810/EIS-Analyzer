"""
Readers for BioLogic EC-Lab files and splitting of (D)EIS data into spectra.

Supported inputs
----------------
* ``.mpr`` (binary EC-Lab raw file) – decoded with *yadg* (dgbowl/yadg, GPL-3.0
  licence).  On the sample files supplied with this project the decoded
  values were verified to be bit-identical to an independent decoder
  (*galvani*) for freq, Re(Z), -Im(Z), |Z|, Phase(Z), time, cycle number,
  <Ewe>, <I>, Ewe and I (see tests/test_io.py).
* ``.mpt`` (EC-Lab "Export as text") – parsed here directly.
* ``.csv`` / ``.txt`` with three numeric columns: freq [Hz], Re(Z) [Ohm],
  -Im(Z) [Ohm].

Sign convention used everywhere in this package
-----------------------------------------------
``Z = Z' + j Z''`` (a plain complex number).  EC-Lab stores ``-Im(Z)`` so
``Z = Re(Z) - 1j * (-Im(Z))``.  When only ``|Z|`` and ``Phase(Z)`` are stored
(e.g. EIS steps inside a Modulo Bat technique) ``Z = |Z| exp(j*Phase)``; this
convention was checked against files where both representations exist.
"""
from __future__ import annotations

import logging
import os
import re
import tempfile
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------
# Data containers
# --------------------------------------------------------------------------

# Impedance "channels" EC-Lab can record.  For each: (Re, -Im) pair and the
# (|Z|, phase) fall-back pair.
CHANNELS = {
    "WE (Ewe/I)": (("Re(Z)", "-Im(Z)"), ("|Z|", "Phase(Z)")),
    "CE (Ece/I)": (("Re(Zce)", "-Im(Zce)"), ("|Zce|", "Phase(Zce)")),
    "Cell (WE-CE)": (("Re(Zwe-ce)", "-Im(Zwe-ce)"), ("|Zwe-ce|", "Phase(Zwe-ce)")),
}

# Loop/cycle counters that may be present in EC-Lab files.
COUNTER_COLUMNS = ["cycle number", "z cycle", "Ns", "half cycle", "loop"]


@dataclass
class Spectrum:
    """One impedance spectrum."""

    index: int  # sequential spectrum number (1-based) within the file
    freq: np.ndarray  # Hz
    Z: np.ndarray  # complex Ohm,  Z = Z' + jZ''
    meta: dict = field(default_factory=dict)
    source: str = ""
    extra: dict = field(default_factory=dict)   # per-point arrays, e.g. EC-Lab THD / NSR

    @property
    def label(self) -> str:
        return f"#{self.index}"

    def copy_with(self, freq, Z, mask=None) -> "Spectrum":
        extra = {k: (v[mask] if mask is not None else v) for k, v in self.extra.items()}
        return Spectrum(self.index, np.asarray(freq), np.asarray(Z), dict(self.meta), self.source, extra)


@dataclass
class EISFile:
    name: str
    data: pd.DataFrame  # all rows, unit-free column names
    units: dict
    technique: str = ""
    params: dict = field(default_factory=dict)

    # ------------------------------------------------------------------
    def available_channels(self) -> list[str]:
        out = []
        for ch, (reim, modph) in CHANNELS.items():
            if all(c in self.data for c in reim) or all(c in self.data for c in modph):
                out.append(ch)
        return out

    def impedance(self, channel: str) -> np.ndarray:
        """Complex impedance for every row of the file (NaN where absent)."""
        reim, modph = CHANNELS[channel]
        d = self.data
        if all(c in d for c in reim):
            return d[reim[0]].to_numpy(float) - 1j * d[reim[1]].to_numpy(float)
        if all(c in d for c in modph):
            mod = d[modph[0]].to_numpy(float)
            ph = np.deg2rad(d[modph[1]].to_numpy(float))
            return mod * np.exp(1j * ph)
        raise KeyError(f"Channel {channel!r} not present in {self.name}")

    def channel_notes(self) -> dict:
        """Warnings for channels that carry no real information, e.g. the CE
        channel of a 2-electrode measurement (CE tied to REF): there Ece ~ 0 and
        |Z_CE| is a tiny fraction of |Z_WE|."""
        notes = {}
        chans = self.available_channels()
        if "WE (Ewe/I)" not in chans:
            return notes
        m = self.data["freq"].to_numpy(float) > 0 if "freq" in self.data else slice(None)
        zwe = np.abs(self.impedance("WE (Ewe/I)")[m])
        if "CE (Ece/I)" in chans:
            ratio = float(np.nanmedian(np.abs(self.impedance("CE (Ece/I)")[m]) / zwe))
            if ratio < 0.005:
                notes["CE (Ece/I)"] = (f"|Z_CE| is only {100 * ratio:.2g} % of |Z_WE|: the counter electrode was "
                                       "probably connected to the reference (2-electrode set-up), so this channel "
                                       "is essentially noise and the Cell channel equals WE.")
        return notes

    def counters(self) -> list[str]:
        return [c for c in COUNTER_COLUMNS if c in self.data]


# --------------------------------------------------------------------------
# Readers
# --------------------------------------------------------------------------

def _strip_unit(col: str) -> tuple[str, str | None]:
    col = col.strip()
    if "/" in col:
        name, unit = col.rsplit("/", 1)
        return name.strip(), unit.strip()
    return col, None


class UnsupportedFileError(ValueError):
    """Raised for files that are recognised but deliberately not imported."""


ZFIT_MESSAGE = (
    "This is an EC-Lab Z Fit result file (it contains a 'VMP Cell Characteristics' module instead of the "
    "measurement settings). Its layout is undocumented: the impedance columns hold EC-Lab's fitted model "
    "curve rather than the measurement (they are almost perfectly Kramers-Kronig consistent and differ from "
    "the measured spectrum), and four further columns could not be identified. To avoid analysing a model "
    "as if it were data, it is not imported - please open the original measurement .mpr instead.")


def _mpr_modules(path: str) -> list[str]:
    with open(path, "rb") as fh:
        head = fh.read()
    names, i = [], 0
    while True:
        j = head.find(b"MODULE", i)
        if j < 0:
            break
        names.append(head[j + 6:j + 16].decode("latin-1").strip())
        i = j + 6
    return names


def read_mpr(path: str, name: str | None = None) -> EISFile:
    """Read a BioLogic ``.mpr`` file via yadg."""
    mods = _mpr_modules(path)
    if "VMP Cell" in mods and "VMP Set" not in mods:
        raise UnsupportedFileError(ZFIT_MESSAGE)
    import pathlib
    import json

    from yadg.extractors import extract_from_path
    from dgbowl_schemas.yadg.dataschema_7_0.filetype import ExtractorFactory

    ft = ExtractorFactory(extractor={"filetype": "eclab.mpr"}).extractor
    prev = logging.root.manager.disable
    logging.disable(logging.WARNING)  # yadg logs a warning for ambiguous ID 174
    try:
        ds = extract_from_path(pathlib.Path(path), ft).to_dataset()
    finally:
        logging.disable(prev)

    cols, units = {}, {}
    for v in ds.data_vars:
        if v.endswith("_uncertainty") or ds[v].dims != ("uts",):
            continue
        cols[v] = ds[v].values
        units[v] = ds[v].attrs.get("units")
    df = pd.DataFrame(cols)
    technique, params = "", {}
    try:
        md = json.loads(ds.attrs.get("original_metadata", "{}"))
        technique = md.get("settings", {}).get("technique", "")
        params = md.get("params", {})
    except Exception:  # pragma: no cover - metadata is optional
        pass
    return EISFile(name or os.path.basename(path), df, units, technique, params)


def read_mpt(path: str, name: str | None = None) -> EISFile:
    """Read an EC-Lab ASCII export (``.mpt``).

    The EC-Lab header contains a line ``Nb header lines : N``; line N holds the
    tab-separated column names.  Both decimal points and decimal commas
    (regional settings) are handled.
    """
    with open(path, "rb") as fh:
        raw = fh.read()
    text = raw.decode("cp1252", errors="replace")
    lines = text.splitlines()
    n_header = 1
    technique = ""
    for i, ln in enumerate(lines[:400]):
        m = re.match(r"\s*Nb header lines\s*:\s*(\d+)", ln)
        if m:
            n_header = int(m.group(1))
        if i in (2, 3) and ln.strip() and not technique and "ASCII" not in ln:
            technique = ln.strip()
    header = lines[n_header - 1].rstrip("\r\n").split("\t")
    body = [ln for ln in lines[n_header:] if ln.strip()]
    # decimal comma?
    sample = " ".join(body[:20])
    decimal_comma = bool(re.search(r"\d,\d", sample)) and not re.search(r"\d\.\d", sample)
    rows = []
    for ln in body:
        parts = ln.rstrip("\r\n").split("\t")
        if decimal_comma:
            parts = [p.replace(",", ".") for p in parts]
        rows.append(parts)
    ncol = len(header)
    rows = [r[:ncol] + [""] * (ncol - len(r)) for r in rows]
    df = pd.DataFrame(rows, columns=header)
    df = df.loc[:, [c for c in df.columns if c.strip()]]
    df = df.apply(pd.to_numeric, errors="coerce")
    names, units = [], {}
    for c in df.columns:
        n, u = _strip_unit(c)
        names.append(n)
        units[n] = u
    df.columns = names
    df = df.loc[:, ~df.columns.duplicated()]
    return EISFile(name or os.path.basename(path), df, units, technique, {})


def read_csv3(path: str, name: str | None = None) -> EISFile:
    """Three-column text file: freq [Hz], Re(Z) [Ohm], -Im(Z) [Ohm]."""
    df = pd.read_csv(path, sep=None, engine="python", header=None, comment="#")
    df = df.apply(pd.to_numeric, errors="coerce").dropna(how="any")
    if df.shape[1] < 3:
        raise ValueError("Need at least three numeric columns: freq, Re(Z), -Im(Z)")
    df = df.iloc[:, :3]
    df.columns = ["freq", "Re(Z)", "-Im(Z)"]
    return EISFile(name or os.path.basename(path), df.reset_index(drop=True),
                   {"freq": "Hz", "Re(Z)": "Ohm", "-Im(Z)": "Ohm"}, "csv", {})


def load_file(path: str, name: str | None = None) -> EISFile:
    ext = os.path.splitext(name or path)[1].lower()
    if ext == ".mpr":
        return read_mpr(path, name)
    if ext == ".mpt":
        return read_mpt(path, name)
    if ext in (".csv", ".txt", ".dat"):
        return read_csv3(path, name)
    raise ValueError(f"Unsupported file type: {ext}")


def load_bytes(data: bytes, name: str) -> EISFile:
    """Load from an in-memory upload (used by the GUI)."""
    ext = os.path.splitext(name)[1]
    fd, tmp = tempfile.mkstemp(suffix=ext)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        return load_file(tmp, name)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


# --------------------------------------------------------------------------
# Splitting into spectra
# --------------------------------------------------------------------------

def _first_present(df, names):
    for n in names:
        if n in df:
            return n
    return None


def sweep_boundaries(freq: np.ndarray) -> np.ndarray:
    """Start indices of individual frequency sweeps.

    A new sweep starts whenever the frequency steps in the direction opposite to
    the dominant sweep direction (e.g. from 50 mHz back up to 1 MHz).
    """
    if len(freq) < 2:
        return np.array([0])
    d = np.diff(np.log(freq))
    nz = d[d != 0]
    direction = np.sign(np.median(nz)) if len(nz) else -1.0
    starts = np.where(direction * d < 0)[0] + 1
    return np.r_[0, starts]


def split_spectra(f: EISFile, channel: str, method: str = "auto") -> list[Spectrum]:
    """Split all rows of an EIS file into individual spectra.

    method:
      * ``"auto"``   – new spectrum at every frequency-sweep restart *or* change
        of an EC-Lab loop counter (cycle number / z cycle / Ns).
      * ``"sweep"``  – frequency-sweep restarts only.
      * any counter column name – split where that column changes value.
    """
    d = f.data
    if "freq" not in d:
        raise KeyError(f"{f.name}: no frequency column")
    Zall = f.impedance(channel)
    freq_all = d["freq"].to_numpy(float)
    mask = (freq_all > 0) & np.isfinite(Zall.real) & np.isfinite(Zall.imag)
    rows = np.where(mask)[0]
    if len(rows) == 0:
        return []
    freq = freq_all[rows]
    sub = d.iloc[rows].reset_index(drop=True)

    b = set()
    if method in ("auto", "sweep"):
        b |= set(sweep_boundaries(freq).tolist())
    counters = [method] if method in d.columns else (
        [c for c in ("cycle number", "z cycle", "Ns") if c in d] if method == "auto" else [])
    for c in counters:
        v = sub[c].to_numpy()
        b |= set((np.where(v[1:] != v[:-1])[0] + 1).tolist())
    # rows are only contiguous inside the masked set; a gap in row numbers
    # (e.g. an OCV period between two EIS steps) also separates spectra
    b |= set((np.where(np.diff(rows) > 1)[0] + 1).tolist())
    b.add(0)
    starts = np.array(sorted(b))
    ends = np.r_[starts[1:], len(rows)]

    # cumulative charge from the full record (trapezoid of I over time)
    q_cum = None
    tcol, icol = _first_present(d, ["time"]), _first_present(d, ["<I>", "I"])
    if tcol and icol:
        t = d[tcol].to_numpy(float)
        i_ma = d[icol].to_numpy(float)
        if f.units.get(icol) in ("A",):
            i_ma = i_ma * 1e3
        dq = np.r_[0.0, 0.5 * (i_ma[1:] + i_ma[:-1]) * np.diff(t)] / 3600.0  # mA h
        q_cum = np.nancumsum(dq)

    # direction of the DC current (EC-Lab convention: I > 0 = oxidation at the
    # WE = "charge"), and the charge passed since the current last reversed
    rev_start = None
    i_thr = None
    if icol:
        i_full = d[icol].to_numpy(float) * (1e3 if f.units.get(icol) == "A" else 1.0)
        imax = np.nanmax(np.abs(i_full)) if np.any(np.isfinite(i_full)) else 0.0
        if imax > 0:
            i_thr = DIRECTION_THRESHOLD * imax
            sg = np.where(i_full > i_thr, 1, np.where(i_full < -i_thr, -1, 0))
            # carry the last non-zero sign through rests: a rest does not end a step
            idx = np.where(sg != 0, np.arange(len(sg)), 0)
            np.maximum.accumulate(idx, out=idx)
            ff = np.where(sg[idx] != 0, sg[idx], 0)
            change = np.r_[0, np.where(ff[1:] != ff[:-1])[0] + 1]
            rev_start = np.zeros(len(ff), int)
            rev_start[change] = change
            np.maximum.accumulate(rev_start, out=rev_start)

    ewe = _first_present(sub, ["<Ewe>", "Ewe"])
    ece = _first_present(sub, ["<Ece>", "Ece"])
    cur = _first_present(sub, ["<I>", "I"])
    out = []
    dir_count = {1: 0, -1: 0, 0: 0}
    for k, (s, e) in enumerate(zip(starts, ends), start=1):
        seg = sub.iloc[s:e]
        meta = {"n_points": int(e - s)}
        for c in COUNTER_COLUMNS:
            if c in seg:
                meta[c] = int(seg[c].iloc[0])
        if "time" in seg:
            meta["time_start_s"] = float(seg["time"].iloc[0])
            meta["time_h"] = float(seg["time"].iloc[0]) / 3600.0
        if ewe:
            meta["Ewe_V"] = float(np.nanmean(seg[ewe]))
        if ece:
            meta["Ece_V"] = float(np.nanmean(seg[ece]))
        if ewe and ece:
            meta["Ecell_V"] = meta["Ewe_V"] - meta["Ece_V"]
        if cur:
            meta["I_mA"] = float(np.nanmean(seg[cur])) * (1e3 if f.units.get(cur) == "A" else 1.0)
        if q_cum is not None:
            meta["Q_cum_mAh"] = float(q_cum[rows[s]])
        if cur and i_thr is not None:
            i_m = meta["I_mA"]
            direction = 1 if i_m > i_thr else (-1 if i_m < -i_thr else 0)
            dir_count[direction] += 1
            meta["direction"] = direction
            meta["direction #"] = dir_count[direction]
            if q_cum is not None and rev_start is not None and direction != 0:
                r0 = rows[s]
                meta["Q_step_mAh"] = float(abs(q_cum[r0] - q_cum[rev_start[r0]]))
        extra = {c: seg[c].to_numpy(float).copy() for c in HARMONIC_COLUMNS if c in seg}
        out.append(Spectrum(k, freq[s:e].copy(), Zall[rows[s:e]].copy(), meta, f.name, extra))
    return out


# |<I>| above this fraction of the file's max |I| counts as charge / discharge
DIRECTION_THRESHOLD = 0.01
DIRECTION_NAMES = {1: "charge", -1: "discharge", 0: "rest"}


# EC-Lab harmonic analysis (all in %): total harmonic distortion, noise-to-signal
# ratios.  Recorded only when enabled in the technique settings.
HARMONIC_COLUMNS = ["THD Ewe", "THD I", "NSD Ewe", "NSD I", "NSR Ewe", "NSR I"]


def spectrum_warnings(s: "Spectrum") -> list[str]:
    """Plausibility checks on one spectrum.  Each message states the evidence;
    they are prompts to check the measurement, not diagnoses."""
    w = []
    neg = int(np.sum(s.Z.real < 0))
    if neg:
        fneg = s.freq[s.Z.real < 0]
        w.append(f"{neg} point(s) with Re(Z) < 0 ({fneg.min():.3g}–{fneg.max():.3g} Hz). A passive cell cannot have a "
                 "negative real impedance; this usually indicates wiring/instrument artefacts - exclude these points.")
    e = s.meta.get("Ewe_V")
    mod = np.abs(s.Z)
    if e is not None and abs(e) < 0.01 and mod.max() < 5 and np.max(np.degrees(np.abs(np.angle(s.Z)))) < 45:
        w.append(f"Cell voltage ≈ {1e3 * e:.2g} mV and |Z| ≤ {mod.max():.3g} Ω with little capacitive phase at all "
                 "frequencies: this is consistent with a short-circuited cell or a shorted connection.")
    return w


# --------------------------------------------------------------------------
# Cycle selection
# --------------------------------------------------------------------------

def parse_selection(text: str, available: list[int]) -> list[int]:
    """Parse a selection such as ``"all"``, ``"5"``, ``"1,3,7-12"`` or
    ``"1-179:10"`` (every 10th) and return the sorted subset of *available*."""
    avail = sorted(set(int(a) for a in available))
    t = (text or "").strip().lower()
    if t in ("", "all", "*"):
        return avail
    chosen: set[int] = set()
    for tok in re.split(r"[,\s;]+", t):
        if not tok:
            continue
        m = re.fullmatch(r"(-?\d+)\s*-\s*(-?\d+)(?::(\d+))?", tok)
        if m:
            a, b_, step = int(m.group(1)), int(m.group(2)), int(m.group(3) or 1)
            if step <= 0:
                raise ValueError(f"Bad step in {tok!r}")
            lo, hi = min(a, b_), max(a, b_)
            chosen |= set(range(lo, hi + 1, step))
        elif re.fullmatch(r"-?\d+", tok):
            chosen.add(int(tok))
        elif tok in ("last",):
            chosen.add(avail[-1])
        else:
            raise ValueError(f"Cannot understand {tok!r}. Use e.g. 1,3,5-10 or 1-100:5 or all")
    return [a for a in avail if a in chosen]


def select_spectra(spectra: list[Spectrum], text: str, by: str = "index") -> list[Spectrum]:
    """Select spectra by sequential index (``by="index"``), by an EC-Lab
    counter stored in ``meta`` (e.g. ``by="cycle number"``), or among the
    spectra recorded during charge / discharge / rest only (``by="charge"`` etc.;
    the numbers then count those spectra 1…N in time order)."""
    if by in ("charge", "discharge", "rest"):
        want = {v: k for k, v in DIRECTION_NAMES.items()}[by]
        spectra = [s for s in spectra if s.meta.get("direction") == want]
        keys = [s.meta.get("direction #") for s in spectra]
    elif by == "index":
        keys = [s.index for s in spectra]
    else:
        keys = [s.meta.get(by) for s in spectra]
    chosen = set(parse_selection(text, [k for k in keys if k is not None]))
    return [s for s, k in zip(spectra, keys) if k in chosen]


def trim_spectrum(s: Spectrum, fmin=None, fmax=None, drop_inductive=False) -> Spectrum:
    m = np.ones(len(s.freq), bool)
    if fmin:
        m &= s.freq >= fmin
    if fmax:
        m &= s.freq <= fmax
    if drop_inductive:
        m &= s.Z.imag < 0  # keep only capacitive points (-Im(Z) > 0)
    return s.copy_with(s.freq[m], s.Z[m], m)


def spectra_table(spectra: list[Spectrum]) -> pd.DataFrame:
    rows = []
    for s in spectra:
        r = {"spectrum #": s.index}
        if "direction" in s.meta:
            r["step"] = DIRECTION_NAMES[s.meta["direction"]]
        r.update(s.meta)
        r["f_max (Hz)"] = float(s.freq.max())
        r["f_min (Hz)"] = float(s.freq.min())
        rows.append(r)
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# Time-domain data (voltage, current, capacity)
# --------------------------------------------------------------------------

def _to_mA(v, unit):
    return v * 1e3 if unit == "A" else v


def _to_mAh(v, unit):
    if unit == "C":
        return v / 3.6
    if unit in ("A·h", "A.h", "Ah"):
        return v * 1e3
    return v  # mA·h


def time_series(f: EISFile) -> pd.DataFrame:
    """All rows of a file as a tidy time series.

    Columns (when available):
      t_s, E_WE_V, E_CE_V, E_Cell_V (= E_WE - E_CE), I_mA,
      Q_int_mAh   cumulative trapezoidal integral of I dt (always computed),
      Q_file_mAh  EC-Lab's (Q-Qo) converted to mA h,
      Q_half_mAh  |charge| within each half cycle: EC-Lab's 'Q charge or
                  discharge' if recorded, otherwise the integral of I dt
                  restarted at every change of 'half cycle',
      is_eis      row belongs to an impedance measurement (freq > 0),
      plus the EC-Lab counters (cycle number, half cycle, z cycle, Ns).
    """
    d, u = f.data, f.units
    out = pd.DataFrame(index=d.index)
    if "time" not in d:
        raise KeyError(f"{f.name}: no time column")
    t = d["time"].to_numpy(float)
    out["t_s"] = t
    ewe = _first_present(d, ["Ewe", "<Ewe>"])
    ece = _first_present(d, ["Ece", "<Ece>"])
    cur = _first_present(d, ["I", "<I>"])
    if ewe:
        out["E_WE_V"] = d[ewe].to_numpy(float)
    if ece:
        out["E_CE_V"] = d[ece].to_numpy(float)
    if ewe and ece:
        out["E_Cell_V"] = out["E_WE_V"] - out["E_CE_V"]
    if cur:
        i = _to_mA(d[cur].to_numpy(float), u.get(cur))
        out["I_mA"] = i
        dq = np.r_[0.0, 0.5 * (i[1:] + i[:-1]) * np.diff(t)] / 3600.0
        dq[~np.isfinite(dq)] = 0.0
        out["Q_int_mAh"] = np.cumsum(dq)
        if "Q charge or discharge" in d:
            # Column ID 211 is stored in mA h (galvani: 'Q charge/discharge/mA.h'); yadg 7.0.1
            # labels it 'C', but the values equal the integral of I dt in mA h (ratio 1.0000,
            # verified in tests), so the unit label is ignored here.
            out["Q_half_mAh"] = np.abs(d["Q charge or discharge"].to_numpy(float))
        elif "half cycle" in d:
            hc = d["half cycle"].to_numpy()
            seg = np.r_[0, np.cumsum(hc[1:] != hc[:-1])]
            qh = np.zeros(len(t))
            for sgm in np.unique(seg):
                m = np.where(seg == sgm)[0]
                qh[m] = np.abs(np.cumsum(np.r_[0.0, dq[m[1:]]]))
            out["Q_half_mAh"] = qh
    if "(Q-Qo)" in d:
        out["Q_file_mAh"] = _to_mAh(d["(Q-Qo)"].to_numpy(float), u.get("(Q-Qo)"))
    out["is_eis"] = (d["freq"].to_numpy(float) > 0) if "freq" in d else False
    for c in COUNTER_COLUMNS:
        if c in d:
            out[c] = d[c].to_numpy()
    return out.reset_index(drop=True)


def admittance(Z):
    """Y = 1/Z (S)."""
    return 1.0 / np.asarray(Z, complex)
