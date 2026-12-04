"""Builds a PDF version of a sample Markdown manual, so PDF ingestion and the page images shown
next to citations can be demoed. Dev-only (fpdf2 is in the dev dependency group).

    uv run python scripts/make_sample_pdf.py ../../samples/knowledge-base/northwind-nc-sp-split-ac-service-guide.md
"""

import re
import sys
from pathlib import Path

from fpdf import FPDF

SUBS = {
    "≥": ">=",
    "≤": "<=",
    "–": "-",
    "—": "-",
    "’": "'",
    "‘": "'",
    "“": '"',
    "”": '"',
    "→": "->",
    "±": "+/-",
}


def latin1(text: str) -> str:
    for a, b in SUBS.items():
        text = text.replace(a, b)
    return text.encode("latin-1", "replace").decode("latin-1")


def build(src: Path, out: Path) -> None:
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.set_margins(18, 18, 18)
    pdf.add_page()
    for raw in src.read_text(encoding="utf-8").splitlines():
        line = latin1(raw.rstrip())
        if line.startswith("## "):
            if pdf.get_y() > 200:
                pdf.add_page()  # start sections near the bottom on a fresh page
            pdf.ln(3)
            pdf.set_font("Helvetica", "B", 13)
            pdf.multi_cell(0, 7, line[3:], new_x="LMARGIN", new_y="NEXT")
        elif line.startswith("# "):
            pdf.set_font("Helvetica", "B", 16)
            pdf.multi_cell(0, 8, line[2:], new_x="LMARGIN", new_y="NEXT")
        elif line.startswith("|"):
            if re.fullmatch(r"\|[\s\-:|]+\|", line):
                continue
            pdf.set_font("Courier", "", 8.5)
            cells = [c.strip() for c in line.strip("|").split("|")]
            pdf.multi_cell(0, 4.5, " | ".join(cells), new_x="LMARGIN", new_y="NEXT")
        elif not line.strip():
            pdf.ln(2)
        else:
            pdf.set_font("Helvetica", "", 10)
            text = line.lstrip("> ").replace("**", "")
            pdf.multi_cell(0, 5, text, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(out))


if __name__ == "__main__":
    src = Path(sys.argv[1])
    out = src.with_suffix(".pdf")
    build(src, out)
    print(f"Wrote {out}")
