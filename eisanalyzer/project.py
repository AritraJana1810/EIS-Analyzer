"""
Project files (.eisproj): a zip archive containing

  project.json   settings and analysis results (plain JSON)
  data/<name>    the original measurement files, so a project opens anywhere

Results are encoded with explicit type tags and rebuilt only for a fixed set
of known classes; no pickle is used, so opening a project file from someone
else cannot execute code.
"""
from __future__ import annotations

import dataclasses
import io as _io
import json
import zipfile

import numpy as np
import pandas as pd

from .drt import DRTResult
from .fitting import FitResult
from .io import Spectrum
from .kk import KKResult

FORMAT = "eisanalyzer-project"
VERSION = 1
_CLASSES = {c.__name__: c for c in (FitResult, DRTResult, KKResult, Spectrum)}


def encode(o):
    if dataclasses.is_dataclass(o) and type(o).__name__ in _CLASSES:
        return {"__type__": type(o).__name__,
                "fields": {f.name: encode(getattr(o, f.name)) for f in dataclasses.fields(o)}}
    if isinstance(o, np.ndarray):
        if np.iscomplexobj(o):
            return {"__type__": "cndarray", "re": o.real.tolist(), "im": o.imag.tolist()}
        return {"__type__": "ndarray", "dtype": str(o.dtype), "data": o.tolist()}
    if isinstance(o, pd.DataFrame):
        return {"__type__": "DataFrame", "json": o.to_json(orient="split", double_precision=15)}
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, complex):
        return {"__type__": "complex", "re": o.real, "im": o.imag}
    if isinstance(o, tuple):
        return {"__type__": "tuple", "items": [encode(v) for v in o]}
    if isinstance(o, dict):
        if all(isinstance(k, str) for k in o):
            return {"__type__": "dict", "items": {k: encode(v) for k, v in o.items()}}
        return {"__type__": "kdict", "items": [[encode(k), encode(v)] for k, v in o.items()]}
    if isinstance(o, list):
        return [encode(v) for v in o]
    if isinstance(o, float) and not np.isfinite(o):
        return {"__type__": "float", "repr": repr(o)}
    if o is None or isinstance(o, (str, int, float, bool)):
        return o
    raise TypeError(f"Cannot store object of type {type(o).__name__} in a project")


def decode(o):
    if isinstance(o, list):
        return [decode(v) for v in o]
    if not isinstance(o, dict):
        return o
    t = o.get("__type__")
    if t is None:
        return {k: decode(v) for k, v in o.items()}
    if t == "ndarray":
        return np.array(o["data"], dtype=o["dtype"])
    if t == "cndarray":
        return np.array(o["re"], float) + 1j * np.array(o["im"], float)
    if t == "DataFrame":
        return pd.read_json(_io.StringIO(o["json"]), orient="split")
    if t == "complex":
        return complex(o["re"], o["im"])
    if t == "float":
        return float(o["repr"])
    if t == "tuple":
        return tuple(decode(v) for v in o["items"])
    if t == "dict":
        return {k: decode(v) for k, v in o["items"].items()}
    if t == "kdict":
        return {_hashable(decode(k)): decode(v) for k, v in o["items"]}
    if t in _CLASSES:
        cls = _CLASSES[t]
        names = {f.name for f in dataclasses.fields(cls)}
        kw = {k: decode(v) for k, v in o["fields"].items() if k in names}
        return cls(**kw)
    raise ValueError(f"Unknown object type in project file: {t!r}")


def _hashable(k):
    return tuple(_hashable(v) for v in k) if isinstance(k, list) else k


def save_project(path: str, files: dict[str, bytes], settings: dict, results: dict) -> str:
    """files: {name: raw bytes}; settings/results: JSON-able after :func:`encode`."""
    doc = {"format": FORMAT, "version": VERSION, "settings": encode(settings), "results": encode(results),
           "files": sorted(files)}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.json", json.dumps(doc))
        for name, data in files.items():
            z.writestr(f"data/{name}", data)
    return path


def load_project(path: str):
    """Returns (files {name: bytes}, settings, results)."""
    with zipfile.ZipFile(path) as z:
        doc = json.loads(z.read("project.json"))
        if doc.get("format") != FORMAT:
            raise ValueError("Not an EIS Analyzer project file")
        if doc.get("version", 0) > VERSION:
            raise ValueError("This project was saved by a newer version of EIS Analyzer")
        files = {}
        for name in doc.get("files", []):
            if "/" in name or "\\" in name or name.startswith("."):
                raise ValueError(f"Unsafe file name in project: {name!r}")
            files[name] = z.read(f"data/{name}")
    return files, decode(doc["settings"]), decode(doc["results"])
