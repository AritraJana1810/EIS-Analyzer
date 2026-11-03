import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from eisanalyzer.circuits import Circuit  # noqa: E402
from eisanalyzer.smart import suggest_circuits  # noqa: E402

F = np.logspace(6, -2, 81)


@pytest.mark.parametrize("truth,p", [
    ("R0-p(R1,CPE1)-W1", [2, 15, 2e-5, 0.85, 4]),
    ("R0-p(R1,CPE1)-p(R2,CPE2)-Wo1", [2, 4, 2e-6, 0.9, 10, 1e-3, 0.8, 8, 30]),
    ("R0-p(R1,CPE1)-p(R2,CPE2)", [1.5, 5, 1e-6, 0.9, 12, 5e-4, 0.8]),
])
def test_true_circuit_ranked_first(truth, p):
    """Synthetic data (0.5 % noise) from a known circuit: the smart mode must
    rank that circuit first and recover its parameters."""
    Z = Circuit(truth).impedance(p, F)
    rng = np.random.default_rng(0)
    Z = Z + 0.005 * np.abs(Z) * (rng.standard_normal(len(F)) + 1j * rng.standard_normal(len(F)))
    rep = suggest_circuits(F, Z)
    best = rep.suggestions[0]
    assert best.circuit == truth
    assert best.well_determined
    np.testing.assert_allclose(best.result.values, p, rtol=0.25)
    assert rep.table().iloc[0]["ΔBIC"] == 0
