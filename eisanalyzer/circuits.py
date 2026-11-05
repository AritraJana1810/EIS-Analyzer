"""
Equivalent-circuit models built from a text description.

Syntax (same convention as impedance.py, Murbach et al., JOSS 5 (2020) 2349):
    ``-``        series connection
    ``p(a,b)``   parallel connection of two or more sub-circuits
    element names = type prefix + free suffix, e.g. ``R0``, ``Rct``, ``CPE1``

Example:  ``R0-p(R1,CPE1)-p(R2,CPE2)-Wo1``

Element impedances (omega = 2*pi*f, j = sqrt(-1)):

=======  ==========================================  =======================
prefix   impedance                                   parameters
=======  ==========================================  =======================
R        R                                           R [Ohm]
C        1 / (j omega C)                             C [F]
L        j omega L                                   L [H]
CPE / Q  1 / (Q (j omega)^a)                         Q [F s^(a-1)], a [-]
W        sigma (1 - j) / sqrt(omega)                 sigma [Ohm s^-1/2]
         (semi-infinite Warburg)
Wo       R coth(sqrt(j omega tau)) / sqrt(j omega tau) R [Ohm], tau [s]
         (finite-space / reflective / "open" Warburg)
Ws       R tanh(sqrt(j omega tau)) / sqrt(j omega tau) R [Ohm], tau [s]
         (finite-length / transmissive / "short" Warburg)
G        R / sqrt(1 + j omega tau)  (Gerischer)       R [Ohm], tau [s]
=======  ==========================================  =======================

All definitions are cross-checked numerically against impedance.py 1.7.1 in
tests/test_circuits.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np


def _coth(z):
    return 1.0 / np.tanh(z)


# prefix -> (param suffixes, units, function(params, omega), default guess, default bounds)
ELEMENTS = {
    "R": (("",), ("Ohm",), lambda p, w: p[0] * np.ones_like(w, dtype=complex)),
    "C": (("",), ("F",), lambda p, w: 1.0 / (1j * w * p[0])),
    "L": (("",), ("H",), lambda p, w: 1j * w * p[0]),
    "CPE": (("_Q", "_a"), ("F s^(a-1)", "-"), lambda p, w: 1.0 / (p[0] * (1j * w) ** p[1])),
    "W": (("",), ("Ohm s^-1/2",), lambda p, w: p[0] * (1 - 1j) / np.sqrt(w)),
    "Wo": (("_R", "_tau"), ("Ohm", "s"),
           lambda p, w: p[0] * _coth(np.sqrt(1j * w * p[1])) / np.sqrt(1j * w * p[1])),
    "Ws": (("_R", "_tau"), ("Ohm", "s"),
           lambda p, w: p[0] * np.tanh(np.sqrt(1j * w * p[1])) / np.sqrt(1j * w * p[1])),
    "G": (("_R", "_tau"), ("Ohm", "s"), lambda p, w: p[0] / np.sqrt(1 + 1j * w * p[1])),
}
ALIASES = {"Q": "CPE"}
# order matters: longest prefixes first
_ELEM_RE = re.compile(r"(CPE|Wo|Ws|Q|R|C|L|W|G)([A-Za-z0-9_]*)$")

ELEMENT_HELP = {
    "R": "Resistor",
    "C": "Ideal capacitor",
    "L": "Inductor",
    "CPE": "Constant-phase element (alias Q); a = 1 is a capacitor",
    "W": "Semi-infinite Warburg",
    "Wo": "Finite-space (reflective/blocking) Warburg",
    "Ws": "Finite-length (transmissive) Warburg",
    "G": "Gerischer element",
}


@dataclass
class Param:
    name: str
    unit: str
    element: str
    kind: str  # element type
    sub: str   # suffix ("", "_Q", "_a", ...)


class CircuitSyntaxError(ValueError):
    pass


class Circuit:
    def __init__(self, text: str):
        self.text = text.replace(" ", "")
        if not self.text:
            raise CircuitSyntaxError("Empty circuit")
        self._pos = 0
        self.elements: list[tuple[str, str]] = []  # (name, kind)
        self.tree = self._parse_series()
        if self._pos != len(self.text):
            raise CircuitSyntaxError(f"Unexpected character {self.text[self._pos]!r} at position {self._pos}")
        names = [n for n, _ in self.elements]
        dup = {n for n in names if names.count(n) > 1}
        if dup:
            raise CircuitSyntaxError(f"Element names must be unique: {sorted(dup)}")
        self.params: list[Param] = []
        for name, kind in self.elements:
            subs, units, _ = ELEMENTS[kind]
            for s, u in zip(subs, units):
                self.params.append(Param(name + s, u, name, kind, s))
        self._index = {}
        i = 0
        for name, kind in self.elements:
            n = len(ELEMENTS[kind][0])
            self._index[name] = slice(i, i + n)
            i += n

    # ---------------- parser -----------------
    def _peek(self):
        return self.text[self._pos] if self._pos < len(self.text) else ""

    def _parse_series(self):
        items = [self._parse_term()]
        while self._peek() == "-":
            self._pos += 1
            items.append(self._parse_term())
        return ("s", items) if len(items) > 1 else items[0]

    def _parse_term(self):
        if self.text.startswith("p(", self._pos):
            self._pos += 2
            items = [self._parse_series()]
            while self._peek() == ",":
                self._pos += 1
                items.append(self._parse_series())
            if self._peek() != ")":
                raise CircuitSyntaxError(f"Missing ')' at position {self._pos}")
            self._pos += 1
            if len(items) < 2:
                raise CircuitSyntaxError("p(...) needs at least two branches")
            return ("p", items)
        m = re.match(r"[A-Za-z][A-Za-z0-9_]*", self.text[self._pos:])
        if not m:
            raise CircuitSyntaxError(f"Expected an element at position {self._pos}")
        name = m.group(0)
        em = _ELEM_RE.match(name)
        if not em:
            raise CircuitSyntaxError(
                f"Unknown element {name!r}. Allowed prefixes: {', '.join(list(ELEMENTS) + list(ALIASES))}")
        kind = ALIASES.get(em.group(1), em.group(1))
        self._pos += len(name)
        self.elements.append((name, kind))
        return ("e", name, kind)

    # ---------------- evaluation -----------------
    @property
    def param_names(self) -> list[str]:
        return [p.name for p in self.params]

    def impedance(self, p, freq) -> np.ndarray:
        p = np.asarray(p, float)
        w = 2 * np.pi * np.asarray(freq, float)
        if len(p) != len(self.params):
            raise ValueError(f"Expected {len(self.params)} parameters, got {len(p)}")

        def ev(node):
            if node[0] == "e":
                return ELEMENTS[node[2]][2](p[self._index[node[1]]], w)
            if node[0] == "s":
                return sum(ev(n) for n in node[1])
            return 1.0 / sum(1.0 / ev(n) for n in node[1])

        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            return ev(self.tree)

    # ---------------- guesses -----------------
    def default_guess(self, freq=None, Z=None):
        """Data-informed but deliberately simple initial values and bounds.
        Users are expected to refine them."""
        if Z is not None and len(Z):
            re_ = np.real(Z)
            r_hf = max(float(np.min(re_)), 1e-3)
            span = max(float(np.max(re_) - np.min(re_)), 1e-3)
        else:
            r_hf, span = 1.0, 10.0
        n_rlike = max(sum(1 for _, k in self.elements if k in ("R", "Wo", "Ws", "G")) - 1, 1)
        first_r = True
        guess, lo, hi = [], [], []
        for prm in self.params:
            k, s = prm.kind, prm.sub
            if k == "R":
                g = r_hf if first_r else span / n_rlike
                first_r = False
                b = (1e-6, 1e6)
            elif k == "C":
                g, b = 1e-5, (1e-12, 1e2)
            elif k == "L":
                g, b = 1e-7, (1e-12, 1e-2)
            elif k == "CPE":
                g, b = ((1e-4, (1e-12, 1e2)) if s == "_Q" else (0.85, (0.3, 1.0)))
            elif k == "W":
                g, b = span / 2, (1e-6, 1e6)
            elif k in ("Wo", "Ws"):
                g, b = ((span / n_rlike, (1e-6, 1e6)) if s == "_R" else (10.0, (1e-6, 1e6)))
            elif k == "G":
                g, b = ((span / n_rlike, (1e-6, 1e6)) if s == "_R" else (1e-3, (1e-9, 1e6)))
            else:  # pragma: no cover
                g, b = 1.0, (1e-12, 1e12)
            guess.append(g)
            lo.append(b[0])
            hi.append(b[1])
        return np.array(guess), np.array(lo), np.array(hi)


PRESETS = {
    "Randles (CPE) + Warburg": "R0-p(R1,CPE1)-W1",
    "SEI + charge transfer": "R0-p(R1,CPE1)-p(R2,CPE2)",
    "SEI + charge transfer + finite diffusion": "R0-p(R1,CPE1)-p(R2,CPE2)-Wo1",
    "SEI + CT + diffusion + inductance": "L0-R0-p(R1,CPE1)-p(R2,CPE2)-Wo1",
    "Randles, CT in series with diffusion": "R0-p(CPE1,R1-W1)",
    "Two RC (ideal C)": "R0-p(R1,C1)-p(R2,C2)",
    "Single ZARC": "R0-p(R1,CPE1)",
}


def area_unit(unit: str) -> str:
    """Unit of a parameter when the impedance is area-normalised (Z·A, Ohm cm2).

    Z_n = Z·A, so resistive/inductive quantities scale with A (R·A, L·A,
    sigma·A) and capacitive ones with 1/A (C/A, Q/A); tau and a are unchanged."""
    return {"Ohm": "Ohm cm2", "H": "H cm2", "Ohm s^-1/2": "Ohm cm2 s^-1/2",
            "F": "F cm-2", "F s^(a-1)": "F s^(a-1) cm-2"}.get(unit, unit)
