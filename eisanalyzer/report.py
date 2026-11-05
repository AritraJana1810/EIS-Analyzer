"""
Analysis reports as PDF (matplotlib) or Word (.docx, python-docx).

A report is a list of blocks:
    ("title", text) · ("heading", text) · ("text", paragraph) ·
    ("kv", {key: value}) · ("figure", matplotlib Figure, caption) ·
    ("table", DataFrame, caption) · ("refs", [reference, ...])
"""
from __future__ import annotations

import io as _io
import textwrap

import numpy as np
import pandas as pd

A4 = (8.27, 11.69)


def _fmt(v):
    if isinstance(v, (float, np.floating)):
        return "—" if not np.isfinite(v) else f"{v:.4g}"
    if isinstance(v, (bool, np.bool_)):
        return "yes" if v else "no"
    return str(v)


def _table_chunks(df: pd.DataFrame, max_cols=7, max_rows=32):
    cols = list(df.columns)
    first = cols[:1]
    rest = cols[1:]
    groups = [first + rest[i:i + max_cols - 1] for i in range(0, max(len(rest), 1), max_cols - 1)] if rest else [first]
    for g in groups:
        for r0 in range(0, max(len(df), 1), max_rows):
            yield df[g].iloc[r0:r0 + max_rows]


# ---------------------------------------------------------------------------- PDF
def write_pdf(path: str, blocks: list) -> str:
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure

    style = {"font.family": "sans-serif", "font.size": 9, "text.color": "#1D1D1F"}
    with matplotlib.rc_context(style), PdfPages(path) as pdf:
        page = {"fig": None, "y": 0.0}

        def new_page():
            if page["fig"] is not None:
                pdf.savefig(page["fig"])
            fig = Figure(figsize=A4)
            fig.patch.set_facecolor("white")
            page["fig"], page["y"] = fig, 0.94
            return fig

        def need(h):
            if page["fig"] is None or page["y"] - h < 0.05:
                new_page()

        def line(text, size=9, weight="normal", gap=0.004, wrap=105, color="#1D1D1F"):
            for chunk in (textwrap.wrap(str(text), wrap) or [""]):
                h = size / 72 / A4[1] * 1.45
                need(h)
                page["fig"].text(0.08, page["y"], chunk, fontsize=size, weight=weight, va="top", color=color)
                page["y"] -= h
            page["y"] -= gap

        for b in blocks:
            kind = b[0]
            if kind == "title":
                need(0.08)
                line(b[1], 18, "bold", 0.01, wrap=60)
            elif kind == "heading":
                need(0.06)
                page["y"] -= 0.01
                line(b[1], 12.5, "bold", 0.006, wrap=80)
            elif kind == "text":
                line(b[1])
            elif kind == "kv":
                for k, v in b[1].items():
                    line(f"{k}: {_fmt(v)}", 8.5, gap=0.0, wrap=115)
                page["y"] -= 0.006
            elif kind == "refs":
                for i, r in enumerate(b[1], 1):
                    line(f"[{i}] {r}", 8, gap=0.002, wrap=120)
            elif kind == "figure":
                src = b[1]
                buf = _io.BytesIO()
                src.savefig(buf, format="png", dpi=200, facecolor="white", bbox_inches="tight")
                buf.seek(0)
                import matplotlib.image as mimg
                img = mimg.imread(buf)
                h_in = min(6.2, 6.7 * img.shape[0] / img.shape[1])
                hf = h_in / A4[1]
                need(hf + 0.04)
                ax = page["fig"].add_axes([0.08, page["y"] - hf, 0.84, hf])
                ax.imshow(img)
                ax.axis("off")
                page["y"] -= hf + 0.008
                if len(b) > 2 and b[2]:
                    line(b[2], 8, color="#6E6E73")
            elif kind == "table":
                df = b[1]
                cap = b[2] if len(b) > 2 else ""
                for chunk in _table_chunks(df):
                    rows = len(chunk) + 1
                    hf = min(0.85, 0.018 * rows)
                    need(hf + 0.04)
                    if cap:
                        line(cap, 8.5, "bold")
                    ax = page["fig"].add_axes([0.08, page["y"] - hf, 0.84, hf])
                    ax.axis("off")
                    cells = [[_fmt(v) for v in r] for r in chunk.itertuples(index=False)]
                    t = ax.table(cellText=cells or [[""] * len(chunk.columns)], colLabels=[str(c) for c in chunk.columns],
                                 loc="upper center", cellLoc="right", colLoc="center", bbox=[0, 0, 1, 1])
                    t.auto_set_font_size(False)
                    t.set_fontsize(6.5)
                    for (r, c), cell in t.get_celld().items():
                        cell.set_edgecolor("#D1D1D6")
                        if r == 0:
                            cell.set_facecolor("#F2F2F7")
                            cell.set_text_props(weight="bold")
                    page["y"] -= hf + 0.012
        if page["fig"] is not None:
            pdf.savefig(page["fig"])
    return path


# ---------------------------------------------------------------------------- Word
def write_docx(path: str, blocks: list) -> str:
    from docx import Document
    from docx.shared import Cm, Pt

    doc = Document()
    for s in doc.sections:
        s.left_margin = s.right_margin = Cm(2)
    doc.styles["Normal"].font.size = Pt(10)
    for b in blocks:
        kind = b[0]
        if kind == "title":
            doc.add_heading(b[1], level=0)
        elif kind == "heading":
            doc.add_heading(b[1], level=1)
        elif kind == "text":
            doc.add_paragraph(str(b[1]))
        elif kind == "kv":
            t = doc.add_table(rows=0, cols=2)
            t.style = "Light List"
            for k, v in b[1].items():
                row = t.add_row().cells
                row[0].text, row[1].text = str(k), _fmt(v)
        elif kind == "refs":
            for r in b[1]:
                doc.add_paragraph(str(r), style="List Number")
        elif kind == "figure":
            buf = _io.BytesIO()
            b[1].savefig(buf, format="png", dpi=200, facecolor="white", bbox_inches="tight")
            buf.seek(0)
            doc.add_picture(buf, width=Cm(16.5))
            if len(b) > 2 and b[2]:
                p = doc.add_paragraph(b[2])
                p.runs[0].italic = True
        elif kind == "table":
            df = b[1]
            if len(b) > 2 and b[2]:
                doc.add_paragraph(b[2]).runs[0].bold = True
            t = doc.add_table(rows=1, cols=len(df.columns))
            t.style = "Light Grid Accent 1"
            for c, name in enumerate(df.columns):
                t.rows[0].cells[c].text = str(name)
            for r in df.itertuples(index=False):
                cells = t.add_row().cells
                for c, v in enumerate(r):
                    cells[c].text = _fmt(v)
            for row in t.rows:
                for cell in row.cells:
                    for p in cell.paragraphs:
                        for run in p.runs:
                            run.font.size = Pt(7.5)
    doc.save(path)
    return path


def write_report(path: str, blocks: list) -> str:
    return write_docx(path, blocks) if path.lower().endswith(".docx") else write_pdf(path, blocks)
