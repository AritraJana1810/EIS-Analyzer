import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from eisanalyzer import library  # noqa: E402


def test_round_trip_and_merge():
    a = {"name": "SEI+CT", "circuit": "R0-p(R1,CPE1)-p(R2,CPE2)", "p0": [1, 2, 1e-5, 0.9, 5, 1e-3, 0.8],
         "lower": [1e-6] * 7, "upper": [1e6] * 7, "fixed": [False] * 7, "note": "graphite"}
    b = {"name": "Randles", "circuit": "R0-p(R1,CPE1)-W1"}
    lib = library.loads(library.dumps([a, b]))
    assert [e["name"] for e in lib] == ["SEI+CT", "Randles"] and lib[0]["p0"][2] == 1e-5
    lib2 = library.merge(lib, [{"name": "Randles", "circuit": "R0-p(R1,C1)-W1"}])
    assert len(lib2) == 2 and lib2[-1]["circuit"] == "R0-p(R1,C1)-W1"


def test_rejects_bad_entries():
    with pytest.raises(ValueError, match="needs 4"):
        library.loads(library.dumps([{"name": "x", "circuit": "R0-p(R1,CPE1)", "p0": [1, 2]}]))
    with pytest.raises(Exception):
        library.dumps([{"name": "x", "circuit": "R0-p(R1"}])
    with pytest.raises(ValueError, match="Not an EIS"):
        library.loads('{"something": 1}')
