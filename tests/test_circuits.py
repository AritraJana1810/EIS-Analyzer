import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from eisanalyzer.circuits import Circuit, CircuitSyntaxError, PRESETS  # noqa: E402

F = np.logspace(6, -2, 60)

CASES = [
    ("R0-p(R1,C1)", [5, 20, 1e-5]),
    ("R0-p(R1,CPE1)-W1", [5, 20, 1e-4, 0.8, 3.0]),
    ("R0-p(R1,CPE1)-p(R2,CPE2)-Wo1", [2, 3, 1e-5, 0.9, 8, 1e-3, 0.7, 10, 5]),
    ("L0-R0-p(R1,CPE1)-Ws1", [1e-7, 2, 3, 1e-5, 0.9, 10, 5]),
    ("R0-p(CPE1,R1-W1)", [1, 1e-4, 0.85, 12, 2]),
    ("R0-G1", [1, 10, 1e-3]),
]


@pytest.mark.parametrize("text,p", CASES)
def test_against_impedance_py(text, p):
    """Element definitions must agree with impedance.py (independent code)."""
    cc = pytest.importorskip("impedance.models.circuits")
    ref = cc.CustomCircuit(text, initial_guess=p).predict(F, use_initial=True)
    mine = Circuit(text).impedance(p, F)
    np.testing.assert_allclose(mine, ref, rtol=1e-10)


def test_limits():
    w = 2 * np.pi * F
    # CPE with a=1 is a capacitor
    np.testing.assert_allclose(Circuit("CPE1").impedance([1e-5, 1.0], F), 1 / (1j * w * 1e-5))
    # finite-length Warburg -> R at low frequency; finite-space -> capacitive (1/(j w C), C = tau/R)
    zs = Circuit("Ws1").impedance([10, 1.0], [1e-6])
    assert abs(zs[0] - 10) < 1e-4
    zo = Circuit("Wo1").impedance([10, 1.0], [1e-6])
    np.testing.assert_allclose(zo[0].imag, (1 / (1j * 2 * np.pi * 1e-6 * 0.1)).imag, rtol=1e-6)
    # both approach semi-infinite Warburg at high frequency: Z ~ R/sqrt(j w tau)
    zh = Circuit("Wo1").impedance([10, 1.0], [1e4])
    np.testing.assert_allclose(zh, 10 / np.sqrt(1j * 2 * np.pi * 1e4), rtol=1e-8)


def test_param_names_and_presets():
    c = Circuit("R0-p(R1,CPE1)-Wo1")
    assert c.param_names == ["R0", "R1", "CPE1_Q", "CPE1_a", "Wo1_R", "Wo1_tau"]
    assert Circuit("R0-p(Rct,Qdl)").param_names == ["R0", "Rct", "Qdl_Q", "Qdl_a"]
    for t in PRESETS.values():
        Circuit(t)


@pytest.mark.parametrize("bad", ["", "R0-", "p(R1)", "R0-p(R1,C1", "X1", "R1-R1", "R0-p(R1,C1))"])
def test_syntax_errors(bad):
    with pytest.raises(CircuitSyntaxError):
        Circuit(bad)


def test_area_normalised_parameters_scale_correctly():
    """Fitting Z*A must give R*A, C/A, Q/A, L*A, sigma*A and unchanged tau, a."""
    from eisanalyzer.circuits import area_unit
    from eisanalyzer.fitting import fit_circuit
    c = Circuit("L0-R0-p(R1,CPE1)-p(R2,C2)-W1-Wo1")
    p = np.array([1e-7, 2, 5, 1e-5, 0.85, 10, 1e-3, 3, 8, 20])
    A = 1.54
    Z = c.impedance(p, F) * A
    expect = p * np.array([A, A, A, 1 / A, 1, A, 1 / A, A, A, 1])
    _, lo, hi = c.default_guess(F, Z)
    r = fit_circuit(c, F, Z, expect * 1.2, lo, hi)
    np.testing.assert_allclose(r.values, expect, rtol=1e-4)
    assert [area_unit(q.unit) for q in c.params] == ["H cm2", "Ohm cm2", "Ohm cm2", "F s^(a-1) cm-2", "-",
                                                     "Ohm cm2", "F cm-2", "Ohm cm2 s^-1/2", "Ohm cm2", "s"]
