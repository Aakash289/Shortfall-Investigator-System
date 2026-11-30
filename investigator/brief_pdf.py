"""The brief as a PDF, so an engineer can download, print or email it.

Plain words: the brief is written in Markdown (headings, short paragraphs, bullet and
numbered lists, one or two tables, a warning line when a brief is rejected). This file
lays that same text out on A4 pages with fpdf2, a small pure-Python PDF library, so no
browser or system program is needed.

  # Heading          the headline, large and dark blue
  ## Heading         a section title with a thin rule under it
  **bold**           bold text inside a line
  _a whole line_     an italic note (the "written by" line at the end)
  - item, 1. item    bullet and numbered lists, indented
  > warning          a red box (used when the engineer rejected the brief)
  | a | b |          a table with a dark header row

The PDF uses the built-in Helvetica font, which only holds Western European letters, so
a few symbols (curly quotes, arrows, the >= sign) are swapped for plain ones first.
"""

from __future__ import annotations

import re
from pathlib import Path

from fpdf import FPDF
from fpdf.fonts import FontFace

NAVY = (20, 33, 61)
BODY = (55, 65, 81)
MUTED = (100, 110, 125)
RULE = (226, 222, 211)
RED = (155, 28, 28)
RED_BG = (251, 235, 235)
HEAD_BG = (20, 33, 61)
ROW_BG = (247, 246, 242)

SWAP = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
        "…": "...", "→": "->", "←": "<-", "≥": ">=", "≤": "<=", "≈": "~",
        "−": "-", "•": "-", "✓": "yes", "✗": "no", " ": " "}


def plain(text: str) -> str:
    """Text the built-in font can draw: known symbols swapped, anything else as '?'."""
    for a, b in SWAP.items():
        text = text.replace(a, b)
    return text.encode("latin-1", errors="replace").decode("latin-1")


def inline(text: str) -> str:
    """Markdown inline marks to fpdf2's own: **bold** stays, `code` and links become plain text."""
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return plain(text)


def strip_marks(text: str) -> str:
    return plain(re.sub(r"\*\*|__|`", "", text))


class BriefPDF(FPDF):
    def __init__(self, title: str):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.brief_title = title
        self.set_margins(18, 18, 18)
        self.set_auto_page_break(auto=True, margin=18)
        self.set_title(title)
        self.set_author("Shortfall Investigator System")
        self.set_creator("Shortfall Investigator System")

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", size=8)
        self.set_text_color(*MUTED)
        self.cell(0, 5, "Shortfall Investigator System", align="L")
        self.set_x(self.l_margin)
        self.cell(0, 5, f"Page {self.page_no()} of {{nb}}", align="R")


def _widths(pdf: BriefPDF, head: list[str], body: list[list[str]], pad: float) -> list[float]:
    """Column widths: a short column (share, boe) gets exactly what its widest value needs,
    so numbers never break mid-way; the long columns share the rest by how much they hold."""
    n = len(head)
    cols = [[strip_marks(head[i])] + [strip_marks(r[i]) for r in body] for i in range(n)]
    pdf.set_font("Helvetica", "B", 8.5)
    head_w = [pdf.get_string_width(c[0]) for c in cols]
    pdf.set_font("Helvetica", size=8.5)
    need, short = [], []
    for i, c in enumerate(cols):
        is_short = max(len(x) for x in c) <= 14
        if is_short:                                   # whole values on one line
            w = max([head_w[i]] + [pdf.get_string_width(x) for x in c[1:]])
        else:                                          # at least the longest word
            w = max([head_w[i]] + [pdf.get_string_width(word) for x in c[1:] for word in x.split()])
        need.append(w + 2 * pad + 1.5)
        short.append(is_short)
    spare = pdf.epw - sum(need)
    if spare <= 0:
        return [pdf.epw * w / sum(need) for w in need]
    longs = [i for i in range(n) if not short[i]] or list(range(n))
    weight = {i: max(len(x) for x in cols[i]) for i in longs}
    return [need[i] + (spare * weight[i] / sum(weight.values()) if i in weight else 0) for i in range(n)]


def _table(pdf: BriefPDF, rows: list[list[str]], shares: list[float] | None = None) -> None:
    """A table with a dark header row and shaded body rows. `shares` fixes each column's
    share of the page width; without it the widths follow the content."""
    head, body = rows[0], rows[1:]
    n = len(head)
    body = [r + [""] * (n - len(r)) if len(r) < n else r[:n] for r in body]
    pad = 1.6
    widths = [pdf.epw * x / sum(shares) for x in shares] if shares else _widths(pdf, head, body, pad)
    pdf.set_font("Helvetica", size=8.5)
    pdf.set_text_color(*BODY)
    pdf.set_draw_color(*RULE)
    with pdf.table(col_widths=widths, text_align="LEFT", line_height=4.4, padding=pad,
                   headings_style=FontFace(emphasis="BOLD", color=(247, 246, 242), fill_color=HEAD_BG),
                   cell_fill_color=ROW_BG, cell_fill_mode="ROWS", borders_layout="HORIZONTAL_LINES",
                   first_row_as_headings=True, v_align="TOP") as table:
        for r in [head] + body:
            row = table.row()
            for c in r:
                row.cell(strip_marks(c))
    pdf.ln(3)


def markdown_to_pdf(markdown: str, path: str | Path) -> Path:
    """Write the brief's Markdown to a PDF at `path` and return the path."""
    path = Path(path)
    lines = markdown.replace("\r\n", "\n").split("\n")
    title = next((ln[2:].strip() for ln in lines if ln.startswith("# ")), "Shortfall brief")
    pdf = BriefPDF(strip_marks(title))
    pdf.add_page()
    i = 0
    while i < len(lines):
        ln = lines[i].rstrip()
        s = ln.strip()

        if not s:
            pdf.ln(1.5)
        elif s.startswith("|"):                                   # a table: gather its rows
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            if rows:
                _table(pdf, rows)
            continue
        elif s.startswith("# "):
            pdf.set_font("Helvetica", "B", 15)
            pdf.set_text_color(*NAVY)
            pdf.multi_cell(0, 7, inline(s[2:]), markdown=True, align="L")
            pdf.ln(2)
        elif s.startswith("## ") or s.startswith("### "):
            pdf.ln(2.5)
            pdf.set_font("Helvetica", "B", 12 if s.startswith("## ") else 10.5)
            pdf.set_text_color(*NAVY)
            pdf.multi_cell(0, 6, inline(s.lstrip("#").strip()), markdown=True, align="L")
            pdf.set_draw_color(*RULE)
            pdf.line(pdf.l_margin, pdf.get_y() + 0.5, pdf.l_margin + pdf.epw, pdf.get_y() + 0.5)
            pdf.ln(2)
        elif s.startswith(">"):                                   # a warning box
            pdf.set_font("Helvetica", size=10)
            pdf.set_text_color(*RED)
            pdf.set_fill_color(*RED_BG)
            pdf.multi_cell(0, 5.5, inline(s.lstrip("> ").strip()), markdown=True, fill=True, align="L",
                           padding=(2.5, 3, 2.5, 3))
            pdf.ln(2)
        elif re.match(r"^(-|\*|\d+\.)\s+", s):                    # a list item
            m = re.match(r"^(-|\*|\d+\.)\s+(.*)$", s)
            mark = "-" if m.group(1) in ("-", "*") else m.group(1)
            indent = 5 + 4 * (len(ln) - len(ln.lstrip())) // 2
            pdf.set_font("Helvetica", size=10)
            pdf.set_text_color(*BODY)
            pdf.set_x(pdf.l_margin + indent)
            pdf.cell(6, 5, mark)
            pdf.multi_cell(pdf.epw - indent - 6, 5, inline(m.group(2)), markdown=True, align="L")
            pdf.ln(0.8)
        elif re.fullmatch(r"_[^_].*[^_]_", s):                    # a whole line in italics
            pdf.set_font("Helvetica", "I", 9)
            pdf.set_text_color(*MUTED)
            pdf.multi_cell(0, 4.6, inline(s[1:-1]), markdown=True, align="L")
            pdf.ln(1)
        else:
            pdf.set_font("Helvetica", size=10)
            pdf.set_text_color(*BODY)
            pdf.multi_cell(0, 5, inline(s), markdown=True, align="L")
            pdf.ln(1)
        i += 1

    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))
    return path
