import os
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from eisanalyzer import report  # noqa: E402


def _blocks():
    from matplotlib.figure import Figure
    fig = Figure(figsize=(6, 3))
    ax = fig.subplots()
    ax.plot([1, 2, 3], [3, 1, 2])
    df = pd.DataFrame({"parameter": [f"R{i}" for i in range(40)], "value": np.linspace(1, 2, 40),
                       **{f"c{k}": np.arange(40.0) for k in range(9)}})
    return [("title", "EIS Analyzer report"), ("kv", {"file": "x.mpr", "channel": "WE"}),
            ("heading", "Fit"), ("text", "Lorem ipsum " * 60), ("figure", fig, "Figure 1. A plot"),
            ("table", df, "Table 1. Parameters"), ("refs", ["A. Author, J. Test 1 (2000) 1."])]


def test_pdf(tmp_path):
    p = report.write_report(str(tmp_path / "r.pdf"), _blocks())
    data = open(p, "rb").read()
    assert data.startswith(b"%PDF") and data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") >= 2


def test_docx(tmp_path):
    docx = pytest.importorskip("docx")
    p = report.write_report(str(tmp_path / "r.docx"), _blocks())
    d = docx.Document(p)
    texts = [x.text for x in d.paragraphs]
    assert "EIS Analyzer report" in texts and "Fit" in texts
    assert len(d.inline_shapes) == 1
    big = [t for t in d.tables if len(t.rows) == 41]
    assert big and big[0].rows[1].cells[0].text == "R0"
