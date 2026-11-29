"""The brief as a PDF: every Markdown shape the brief uses comes out as a readable PDF."""

from investigator.brief_pdf import markdown_to_pdf, plain
from investigator.validate import save_trace

BRIEF = """> **REJECTED by the engineer: do not use this brief.** Wrong well.

# W-112 lost 306.4 boe from 03/14/2026: ESP failure (High confidence).

**W-112** Cedar Creek 12-1H · CTB-04 · investigated 03/15/2026

## Causes

| Cause | Share | boe | Why |
|---|---|---|---|
| ESP failure | 69% | 210.6 | Crew could not restart it: “112 wont restart” (N-2231) |
| Power outage | 31% | 95.7 | EV-031: utility outage on F-7 |

## Confidence: High
- Passed: Strong score. ESP failure scores 9 points (≥ 8).
- Passed: Two kinds of source.

## Next steps
1. Confirm the leading cause in the field.

_Brief written by Claude; 4 record IDs checked by code._

## Engineer review
Approved.
"""


def test_pdf_is_written(tmp_path):
    path = markdown_to_pdf(BRIEF, tmp_path / "b.pdf")
    data = path.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 1500


def test_symbols_the_font_lacks_are_swapped():
    assert plain("“yes” ≥ 8 → ok") == '"yes" >= 8 -> ok'
    assert plain("café · 5%") == "café · 5%"           # Western European letters stay


def test_save_trace_writes_the_pdf_beside_the_brief(tmp_path):
    t, b = save_trace({}, {"well_id": "W-112", "as_of": "2026-03-15"}, BRIEF, tmp_path)
    assert b.with_suffix(".pdf").exists() and b.exists() and t.exists()


def test_short_columns_never_break_their_numbers():
    from investigator.brief_pdf import BriefPDF, _widths
    pdf = BriefPDF("t")
    head = ["Cause", "Share", "boe", "Why"]
    body = [["Battery or compressor trip", "100%", "294.1", "The compressor trip is logged " * 6]]
    w = _widths(pdf, head, body, 1.6)
    pdf.set_font("Helvetica", size=8.5)
    assert w[1] > pdf.get_string_width("100%") + 3.2 and w[2] > pdf.get_string_width("294.1") + 3.2
    assert abs(sum(w) - pdf.epw) < 0.01 and w[3] == max(w)
