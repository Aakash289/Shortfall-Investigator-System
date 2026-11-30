"""Sources traced: where every piece of one investigation came from.

Plain words: after an investigation, this gathers in one place

  1. the well        its row from the wells table
  2. the forecast    the forecast it was judged against, next to the actual for that day
  3. what was read   every table and settings file the investigation read, with row counts
  4. cited records   every record the brief, the evidence or the contradictions name,
                     fetched in full from its table, with how it was used and a query to see it

and writes it as a PDF and a CSV for download (the Sources traced tab).

Built to be repeatable: it uses only the investigation's stage results and the database,
never a model, and puts everything in a fixed order (table, then record ID). Times, token
counts and other run details are left out. So the same well and day give the same pack,
and the pack fingerprint (a hash of its content) shows it.

The ID tells the table:
  N-1044            shift_notes        note_id
  P-110-20260302    daily_production   record_id
  F-CTB08-20260302  facility_daily     record_id
  WT-0945           well_tests         test_id
  EV-033            events             event_id
  PC-010            past_cases         case_id
  4000131           work_orders        wo_id
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import yaml

from investigator.config import ROOT

# (prefix pattern, table, id column, kind of record in plain words)
ID_TABLES = [
    (re.compile(r"^N-\d+$"), "shift_notes", "note_id", "crew note"),
    (re.compile(r"^P-\d+-\d{8}$"), "daily_production", "record_id", "daily production"),
    (re.compile(r"^F-[A-Z0-9]+-\d{8}$"), "facility_daily", "record_id", "battery daily total"),
    (re.compile(r"^WT-\d+$"), "well_tests", "test_id", "well test"),
    (re.compile(r"^EV-\d+$"), "events", "event_id", "event"),
    (re.compile(r"^PC-\d+$"), "past_cases", "case_id", "past case"),
    (re.compile(r"^\d{6,8}$"), "work_orders", "wo_id", "work order"),
]
TABLE_ORDER = ["daily_production", "forecasts", "shift_notes", "facility_daily", "events", "work_orders",
               "well_tests", "wells", "past_cases"]
TABLE_NOTE = {"wells": "one row per well", "daily_production": "one row per well per day",
              "forecasts": "expected daily rates per well", "shift_notes": "free text written by field crews",
              "facility_daily": "one row per battery per day", "work_orders": "repair jobs",
              "events": "outages, weather, shutdowns and curtailments", "well_tests": "direct rate measurements",
              "past_cases": "solved cases from earlier years"}
ID_IN_TEXT = re.compile(r"(?<![\w-])(N-\d+|P-\d+-\d{8}|F-[A-Z0-9]+-\d{8}|WT-\d+|EV-\d+|PC-\d+|\d{7})(?![\w-])")
POINTS = {"strong": 3, "moderate": 2, "weak": 1}
OUT_DIR = ROOT / "outputs" / "sources"


def table_for(record_id: str) -> tuple[str, str, str] | None:
    """(table, id column, kind) for a record ID, or None if the ID has no known shape."""
    for pattern, table, column, kind in ID_TABLES:
        if pattern.match(record_id):
            return table, column, kind
    return None


def _sort_key(record_id: str):
    t = table_for(record_id)
    return (TABLE_ORDER.index(t[0]) if t else 99, record_id)


def fmt(v) -> str:
    """One stored value as text: dates as MM/DD/YYYY, empty as blank, the rest as stored."""
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%m/%d/%Y %H:%M")
    if isinstance(v, date):
        return v.strftime("%m/%d/%Y")
    if isinstance(v, float):
        return f"{v:g}" if abs(v) < 1e15 else str(v)
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _d(x) -> date:
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def _row(con, table: str, column: str, value) -> dict | None:
    cur = con.execute(f"SELECT * FROM {table} WHERE {column} = ?", [value])
    names = [c[0] for c in cur.description]
    r = cur.fetchone()
    return {n: fmt(v) for n, v in zip(names, r)} if r else None


def _when(table: str, row: dict) -> str:
    for key in ("timestamp", "date", "test_date", "start_time", "opened_date"):
        if row.get(key):
            if table == "work_orders" and row.get("closed_date"):
                return f"{row['opened_date']} to {row['closed_date']}"
            if table == "events" and row.get("end_time"):
                return f"{row['start_time']} to {row['end_time']}"
            return row[key]
    return ""


def _says(table: str, row: dict) -> str:
    """A one-line summary of a stored row, in the row's own values."""
    r = row
    if table == "shift_notes":
        return f"{r['facility_id']}, {r['crew']} crew: “{r['text']}”"
    if table == "daily_production":
        return (f"{r['well_id']} · oil {r['oil_bbl']} bbl · gas {r['gas_mcf']} Mcf · water {r['water_bbl']} bbl"
                f" · tubing {r['tubing_psig']} · casing {r['casing_psig']} · line {r['line_psig']} psi"
                f" · {r['uptime_hours']} h on" + (" · allocated" if r.get("is_allocated") == "true" else ""))
    if table == "facility_daily":
        return (f"{r['facility_id']} · compressor {r['compressor_status']} · oil {r['oil_bbl']} bbl"
                f" · gas {r['gas_mcf']} Mcf · water {r['water_bbl']} bbl · inlet {r['inlet_psig']} psi")
    if table == "work_orders":
        where = r["well_id"] or r["facility_id"]
        return (f"{where} · {r['equipment']} · {r['wo_type']} · priority {r['priority']}"
                f" · “{r['description']}” · {r['status']}")
    if table == "well_tests":
        return (f"{r['well_id']} · {r['duration_hours']} h test · oil {r['oil_bbl_d']} bbl/d"
                f" · gas {r['gas_mcf_d']} Mcf/d · water {r['water_bbl_d']} bbl/d · tubing {r['tubing_psig']} psi"
                f" · valid {r['is_valid']}")
    if table == "events":
        return f"{r['event_type']} on {r['scope_type']} {r['scope_id']} · planned {r['is_planned']} · “{r['description']}”"
    if table == "past_cases":
        return f"{r['well_id']} · {r['confirmed_cause_id']} · fixed by “{r['fix']}” in {r['days_to_resolve']} days"
    return ", ".join(f"{k} {v}" for k, v in r.items())


def _sections(markdown: str) -> dict[str, list[str]]:
    """Record ID -> the brief sections that name it."""
    out: dict[str, list[str]] = {}
    section = "Headline"
    for line in markdown.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        for rid in ID_IN_TEXT.findall(line):
            if section not in out.setdefault(rid, []):
                out[rid].append(section)
    return out


def _flatten(d: dict, prefix: str = "") -> dict[str, str]:
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, key + "."))
        else:
            out[key] = json.dumps(v) if isinstance(v, (list, dict)) else fmt(v)
    return out


def build_pack(stages: dict, run: dict, root: Path = ROOT) -> dict:
    """The sources pack for one investigation.

    `stages` are the stage results as plain JSON-ready dicts (as saved in the trace),
    `run` the run details (well_id, as_of, split, database)."""
    intake, context = stages["intake"], stages["context"]
    well_id = intake["well_id"]
    day = _d(intake["last_day"])
    db_rel = run["database"]
    con = duckdb.connect(str(Path(root) / db_rel), read_only=True)
    try:
        # 1. the well
        well = {"table": "wells", "query": f"SELECT * FROM wells WHERE well_id = '{well_id}';",
                "row": _row(con, "wells", "well_id", well_id)}

        # 2. the forecast it was judged against, and the actual that day
        cur = con.execute("SELECT * FROM forecasts WHERE well_id = ? AND date = ? AND created_date <= date "
                          "ORDER BY created_date DESC, forecast_version DESC LIMIT 1", [well_id, day])
        names = [c[0] for c in cur.description]
        r = cur.fetchone()
        actual_id = f"P-{well_id.split('-')[1]}-{day:%Y%m%d}"
        forecast = {"table": "forecasts", "day": fmt(day),
                    "query": (f"SELECT * FROM forecasts WHERE well_id = '{well_id}' AND date = '{day}' "
                              "AND created_date <= date ORDER BY created_date DESC LIMIT 1;"),
                    "row": {n: fmt(v) for n, v in zip(names, r)} if r else None,
                    "actual_id": actual_id, "actual": _row(con, "daily_production", "record_id", actual_id)}

        # 4. cited records: the brief, the evidence, the contradictions and the similar cases
        cause_name = {c["cause_id"]: c["name"] for c in (stages.get("scores") or {}).get("causes", [])}
        used: dict[str, list[str]] = {}

        def note(rid, text):
            if text not in used.setdefault(rid, []):
                used[rid].append(text)

        ev_items = list((stages.get("evidence") or {}).get("items", []))
        ev_items += list((stages.get("contradictions") or {}).get("added_evidence", []))
        for e in ev_items:
            pts = POINTS.get(e["strength"], 0)
            text = (f"{'For' if e['supports'] else 'Against'} {cause_name.get(e['cause_id'], e['cause_id'])}, "
                    f"{'+' if e['supports'] else '-'}{pts} {e['strength']}" + (" (set aside)" if e.get("set_aside") else ""))
            for rid in e.get("record_ids", []):
                note(rid, text)
        for c in (stages.get("contradictions") or {}).get("contradictions", []):
            for me, other in ((c["record_a"], c["record_b"]), (c["record_b"], c["record_a"])):
                verdict = "trusted" if c["trust"] == me else "not trusted"
                note(me, f"Disagrees with {other}: {verdict} (trust rule {c['rule']})")
        brief = stages.get("brief") or {}
        for s in brief.get("similar_cases", []):
            note(s["case_id"], f"Similar past case, {s['similarity']:.0%} alike (never adds points)")
        sections = _sections(brief.get("markdown", ""))
        for rid in sections:
            used.setdefault(rid, [])

        cited = []
        for rid in sorted(used, key=_sort_key):
            t = table_for(rid)
            row = _row(con, t[0], t[1], rid) if t else None
            cited.append({
                "record_id": rid, "table": t[0] if t else "unknown", "id_column": t[1] if t else "",
                "kind": t[2] if t else "", "found": row is not None,
                "when": _when(t[0], row) if row else "", "says": _says(t[0], row) if row else "Not found in the database",
                "used_as": used[rid] or ["Named in the brief"], "cited_in": sections.get(rid, []),
                "query": f"SELECT * FROM {t[0]} WHERE {t[1]} = '{rid}';" if t else "", "row": row or {}})

        # 3. everything the investigation read
        read_ids = context.get("record_ids", [])
        by_table: dict[str, list[str]] = {}
        for rid in read_ids:
            t = table_for(rid)
            if t:
                by_table.setdefault(t[0], []).append(rid)
        cited_count = {}
        for c in cited:
            cited_count[c["table"]] = cited_count.get(c["table"], 0) + 1
        facilities = ", ".join(context.get("facility_ids", [])) or intake["facility_id"]
        span = f"{fmt(_d(context['window_start']))} to {fmt(_d(context['window_end']))}"
        prod_wells = sorted({rid.split("-")[1] for rid in by_table.get("daily_production", [])})
        tests = sorted(by_table.get("well_tests", []))
        n_wells = con.execute("SELECT COUNT(*) FROM wells").fetchone()[0]
        n_cases = con.execute("SELECT COUNT(*) FROM past_cases").fetchone()[0]
        what = {
            "daily_production": f"{len(prod_wells)} well(s) at {facilities}, {span}",
            "forecasts": "The same wells and days, latest version of each",
            "shift_notes": f"Crew notes for {facilities}, {span}",
            "facility_daily": f"Daily totals for {facilities}, {span}",
            "events": f"Outages, weather and shutdowns, {span}",
            "work_orders": f"Jobs on {well_id} and {facilities}, {span}",
            "well_tests": f"{well_id}'s tests ({', '.join(tests)})" if tests else f"{well_id}'s tests",
            "wells": f"All wells, to find {well_id}'s battery, feeder and gathering line groups",
            "past_cases": "All solved cases compared; the most alike shown in the brief",
        }
        rows = {t: len(v) for t, v in by_table.items()}
        rows["forecasts"] = len(by_table.get("daily_production", []))
        rows["wells"], rows["past_cases"] = n_wells, n_cases
        read = [{"table": t, "what": what[t], "rows": rows.get(t, 0), "cited": cited_count.get(t, 0)}
                for t in TABLE_ORDER]
        read.append({"table": "config.yaml · catalog/causes.yaml", "what": "Every threshold used, and the 21 causes",
                     "rows": "settings", "cited": "n/a"})
    finally:
        con.close()

    cfg = yaml.safe_load((Path(root) / "config.yaml").read_text(encoding="utf-8"))
    causes_text = (Path(root) / "catalog" / "causes.yaml").read_bytes()
    settings = {"config": _flatten(cfg),
                "causes_file_hash": hashlib.sha256(causes_text).hexdigest()[:16]}

    pack = {"well_id": well_id, "well_name": intake.get("well_name", ""), "as_of": fmt(_d(run["as_of"])),
            "production_day": fmt(day), "split": run.get("split", ""), "database": db_rel,
            "well": well, "forecast": forecast, "read": read, "cited": cited, "settings": settings}
    pack["pack_hash"] = pack_hash(pack)
    return pack


def pack_hash(pack: dict) -> str:
    """A fingerprint of the pack's content: the same content always gives the same 16 characters."""
    body = {k: v for k, v in pack.items() if k != "pack_hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]


def stages_from(out: dict) -> tuple[dict, dict]:
    """Plain stage dicts and run details from an investigation result (objects or saved JSON)."""
    def dump(v):
        if hasattr(v, "model_dump"):
            return v.model_dump(mode="json")
        if isinstance(v, list):
            return [dump(x) for x in v]
        return v
    skip = {"run", "trace_path", "brief_path", "llm_calls", "speed_and_cost"}
    stages = json.loads(json.dumps({k: dump(v) for k, v in out.items() if k not in skip}, default=str))
    return stages, dict(out["run"])


# ---- files ---------------------------------------------------------------------------------

def to_csv(pack: dict) -> str:
    """One row per item: the well, the forecast, what was read, and each cited record with its full row."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["section", "record_id", "table", "when", "what_it_says", "used_as", "cited_in", "query", "row_json"])
    wr = pack["well"]
    w.writerow(["well", pack["well_id"], "wells", "", "", "the investigated well", "", wr["query"],
                json.dumps(wr["row"], sort_keys=True)])
    f = pack["forecast"]
    w.writerow(["forecast", "", "forecasts", f["day"], "", "the forecast it was judged against", "", f["query"],
                json.dumps(f["row"], sort_keys=True)])
    for r in pack["read"]:
        w.writerow(["read", "", r["table"], "", r["what"], f"{r['rows']} rows read, {r['cited']} cited", "", "", ""])
    for c in pack["cited"]:
        w.writerow(["cited", c["record_id"], c["table"], c["when"], c["says"], " | ".join(c["used_as"]),
                    " | ".join(c["cited_in"]), c["query"], json.dumps(c["row"], sort_keys=True)])
    w.writerow(["fingerprint", pack["pack_hash"], "", "", "", "", "", "", ""])
    return buf.getvalue()


def to_pdf(pack: dict, path: Path) -> Path:
    """The pack as an A4 PDF, laid out like the brief PDF. The file date is the investigation
    morning, so the same pack gives the same file."""
    from investigator.brief_pdf import BODY, MUTED, NAVY, RED, RULE, BriefPDF, _table, plain

    pdf = BriefPDF(f"Sources traced: {pack['well_id']} {pack['as_of']}")
    mm, dd, yy = pack["as_of"].split("/")
    pdf.set_creation_date(datetime(int(yy), int(mm), int(dd)))
    pdf.add_page()

    def h1(text):
        pdf.set_font("Helvetica", "B", 15)
        pdf.set_text_color(*NAVY)
        pdf.multi_cell(0, 7, plain(text), align="L")
        pdf.ln(1)

    def h2(text):
        pdf.ln(2.5)
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(*NAVY)
        pdf.multi_cell(0, 6, plain(text), align="L")
        pdf.set_draw_color(*RULE)
        pdf.line(pdf.l_margin, pdf.get_y() + 0.5, pdf.l_margin + pdf.epw, pdf.get_y() + 0.5)
        pdf.ln(2)

    def para(text, size=9.5, color=BODY, style=""):
        pdf.set_font("Helvetica", style, size)
        pdf.set_text_color(*color)
        pdf.multi_cell(0, 4.6, plain(text), align="L")
        pdf.ln(0.8)

    def code(text):
        pdf.set_font("Courier", size=8)
        pdf.set_text_color(*MUTED)
        pdf.multi_cell(0, 4, plain(text), align="L")
        pdf.ln(1)

    def fields(row: dict):
        if not row:
            para("Not found in the database.", color=RED)
            return
        _table(pdf, [["Column", "Value"]] + [[k, v] for k, v in row.items()], shares=[0.3, 0.7])

    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_text_color(154, 88, 0)
    pdf.cell(0, 5, "SOURCES TRACED")
    pdf.ln(6)
    h1(f"{pack['well_id']} · {pack['well_name']} · investigated {pack['as_of']}")
    para(f"Production day {pack['production_day']} · {pack['split']} data in {pack['database']}", color=MUTED)
    para("Where every piece of this investigation came from, exactly as stored in the database. Built from the "
         "investigation's results with no AI step, in a fixed order (table, then record ID), so the same well and day "
         f"give the same pack. Pack fingerprint: {pack['pack_hash']}.")

    h2("1 · The well")
    code(pack["well"]["query"])
    fields(pack["well"]["row"])

    f = pack["forecast"]
    h2("2 · The forecast it was judged against")
    code(f["query"])
    fields(f["row"])
    if f["actual"]:
        a = f["actual"]
        para(f"Actual that day ({f['actual_id']}): {a['oil_bbl']} bbl oil, {a['gas_mcf']} Mcf gas, "
             f"{a['water_bbl']} bbl water, {a['uptime_hours']} h on.")

    h2("3 · Everything the investigation read")
    _table(pdf, [["Table or file", "What was read", "Rows read", "Cited"]] +
           [[r["table"], r["what"], str(r["rows"]), str(r["cited"])] for r in pack["read"]])

    h2(f"4 · Records the brief and evidence cite ({len(pack['cited'])})")
    table_now = None
    for c in pack["cited"]:
        if c["table"] != table_now:
            table_now = c["table"]
            para(f"{table_now}: {TABLE_NOTE.get(table_now, '')}", size=10.5, color=NAVY, style="B")
        if pdf.get_y() > pdf.h - 60:
            pdf.add_page()
        para(f"{c['record_id']}" + (f" · {c['when']}" if c["when"] else ""), size=10, color=NAVY, style="B")
        para("Used as: " + "; ".join(c["used_as"]), size=9)
        if c["cited_in"]:
            para("Cited in the brief: " + ", ".join(c["cited_in"]), size=9, color=MUTED)
        fields(c["row"])
        if c["query"]:
            code(c["query"])

    h2("5 · Settings used")
    para(f"From config.yaml; the 21 causes come from catalog/causes.yaml (file fingerprint "
         f"{pack['settings']['causes_file_hash']}).", color=MUTED)
    _table(pdf, [["Setting", "Value"]] + [[k, v] for k, v in pack["settings"]["config"].items()], shares=[0.45, 0.55])

    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))
    return path


def write_pack(pack: dict, out_dir: Path | None = None) -> tuple[Path, Path]:
    """Save the pack as <well>_<date>_sources.pdf and .csv. Returns both paths."""
    out_dir = Path(out_dir or OUT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    mm, dd, yy = pack["as_of"].split("/")
    stem = f"{pack['well_id']}_{yy}{mm}{dd}_sources"
    csv_path = out_dir / f"{stem}.csv"
    csv_path.write_text(to_csv(pack), encoding="utf-8")
    pdf_path = to_pdf(pack, out_dir / f"{stem}.pdf")
    return pdf_path, csv_path
