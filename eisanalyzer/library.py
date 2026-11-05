"""User library of equivalent circuits (name, circuit, initial values, bounds,
fixed flags).  Stored as JSON; can be exported/imported to share circuits."""
from __future__ import annotations

import json

from .circuits import Circuit

FORMAT = "eisanalyzer-circuit-library"


def validate(entry: dict) -> dict:
    c = Circuit(entry["circuit"])
    n = len(c.params)
    e = {"name": str(entry["name"]).strip() or c.text, "circuit": c.text}
    for k in ("p0", "lower", "upper"):
        if entry.get(k) is not None:
            v = [float(x) for x in entry[k]]
            if len(v) != n:
                raise ValueError(f"{e['name']}: '{k}' has {len(v)} values, circuit needs {n}")
            e[k] = v
    if entry.get("fixed") is not None:
        f = [bool(x) for x in entry["fixed"]]
        if len(f) != n:
            raise ValueError(f"{e['name']}: 'fixed' has {len(f)} values, circuit needs {n}")
        e["fixed"] = f
    if entry.get("note"):
        e["note"] = str(entry["note"])
    return e


def dumps(entries: list) -> str:
    return json.dumps({"format": FORMAT, "version": 1, "circuits": [validate(e) for e in entries]}, indent=1)


def loads(text: str) -> list:
    d = json.loads(text)
    if isinstance(d, dict) and d.get("format") == FORMAT:
        items = d.get("circuits", [])
    elif isinstance(d, list):
        items = d
    else:
        raise ValueError("Not an EIS Analyzer circuit library")
    return [validate(e) for e in items]


def merge(existing: list, new: list) -> list:
    """Entries of ``new`` replace entries with the same name."""
    names = {e["name"] for e in new}
    return [e for e in existing if e["name"] not in names] + list(new)
