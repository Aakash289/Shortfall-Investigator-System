"""Build the practice and held-back databases with one command.

    python -m datagen.generate              # both databases
    python -m datagen.generate --split practice

Plain words: this runs every generator step in order and writes two DuckDB files
plus two answer keys:

  1. world (wells, batteries, feeders)        same layout in both databases
  2. true daily production with natural decline and noise
  3. routine events that really happen (feeder blips, planned shutdowns)
  4. forecasts (good, stale, type curve, re-forecast)
  5. planted scenarios: change true production and write their records
  6. well tests, measured from the true production after scenarios
  7. battery totals, allocation at Red Mesa, meter faults, sensor problems
  8. background work orders and notes, then all IDs numbered in date order
  9. the detector finds the morning each scenario is first flagged
 10. loss split per cause, answer key, sanity checks, write DuckDB and JSON
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from datagen.forecasts import build_forecasts
from datagen.notes import background_notes
from datagen.past_cases import build_past_cases
from datagen.production import (
    allocate, apply_sensor_problems, battery_totals, draw_well_params,
    simulate_true_production, to_daily_production,
)
from datagen.records import (
    apply_background_events, background_events, background_work_orders,
    measure_well_tests, number_well_tests, schedule_well_tests,
)
from datagen.scenarios import Field, Planter, plant_split
from datagen.world import build_world
from investigator.config import ROOT, load_config
from investigator.detector import label_wells

COUNTS = {
    "practice": {"clean": 12, "multi_cause": 8, "red_herring": 8, "shared": 6, "no_real_loss": 6},
    "heldout": {"clean": 6, "multi_cause": 4, "red_herring": 4, "shared": 3, "no_real_loss": 3},
}
BOE = 1 / 6


# ---------------------------------------------------------------------------
# Numbering records, keeping the IDs the docs quote
# ---------------------------------------------------------------------------

def assign_ids(df: pd.DataFrame, sort_cols: list[str], make_id, pins_by_ref: dict) -> pd.DataFrame:
    """Number rows in time order, then swap in any pinned IDs (matched by the row's ref)."""
    out = df.sort_values(sort_cols, kind="stable").reset_index(drop=True)
    ids = [make_id(i) for i in range(1, len(out) + 1)]
    out["_id"] = ids
    for ref, wanted in pins_by_ref.items():
        mine = out.index[out["ref"] == ref]
        holder = out.index[out["_id"] == wanted]
        if len(mine) and len(holder):
            out.loc[[mine[0], holder[0]], "_id"] = out.loc[[holder[0], mine[0]], "_id"].to_numpy()
        elif len(mine):
            out.loc[mine[0], "_id"] = wanted
    return out


# ---------------------------------------------------------------------------
# The build
# ---------------------------------------------------------------------------

def build(split: str, cfg: dict) -> tuple[dict[str, pd.DataFrame], list[dict], dict]:
    data_cfg = cfg["data"]
    start = date.fromisoformat(data_cfg["start_date"])
    days = data_cfg["days"]
    seed = data_cfg[f"{split}_seed"]

    wells = build_world(data_cfg["world_seed"])
    params = draw_well_params(wells, seed)
    frame, choke_changes = simulate_true_production(wells, params, start, days, seed)

    # Healthy true volumes, before any event or scenario, kept to measure paper losses
    # (a stale forecast) without counting a background shutdown as part of them.
    healthy = frame.set_index(["well_id", "date"])[["oil_bbl", "gas_mcf"]].copy()

    bg_events = background_events(wells, start, days, seed)
    bg_events["ref"] = [f"bgev-{i:03d}" for i in range(len(bg_events))]
    frame = apply_background_events(frame, wells, bg_events)

    forecasts, kinds = build_forecasts(wells, params, start, days, seed)

    fld = Field(frame, wells)
    planter = Planter(fld, wells, kinds, split, seed)
    scenarios = plant_split(planter, COUNTS[split])
    frame = fld.table()

    # Well tests measure the truth after scenarios, so a test during a failure shows it.
    schedule = schedule_well_tests(wells, start, days, seed)
    # A crew cannot test a stopped well, so tests that fall on a down day are skipped.
    up = frame.set_index(["well_id", "date"])["uptime_hours"]
    keys = list(zip(schedule["well_id"], schedule["test_date"]))
    schedule = schedule[[up.get(k, 24.0) > 6 for k in keys]].reset_index(drop=True)
    tests = number_well_tests(measure_well_tests(schedule, frame, seed))

    # Measurement: battery totals, allocation at Red Mesa, meter faults, sensor problems.
    totals = battery_totals(frame, wells, seed)
    for (battery, d), status in fld.compressor.items():
        totals.loc[(totals["facility_id"] == battery) & (totals["date"] == d), "compressor_status"] = status
    allocated = allocate(frame, wells, tests, totals)
    factor = allocated["reported_factor"].fillna(1.0)
    for col in ("oil_bbl", "gas_mcf", "water_bbl"):
        allocated[col] = allocated[col] * factor
    allocated = apply_sensor_problems(allocated, seed)
    daily = to_daily_production(allocated)

    # Find each scenario's flag day, then place red herrings on it (they are records only).
    first_pass = answer_key(scenarios, fld, daily, forecasts, healthy, allocated, {}, cfg)
    flag_days = {e["scenario_id"]: date.fromisoformat(e["flagged_production_day"])
                 for e in first_pass if "error" not in e}
    for sc in scenarios:
        if sc.pending_decoys and sc.scenario_id in flag_days:
            planter.place_decoys(sc, flag_days[sc.scenario_id])

    # Records: background plus scenario, all numbered in date order.
    bg_jobs = background_work_orders(wells, start, days, seed)
    bg_jobs["ref"] = None
    jobs = pd.concat([bg_jobs, pd.DataFrame(planter.rec.work_orders)], ignore_index=True)

    sc_events = pd.DataFrame(planter.rec.events)
    events = pd.concat([bg_events, sc_events], ignore_index=True)

    bg_notes = background_notes(wells, frame, choke_changes, bg_events, schedule, bg_jobs, start, days, seed)
    bg_notes["ref"] = None
    notes = pd.concat([bg_notes.drop(columns=["about_wells"]), pd.DataFrame(planter.rec.notes)], ignore_index=True)

    pins = {}
    for sc in scenarios:
        pins.update(sc.pins)
    ev028 = bg_events.loc[(bg_events["scope_id"] == "CTB-09")
                          & (bg_events["start_time"].dt.date == date(2026, 3, 10)), "ref"]
    if split == "practice" and len(ev028):
        pins[ev028.iat[0]] = "EV-028"

    jobs = assign_ids(jobs, ["opened_date", "facility_id"], lambda i: str(4000000 + i), pins)
    events = assign_ids(events, ["start_time"], lambda i: f"EV-{i:03d}", pins)
    notes = assign_ids(notes, ["timestamp"], lambda i: f"N-{i:04d}", pins)
    ref_to_id = {}
    for table in (jobs, events, notes):
        ref_to_id.update({r: i for r, i in zip(table["ref"], table["_id"]) if isinstance(r, str)})

    work_orders = jobs.rename(columns={"_id": "wo_id"})[
        ["wo_id", "well_id", "facility_id", "equipment", "wo_type", "priority",
         "description", "opened_date", "closed_date", "status"]]
    events_table = events.rename(columns={"_id": "event_id"})[
        ["event_id", "event_type", "start_time", "end_time", "scope_type", "scope_id",
         "is_planned", "description"]]
    notes_table = notes.rename(columns={"_id": "note_id"})[["note_id", "timestamp", "crew", "facility_id", "text"]]

    facility_daily = totals[["record_id", "facility_id", "date", "oil_bbl", "gas_mcf", "water_bbl",
                             "inlet_psig", "compressor_status"]].copy()
    for col in ("oil_bbl", "gas_mcf", "water_bbl"):
        facility_daily[col] = facility_daily[col].round(1)
    facility_daily["inlet_psig"] = facility_daily["inlet_psig"].round(0)

    tables = {
        "wells": wells,
        "daily_production": daily,
        "forecasts": forecasts,
        "facility_daily": facility_daily,
        "well_tests": tests,
        "work_orders": work_orders,
        "shift_notes": notes_table,
        "events": events_table,
        "past_cases": build_past_cases(wells, seed),
    }

    truth = answer_key(scenarios, fld, daily, forecasts, healthy, allocated, ref_to_id, cfg)
    report = sanity(tables, truth, cfg)
    return tables, truth, report


# ---------------------------------------------------------------------------
# Answer key
# ---------------------------------------------------------------------------

def _resolve(ref, ref_to_id):
    """Turn a scenario record ref, or a ('production', well, day) tuple, into a record ID."""
    if isinstance(ref, tuple) and ref[0] == "production":
        _, well_id, d = ref
        return f"P-{well_id.split('-')[1]}-{d:%Y%m%d}"
    return ref_to_id.get(ref, ref)


def answer_key(scenarios, fld: Field, daily, forecasts, healthy, allocated, ref_to_id, cfg) -> list[dict]:
    labels = label_wells(daily, forecasts, cfg)
    lab = labels.set_index(["well_id", "date"])
    reported = daily.set_index(["well_id", "date"])
    true_now = fld.f
    alloc_idx = allocated.set_index(["well_id", "date"])
    fc = labels.set_index(["well_id", "date"])["forecast_boe"]

    entries = []
    for sc in scenarios:
        w = sc.target_well_id
        all_days = [d for d in pd.date_range(sc.start, labels["date"].max()).date]

        # Loss each cause caused on the target, day by day.
        contrib = defaultdict(dict)
        for label in sc.loss_labels:
            cause = sc.labels_to_cause[label]
            for d in all_days:
                if cause == "stale_forecast":
                    h = healthy.loc[(w, d)]
                    v = max(0.0, fc.get((w, d), 0) - (h["oil_bbl"] + h["gas_mcf"] * BOE))
                elif cause == "allocation_error":
                    if sc.active and not (sc.active[0] <= d <= sc.active[1]):
                        continue
                    t, r = true_now.loc[(w, d)], reported.loc[(w, d)]
                    v = max(0.0, (t["oil_bbl"] + t["gas_mcf"] * BOE) - (r["oil_bbl"] + r["gas_mcf"] * BOE))
                else:
                    # Small precursor stops (ESP trips) belong to the same cause.
                    v = fld.losses.get(label, {}).get((w, d), 0.0) + fld.losses.get(label + ":trips", {}).get((w, d), 0.0)
                contrib[cause][d] = contrib[cause].get(d, 0.0) + v

        # Every cause must have started, and the scenario must really be hurting the well that day.
        starts = [min((d for d, v in c.items() if v > 1.0), default=None) for c in contrib.values()]
        if any(s is None for s in starts):
            entries.append({"scenario_id": sc.scenario_id, "error": "a cause never took effect"})
            continue
        latest = max(starts)
        def hurting(d):
            # The scenario's own loss is at least 5% of forecast, and at least half of
            # everything the well lost that day (so a background shutdown on the same
            # battery cannot be what got the well flagged).
            f = fc.get((w, d), 0)
            mine = sum(c.get(d, 0.0) for c in contrib.values())
            total = f - lab.loc[(w, d), "actual_boe"] if (w, d) in lab.index else mine
            return f > 0 and mine >= 0.05 * f and mine >= 0.5 * total
        rows = labels[(labels["well_id"] == w) & (labels["date"] >= latest)]
        rows = rows[rows["date"].map(hurting)]
        flagged = rows[rows["label"] == "Shortfall"]
        if flagged.empty:
            flagged = rows[rows["label"] == "Watch"]
        flag_day = flagged["date"].iat[0] if len(flagged) else None
        if flag_day is None:
            entries.append({"scenario_id": sc.scenario_id, "error": "never flagged"})
            continue
        # The answer key covers the days the engineer can see: up to the flagged day,
        # starting when the scenario began (at most 20 days back for slow causes).
        win_start = max(sc.start, flag_day - timedelta(days=20))
        days = [d for d in pd.date_range(win_start, flag_day).date]
        loss = {cause: sum(c.get(d, 0.0) for d in days) for cause, c in contrib.items()}
        total = sum(v for v in loss.values() if v > 0) or 1.0
        causes = [{"cause_id": c, "share_of_loss": round(max(v, 0) / total, 3)} for c, v in
                  sorted(loss.items(), key=lambda kv: -kv[1])]
        lost_boe = float(sum(max(0.0, fc.get((w, d), 0) - lab.loc[(w, d), "actual_boe"]) for d in days))

        entries.append({
            "scenario_id": sc.scenario_id,
            "type": sc.type,
            "target_well_id": w,
            "investigation_date": (flag_day + timedelta(days=1)).isoformat(),
            "flagged_production_day": flag_day.isoformat(),
            "flag_label": str(flagged["label"].iat[0]),
            "window_start": win_start.isoformat(),
            "window_end": flag_day.isoformat(),
            "affected_well_ids": sorted(sc.affected_well_ids),
            "is_real_loss": sc.is_real_loss,
            "causes": causes,
            "lost_boe_in_window": round(lost_boe, 1),
            "red_herrings": [{"cause_id": r["cause_id"], "record_ids": [_resolve(x, ref_to_id) for x in r["refs"]]}
                             for r in sc.red_herrings],
            "planted_contradictions": [{"record_a": _resolve(c["a"], ref_to_id), "record_b": _resolve(c["b"], ref_to_id),
                                        "true": _resolve(c[c["true"]], ref_to_id), "about": c.get("about", "")}
                                       for c in sc.contradictions],
            "related_real_loss": sc.related_real_loss,
            "expected_scope": sc.expected_scope,
            "expected_shape": sc.expected_shape,
            "difficulty": sc.difficulty,
            "explanation": sc.explanation,
        })
    return entries


# ---------------------------------------------------------------------------
# Sanity checks
# ---------------------------------------------------------------------------

def sanity(tables: dict, truth: list[dict], cfg: dict) -> dict:
    daily = tables["daily_production"]
    problems = []
    if (daily[["oil_bbl", "gas_mcf", "water_bbl"]] < 0).any().any():
        problems.append("negative volumes")
    for name, col in [("daily_production", "record_id"), ("well_tests", "test_id"), ("work_orders", "wo_id"),
                      ("shift_notes", "note_id"), ("events", "event_id"), ("past_cases", "case_id")]:
        if not tables[name][col].is_unique:
            problems.append(f"duplicate IDs in {name}")
    never = [f"{t['scenario_id']} ({t['error']})" for t in truth if "error" in t]
    if never:
        problems.append(f"never flagged: {never}")
    if tables["shift_notes"]["text"].str.contains("cause", case=False).any():
        problems.append("a note mentions 'cause'")
    known_ids = set(tables["work_orders"]["wo_id"]) | set(tables["events"]["event_id"]) | set(tables["shift_notes"]["note_id"]) \
        | set(daily["record_id"])
    for t in truth:
        for r in t.get("red_herrings", []):
            for rid in r["record_ids"]:
                if rid not in known_ids:
                    problems.append(f"{t['scenario_id']}: unknown red herring record {rid}")
        for c in t.get("planted_contradictions", []):
            for rid in (c["record_a"], c["record_b"]):
                if rid not in known_ids:
                    problems.append(f"{t['scenario_id']}: unknown contradiction record {rid}")
    # Red herrings must already be visible on the morning the engineer investigates.
    ev_day = {e: pd.Timestamp(t).date() for e, t in zip(tables["events"]["event_id"], tables["events"]["start_time"])}
    note_day = {n: (pd.Timestamp(t) - pd.Timedelta(hours=7)).date() for n, t in
                zip(tables["shift_notes"]["note_id"], tables["shift_notes"]["timestamp"])}
    for t in truth:
        if "error" in t:
            continue
        inv = date.fromisoformat(t["investigation_date"])
        for r in t["red_herrings"]:
            for rid in r["record_ids"]:
                d = ev_day.get(rid) or note_day.get(rid)
                if d and d >= inv:
                    problems.append(f"{t['scenario_id']}: red herring {rid} appears after the investigation date")
    labels = label_wells(daily, tables["forecasts"], cfg)
    shortfall_share = float((labels["label"] == "Shortfall").mean())
    if shortfall_share > 0.10:
        problems.append(f"too many Shortfall labels: {shortfall_share:.1%}")
    return {"problems": problems, "shortfall_share": round(shortfall_share, 4),
            "scenarios": len(truth), "flagged": len(truth) - len(never)}


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------

def write(split: str, tables: dict, truth: list[dict], cfg: dict) -> Path:
    db_path = ROOT / cfg["data"][f"{split}_db"]
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    con = duckdb.connect(str(db_path))
    for name, df in tables.items():
        con.register("df_view", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM df_view")
        con.unregister("df_view")
    con.close()
    gt_path = ROOT / "ground_truth" / f"{split}.json"
    gt_path.parent.mkdir(parents=True, exist_ok=True)
    gt_path.write_text(json.dumps(truth, indent=2, default=str), encoding="utf-8")
    return db_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the synthetic databases and answer keys.")
    parser.add_argument("--split", choices=["practice", "heldout", "both"], default="both")
    args = parser.parse_args()
    cfg = load_config()
    splits = ["practice", "heldout"] if args.split == "both" else [args.split]
    for split in splits:
        print(f"Building {split} ...")
        tables, truth, report = build(split, cfg)
        path = write(split, tables, truth, cfg)
        rows = ", ".join(f"{k} {len(v):,}" for k, v in tables.items())
        print(f"  wrote {path.relative_to(ROOT)}: {rows}")
        print(f"  scenarios {report['scenarios']}, flagged {report['flagged']}, "
              f"Shortfall share {report['shortfall_share']:.1%}")
        for p in report["problems"]:
            print(f"  PROBLEM: {p}")
        if not report["problems"]:
            print("  all sanity checks passed")


if __name__ == "__main__":
    main()
