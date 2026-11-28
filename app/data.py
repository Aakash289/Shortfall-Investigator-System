"""Data for the app screens: the morning list, the demo scenarios, one well's details,
and the saved evaluation reports. Plain functions with no Gradio in them, so they are
easy to test.

Dates: the morning list is for a production day (the day that just closed). The
investigation runs the next morning, so investigate() gets production day + 1.
"""

from __future__ import annotations

import csv
import json
from datetime import date, datetime, timedelta

import pandas as pd

from investigator.config import ROOT, load_config
from investigator.db import DataStore
from investigator.detector import label_wells, morning_list

SPLITS = {"Practice": "practice", "Held back": "heldout"}
EVAL_DIR = ROOT / "outputs" / "eval"


def parse_day(text: str) -> date:
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(text).strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(f"{text!r} is not a date like 03/14/2026")


def date_range(split: str, config: dict | None = None) -> tuple[date, date]:
    """The first and last production day in this database."""
    import duckdb
    cfg = config or load_config()
    con = duckdb.connect(str(ROOT / cfg["data"][f"{split}_db"]), read_only=True)
    try:
        first, last = con.execute("SELECT min(date), max(date) FROM daily_production").fetchone()
    finally:
        con.close()
    return first, last


WARMUP_DAYS = 14      # the wobble needs 10 days of history and Watch looks back 14


def scenarios(split: str) -> list[dict]:
    """The planted scenarios, for the demo picker. Only ID, well and day are shown, never
    the planted cause, so the picker gives nothing away."""
    path = ROOT / "ground_truth" / f"{split}.json"
    if not path.exists():
        return []
    out = []
    for s in json.loads(path.read_text()):
        morning = date.fromisoformat(s["investigation_date"])
        day = morning - timedelta(days=1)
        out.append({"id": s["scenario_id"], "well_id": s["target_well_id"], "production_day": day,
                    "label": f"{s['scenario_id']} · {s['target_well_id']} · {day:%m/%d/%Y}"})
    return out


def load_morning(split: str, day: date, config: dict | None = None) -> tuple[pd.DataFrame, dict, pd.DataFrame]:
    """Every well's label for one production day, the label counts, and the wells table."""
    cfg = config or load_config()
    st = DataStore(ROOT / cfg["data"][f"{split}_db"], as_of=day + timedelta(days=1))
    try:
        start = day - timedelta(days=45)
        labels = label_wells(st.production(start=start), st.forecasts(start=start), cfg)
        wells = st.wells()
        ml = morning_list(labels, day, wells)
        wob = labels[labels["date"] == day][["well_id", "wobble"]]
        ml = ml.merge(wob, on="well_id", how="left")
    finally:
        st.close()
    counts = {k: int(v) for k, v in ml["label"].value_counts().items()}
    return ml, counts, wells


def table_for(ml: pd.DataFrame, show: str) -> pd.DataFrame:
    """The table the engineer sees. Numbers stay numbers, so clicking a header sorts them
    as numbers, not as text."""
    rows = ml if show == "All" else ml[ml["label"] == show]
    t = pd.DataFrame({
        "Label": rows["label"],
        "Well": rows["well_id"],
        "Name": rows["well_name"],
        "Battery": rows["facility_id"],
        "Forecast boe/d": rows["forecast_boe"].round(1),
        "Actual boe/d": rows["actual_boe"].round(1),
        "Lost boe/d": rows["lost_boe"].round(1),
        "Gap %": (rows["gap"] * 100).round(1),
    }).reset_index(drop=True)
    return t if show == "All" else t.drop(columns="Label")


LIFT = {"esp": "ESP", "rod_pump": "Rod pump", "gas_lift": "Gas lift", "natural_flow": "Natural flow"}


def well_details(ml: pd.DataFrame, wells: pd.DataFrame, well_id: str) -> dict | None:
    w = wells[wells["well_id"] == well_id]
    if w.empty:
        return None
    w = w.iloc[0]
    row = ml[ml["well_id"] == well_id]
    r = row.iloc[0] if not row.empty else None
    return {
        "well_id": well_id, "name": w.get("well_name", ""),
        "lift": f"{LIFT.get(str(w.get('lift_type')), str(w.get('lift_type')))}, {w.get('well_type', '')} well",
        "field": w.get("field_id", ""), "metered": bool(w.get("is_metered")),
        "battery": w.get("facility_id", ""), "feeder": w.get("power_feeder_id") or "none",
        "line": w.get("gathering_line_id", ""),
        "label": None if r is None else r["label"],
        "forecast": None if r is None else float(r["forecast_boe"]),
        "actual": None if r is None else float(r["actual_boe"]),
        "wobble": None if r is None or pd.isna(r.get("wobble")) else float(r["wobble"]),
    }


# ---- evaluation reports -------------------------------------------------------------

def load_eval(split: str) -> dict | None:
    """The saved evaluation for a split: the live run if there is one, else the offline run."""
    for stem, mode in ((split, "live"), (f"{split}_offline", "offline")):
        sp, rp = EVAL_DIR / f"{stem}_summary.json", EVAL_DIR / f"{stem}_results.csv"
        if sp.exists():
            summary = json.loads(sp.read_text(encoding="utf-8"))
            rows = []
            if rp.exists():
                with open(rp, encoding="utf-8") as fh:
                    rows = list(csv.DictReader(fh))
            saved = datetime.fromtimestamp(sp.stat().st_mtime)
            return {"summary": summary, "rows": rows, "mode": mode, "saved": saved, "split": split}
    return None


def rate(pair) -> tuple[int, int, float]:
    k, n = pair
    return int(k), int(n), (k / n if n else 0.0)
