"""Application state shared by all pages, and a background-task runner."""
from __future__ import annotations

import traceback

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from .. import io as eio


META_LABELS = {
    "spectrum #": "Spectrum #",
    "cycle number": "EC-Lab cycle number",
    "z cycle": "EC-Lab z cycle",
    "half cycle": "EC-Lab half cycle",
    "Ewe_V": "⟨Ewe⟩ (V)",
    "Ece_V": "⟨Ece⟩ (V)",
    "Ecell_V": "⟨Ewe⟩ − ⟨Ece⟩ (V)",
    "I_mA": "⟨I⟩ (mA)",
    "time_h": "Time (h)",
    "Q_cum_mAh": "Net charge passed, ∫I dt (mA h)",
    "Q_step_mAh": "Charge since last current reversal (mA h)",
    "direction": "Current direction (+1 charge, −1 discharge)",
}

# "Select by" options for spectra recorded during charge / discharge / rest
DIRECTION_SELECT = [("charge", "Charge spectra (I > 0)"), ("discharge", "Discharge spectra (I < 0)"),
                    ("rest", "Rest spectra (I ≈ 0)")]


def direction_options(spectra):
    """Select-by entries for the current directions present in *spectra*."""
    present = {s.meta.get("direction") for s in spectra}
    want = {"charge": 1, "discharge": -1, "rest": 0}
    if len(present - {None}) < 2:          # only one direction: nothing to separate
        return []
    return [(k, t) for k, t in DIRECTION_SELECT if want[k] in present]

CHANNEL_SHORT = {"WE (Ewe/I)": "WE", "CE (Ece/I)": "CE", "Cell (WE-CE)": "Cell"}


def meta_value(s, key):
    return s.index if key == "spectrum #" else s.meta.get(key, float("nan"))


# ---------------------------------------------------------------------------
class _Signals(QObject):
    progress = Signal(int, int)
    finished = Signal(object)
    failed = Signal(str)


class Task(QRunnable):
    """Run ``fn(*args, progress=cb, **kw)`` in the global thread pool."""

    def __init__(self, fn, *args, with_progress=False, **kw):
        super().__init__()
        self.fn, self.args, self.kw = fn, args, kw
        self.with_progress = with_progress
        self.signals = _Signals()
        self.setAutoDelete(False)

    @Slot()
    def run(self):
        try:
            if self.with_progress:
                self.kw["progress"] = lambda i, n: self.signals.progress.emit(int(i), int(n))
            out = self.fn(*self.args, **self.kw)
            self.signals.finished.emit(out)
        except Exception as e:  # noqa: BLE001
            self.signals.failed.emit(f"{e}\n\n{traceback.format_exc(limit=4)}")


_running: set = set()


def run_task(task: Task, on_done=None, on_error=None, on_progress=None):
    _running.add(task)

    def _done(x):
        _running.discard(task)
        if on_done:
            on_done(x)

    def _err(m):
        _running.discard(task)
        if on_error:
            on_error(m)

    task.signals.finished.connect(_done)
    task.signals.failed.connect(_err)
    if on_progress:
        task.signals.progress.connect(on_progress)
    QThreadPool.globalInstance().start(task)
    return task


# ---------------------------------------------------------------------------
class AppState(QObject):
    filesChanged = Signal()
    spectraChanged = Signal()      # file / channel / split / selection / filter changed
    currentChanged = Signal()      # current spectrum changed
    resultsChanged = Signal()

    def __init__(self):
        super().__init__()
        self.files: dict[str, eio.EISFile] = {}
        self.paths: dict[str, str] = {}
        self.active: str | None = None
        self.channel: str | None = None
        self.split_method = "auto"
        self.select_by = "index"
        self.selection_text = "all"
        self.fmin = None
        self.fmax = None
        self.drop_inductive = False
        self.spectra_all: list = []
        self.selected: list = []
        self.current = None
        # results keyed by (file, channel)
        self.fit_single = None
        self.fit_batch: dict = {}
        self.drt_single = None
        self.drt_batch: dict = {}
        self._split_cache: dict = {}
        self.selection_error = ""
        self.areas: dict[str, float] = {}     # electrode area (cm2) per file
        self.masses: dict[str, float] = {}    # active mass (mg) per file
        self.raw: dict[str, bytes] = {}       # original file bytes (for projects)

    # ------------------------------------------------------------------
    @property
    def ef(self):
        return self.files.get(self.active) if self.active else None

    def key(self):
        return (self.active, self.channel)

    def add_file(self, name, ef, path="", raw=None):
        self.files[name] = ef
        self.paths[name] = path
        if raw is None and path:
            try:
                with open(path, "rb") as fh:
                    raw = fh.read()
            except OSError:
                raw = None
        if raw is not None:
            self.raw[name] = raw
        self.filesChanged.emit()
        self.set_active(name)

    def remove_file(self, name):
        self.files.pop(name, None)
        self.paths.pop(name, None)
        self.raw.pop(name, None)
        self.areas.pop(name, None)
        self.masses.pop(name, None)
        self._split_cache = {k: v for k, v in self._split_cache.items() if k[0] != name}
        for d in (self.fit_batch, self.drt_batch):
            for k in [k for k in d if k[0] == name]:
                d.pop(k)
        if self.active == name:
            self.active = next(iter(self.files), None)
        self.filesChanged.emit()
        self.recompute()

    def set_active(self, name):
        self.active = name
        ef = self.ef
        if ef is not None:
            chans = ef.available_channels()
            if self.channel not in chans:
                self.channel = chans[0] if chans else None
            if self.split_method not in ["auto", "sweep"] + ef.counters():
                self.split_method = "auto"
        self.recompute()

    def recompute(self):
        ef = self.ef
        if ef is None or self.channel is None:
            self.spectra_all, self.selected, self.current = [], [], None
            self.spectraChanged.emit()
            self.currentChanged.emit()
            return
        ck = (self.active, self.channel, self.split_method)
        if ck not in self._split_cache:
            self._split_cache[ck] = eio.split_spectra(ef, self.channel, self.split_method)
        self.spectra_all = self._split_cache[ck]
        self.apply_selection(emit_current=True)

    def apply_selection(self, emit_current=True):
        self.selection_error = ""
        try:
            sel = eio.select_spectra(self.spectra_all, self.selection_text, by=self.select_by)
        except ValueError as e:
            self.selection_error = str(e)
            sel = []
        sel = [eio.trim_spectrum(s, self.fmin, self.fmax, self.drop_inductive) for s in sel]
        from . import units
        area = self.areas.get(self.active)
        units.AREA = area
        if area:
            sel = [s.copy_with(s.freq, s.Z * area, slice(None)) for s in sel]
        self.selected = [s for s in sel if len(s.freq) >= 5]
        cur_idx = self.current.index if self.current is not None else None
        self.current = next((s for s in self.selected if s.index == cur_idx), self.selected[0] if self.selected else None)
        self.spectraChanged.emit()
        if emit_current:
            self.currentChanged.emit()

    def set_current(self, index):
        s = next((s for s in self.selected if s.index == index), None)
        if s is not None and s is not self.current:
            self.current = s
            self.currentChanged.emit()

    def data_settings(self, name=None) -> dict:
        """Settings that change the analysed points: a batch merges only with
        another batch made with the same ones."""
        name = name or self.active
        return {"fmin": self.fmin, "fmax": self.fmax, "drop_inductive": self.drop_inductive,
                "area": self.areas.get(name), "split": self.split_method}

    def meta_keys(self):
        if not self.spectra_all:
            return ["spectrum #"]
        m = self.spectra_all[0].meta
        return ["spectrum #"] + [k for k in META_LABELS if k != "spectrum #" and k in m]

    def info(self) -> dict:
        d = {"source file": self.active or "", "path": self.paths.get(self.active, ""),
             "impedance channel": self.channel or "", "spectrum split": self.split_method,
             "selection": f"{self.selection_text} (by {self.select_by})",
             "f min (Hz)": self.fmin if self.fmin else "none", "f max (Hz)": self.fmax if self.fmax else "none",
             "inductive points dropped": self.drop_inductive}
        ef = self.ef
        if ef is not None:
            d["technique"] = ef.technique
        a = self.areas.get(self.active)
        d["electrode area (cm2)"] = a if a else "not set (impedance in Ohm)"
        if a:
            d["impedance normalisation"] = "Z x area (Ohm cm2); capacitances per cm2"
        return d

    def spectra_for(self, name, channel, text="1", by="index"):
        """Selected, filtered and area-normalised spectra of any loaded file."""
        ef = self.files.get(name)
        if ef is None or channel not in ef.available_channels():
            return []
        ck = (name, channel, self.split_method)
        if ck not in self._split_cache:
            self._split_cache[ck] = eio.split_spectra(ef, channel, self.split_method)
        sp = eio.select_spectra(self._split_cache[ck], text, by=by)
        sp = [eio.trim_spectrum(s, self.fmin, self.fmax, self.drop_inductive) for s in sp]
        a = self.areas.get(name)
        if a:
            sp = [s.copy_with(s.freq, s.Z * a, slice(None)) for s in sp]
        return [s for s in sp if len(s.freq) >= 5]
