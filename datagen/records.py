"""Write the background records: well tests, routine work orders and routine events.

Plain words: a real field produces a lot of paperwork that has nothing to do with
any problem. This module writes that boring background, because without it every
work order or event would point straight at a planted scenario and the problem
would be too easy.

  well tests    every 25 to 35 days per well, about 3% cut short and invalid
  work orders   preventive pump and battery maintenance, plus minor repairs
  events        short feeder blips, planned battery shutdowns (some postponed
                without updating the calendar), weather warnings and small
                gas curtailment notices

Events that really happen also change production (a feeder blip costs electric
wells a little uptime, a planned shutdown stops a battery). Events that never
reach the wells (a freeze warning, a postponed shutdown) change nothing: they are
the raw material for red herrings.

IDs are not assigned here. generate.py numbers all records at the end, after the
scenario records are added, so IDs follow date order like a real system.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Well tests
# ---------------------------------------------------------------------------

# Tests the docs quote, so the demo matches: W-112 on 03/02 and W-140 on 03/28.
PINNED_TESTS = {("W-112", date(2026, 3, 2)): "WT-0912", ("W-140", date(2026, 3, 28)): "WT-1377"}


def schedule_well_tests(wells: pd.DataFrame, start: date, days: int, seed: int) -> pd.DataFrame:
    """Decide which day each well is tested: first test in the first month, then every 25 to 35 days."""
    rng = np.random.default_rng(seed + 20)
    end = start + timedelta(days=days - 1)
    rows = []
    for well_id in wells["well_id"]:
        day = start + timedelta(days=int(rng.integers(0, 30)))
        while day <= end:
            rows.append({"well_id": well_id, "test_date": day})
            day += timedelta(days=int(rng.integers(25, 36)))
    # Make sure the pinned tests exist on their dates. They are added as extra tests
    # (a retest), so the regular monthly rhythm is never stretched.
    for (well_id, on), _ in PINNED_TESTS.items():
        rows.append({"well_id": well_id, "test_date": on})
    sched = pd.DataFrame(rows)
    return sched.drop_duplicates().sort_values(["test_date", "well_id"]).reset_index(drop=True)


def measure_well_tests(schedule: pd.DataFrame, frame: pd.DataFrame, seed: int) -> pd.DataFrame:
    """Measure each scheduled test from the TRUE production, with about 3% error.

    Run this after scenarios are planted, so a test taken during a failure shows it.
    About 3% of tests are cut short (8 to 19.5 hours) and marked invalid.
    """
    rng = np.random.default_rng(seed + 21)
    day = frame.set_index(["well_id", "date"])
    keys = list(zip(schedule["well_id"], schedule["test_date"]))
    true = day.loc[keys]
    hours = true["uptime_hours"].to_numpy()
    per_day = np.maximum(hours, 0.5) / 24.0
    error = rng.normal(1.0, 0.03, (len(keys), 3))
    out = schedule.copy()
    out["oil_bbl_d"] = (true["oil_bbl"].to_numpy() / per_day * error[:, 0]).round(1)
    out["gas_mcf_d"] = (true["gas_mcf"].to_numpy() / per_day * error[:, 1]).round(1)
    out["water_bbl_d"] = (true["water_bbl"].to_numpy() / per_day * error[:, 2]).round(1)
    out["tubing_psig"] = true["tubing_psig"].to_numpy().round(0)
    invalid = rng.random(len(out)) < 0.03
    out["duration_hours"] = np.where(invalid, rng.uniform(8, 19.5, len(out)), 24.0).round(1)
    out["is_valid"] = ~invalid
    pinned = out.apply(lambda r: (r["well_id"], r["test_date"]) in PINNED_TESTS, axis=1)
    out.loc[pinned, ["duration_hours", "is_valid"]] = [24.0, True]
    return out


def number_well_tests(tests: pd.DataFrame) -> pd.DataFrame:
    """Give tests IDs in date order (WT-0001 ...), keeping the IDs the docs quote."""
    out = tests.sort_values(["test_date", "well_id"]).reset_index(drop=True)
    out["test_id"] = [f"WT-{i:04d}" for i in range(1, len(out) + 1)]
    for (well_id, on), wanted in PINNED_TESTS.items():
        mine = out.index[(out["well_id"] == well_id) & (out["test_date"] == on)]
        holder = out.index[out["test_id"] == wanted]
        if len(mine) and len(holder):
            out.loc[[mine[0], holder[0]], "test_id"] = out.loc[[holder[0], mine[0]], "test_id"].to_numpy()
    cols = ["test_id", "well_id", "test_date", "duration_hours", "oil_bbl_d", "gas_mcf_d",
            "water_bbl_d", "tubing_psig", "is_valid"]
    return out[cols]


# ---------------------------------------------------------------------------
# Background work orders
# ---------------------------------------------------------------------------

PM_TEXT = {
    "esp": ["QTRLY PM - ESP DRIVE CHECK, MEGGER CABLE", "ESP VSD FILTER CHANGE"],
    "rod_pump": ["QTRLY PM - CHECK STUFFING BOX, BELTS", "PUMPING UNIT GREASE & ALIGN"],
    "gas_lift": ["QTRLY PM - GAS LIFT METER CAL", "CHECK INJ CHOKE & METER RUN"],
    "natural_flow": ["WELLHEAD PM - GREASE VALVES", "CHECK CHOKE & SAFETY VALVE"],
}
BATTERY_PM = ["MONTHLY BATTERY PM - SEPARATOR DUMPS", "COMPRESSOR PM - OIL & FILTERS",
              "LACT UNIT PROVE", "TANK GAUGE CHECK & CALIBRATE"]
MINOR_REPAIRS = [
    ("flowline", "FLOWLINE LEAK AT RISER - CLAMP"),
    ("wellhead", "STUFFING BOX LEAKING - REPACK"),
    ("separator", "LEVEL SWITCH FAILED - REPLACE"),
    ("chemical pump", "CHEM PUMP NOT STROKING - REPAIR"),
    ("wellhead", "CHOKE BODY LEAK - REPLACE GASKET"),
    ("separator", "DUMP VALVE STICKING - REBUILD"),
    ("meter", "METER RUN PLATE INSPECTION"),
]


def background_work_orders(wells: pd.DataFrame, start: date, days: int, seed: int) -> pd.DataFrame:
    """About 300 preventive and 140 minor corrective work orders, none tied to a scenario."""
    rng = np.random.default_rng(seed + 22)
    end = start + timedelta(days=days - 1)
    rows = []

    def add(well_id, facility_id, equipment, wo_type, priority, text, opened, duration):
        closed = opened + timedelta(days=duration)
        status = "closed" if closed <= end - timedelta(days=3) else ("in_progress" if opened <= end - timedelta(days=1) else "open")
        rows.append({"well_id": well_id, "facility_id": facility_id, "equipment": equipment,
                     "wo_type": wo_type, "priority": priority, "description": text,
                     "opened_date": opened, "closed_date": closed if status == "closed" else None,
                     "status": status})

    # Preventive maintenance on about 230 wells' lift equipment over the period.
    lifted = wells.sample(n=230, random_state=int(rng.integers(0, 1_000_000)))
    for _, w in lifted.iterrows():
        opened = start + timedelta(days=int(rng.integers(0, days)))
        text = PM_TEXT[w["lift_type"]][int(rng.integers(0, 2))]
        equip = {"esp": "ESP", "rod_pump": "rod pump", "gas_lift": "gas lift", "natural_flow": "wellhead"}[w["lift_type"]]
        add(w["well_id"], w["facility_id"], equip, "preventive", 4, text, opened, 0)

    # Monthly battery PM at each of the 12 batteries.
    for facility_id in sorted(wells["facility_id"].unique()):
        for month in range(days // 30):
            opened = start + timedelta(days=month * 30 + int(rng.integers(0, 28)))
            text = BATTERY_PM[int(rng.integers(0, len(BATTERY_PM)))]
            equip = "compressor" if "COMPRESSOR" in text else "separator"
            add(None, facility_id, equip, "preventive", 4, text, opened, int(rng.integers(0, 2)))

    # Minor corrective repairs that never stop a well.
    for _ in range(140):
        w = wells.iloc[int(rng.integers(0, len(wells)))]
        equip, text = MINOR_REPAIRS[int(rng.integers(0, len(MINOR_REPAIRS)))]
        opened = start + timedelta(days=int(rng.integers(0, days)))
        on_battery = equip in ("separator", "meter")
        add(None if on_battery else w["well_id"], w["facility_id"], equip, "corrective",
            int(rng.choice([2, 3, 3, 4])), text, opened, int(rng.integers(0, 4)))

    return pd.DataFrame(rows)


def number_work_orders(work_orders: pd.DataFrame, first: int = 4000001,
                       pinned: dict | None = None) -> pd.DataFrame:
    """Give work orders 7-digit IDs in opened-date order, keeping any IDs the docs quote.

    pinned maps a row index (in the input) to the ID it must have, such as 4004471.
    """
    out = work_orders.copy()
    out["_orig"] = out.index
    out = out.sort_values(["opened_date", "facility_id"], kind="stable").reset_index(drop=True)
    out["wo_id"] = [str(first + i) for i in range(len(out))]
    for orig, wanted in (pinned or {}).items():
        mine = out.index[out["_orig"] == orig]
        holder = out.index[out["wo_id"] == wanted]
        if len(mine) and len(holder):
            out.loc[[mine[0], holder[0]], "wo_id"] = out.loc[[holder[0], mine[0]], "wo_id"].to_numpy()
        elif len(mine):
            out.loc[mine[0], "wo_id"] = wanted
    cols = ["wo_id", "well_id", "facility_id", "equipment", "wo_type", "priority",
            "description", "opened_date", "closed_date", "status"]
    return out[cols]


# ---------------------------------------------------------------------------
# Background events
# ---------------------------------------------------------------------------

def _ts(d: date, hour: float) -> datetime:
    """A timestamp on day d at a given hour, rounded to the minute like a real log."""
    return datetime(d.year, d.month, d.day) + timedelta(minutes=round(hour * 60))


def background_events(wells: pd.DataFrame, start: date, days: int, seed: int) -> pd.DataFrame:
    """About 45 routine events. Each row says whether it really reaches the wells (affects_wells)."""
    rng = np.random.default_rng(seed + 23)
    rows = []

    def add(event_type, start_time, end_time, scope_type, scope_id, is_planned, description, affects):
        rows.append({"event_type": event_type, "start_time": start_time, "end_time": end_time,
                     "scope_type": scope_type, "scope_id": scope_id, "is_planned": is_planned,
                     "description": description, "affects_wells": affects})

    feeders = sorted(wells["power_feeder_id"].unique())
    # 20 short feeder blips of 15 to 90 minutes: real, but too small to raise a Shortfall.
    for _ in range(20):
        d = start + timedelta(days=int(rng.integers(0, days)))
        t0 = float(rng.uniform(0, 22))
        minutes = int(rng.integers(15, 91))
        f = feeders[int(rng.integers(0, len(feeders)))]
        add("power_outage", _ts(d, t0), _ts(d, t0 + minutes / 60), "feeder", f, False,
            f"Utility blip on {f}, {minutes} min", True)

    # Planned battery shutdowns: three happen (one is the EV-028 example), three are postponed.
    happened = [("CTB-09", date(2026, 3, 10), 6, 36, "Vessel inspection, battery down")]
    batteries = sorted(wells["facility_id"].unique())
    for _ in range(2):
        d = start + timedelta(days=int(rng.integers(20, days - 10)))
        happened.append((batteries[int(rng.integers(0, 12))], d, 6, 12, "Planned compressor overhaul"))
    for facility_id, d, h0, hours, text in happened:
        add("planned_shutdown", _ts(d, h0), _ts(d, h0 + hours), "facility", facility_id, True, text, True)
    for _ in range(3):
        d = start + timedelta(days=int(rng.integers(20, days - 10)))
        b = batteries[int(rng.integers(0, 12))]
        # Postponed: still in the calendar, but nothing happened. A ready-made red herring.
        add("planned_shutdown", _ts(d, 6), _ts(d, 18), "facility", b, True,
            "Planned separator inspection", False)

    # Weather: freeze warnings in January and February (mostly SOUTH), spring storms, summer heat.
    for _ in range(6):
        d = start + timedelta(days=int(rng.integers(0, 58)))
        area = "SOUTH" if rng.random() < 0.7 else str(rng.choice(["NORTH", "CENTRAL"]))
        add("weather", _ts(d, 0), _ts(d, 36), "area", area, False, "Hard freeze warning", False)
    for _ in range(4):
        d = start + timedelta(days=int(rng.integers(75, 140)))
        area = str(rng.choice(["NORTH", "CENTRAL", "SOUTH"]))
        add("weather", _ts(d, 14), _ts(d, 22), "area", area, False, "Severe thunderstorm watch", False)
    for _ in range(3):
        d = start + timedelta(days=int(rng.integers(150, days)))
        area = str(rng.choice(["NORTH", "CENTRAL", "SOUTH"]))
        add("weather", _ts(d, 12), _ts(d, 20), "area", area, False, "Heat advisory", False)

    # Gas curtailment notices: one day, a small cut that stays below the Shortfall line.
    for _ in range(3):
        d = start + timedelta(days=int(rng.integers(10, days - 5)))
        field = str(rng.choice(["Cedar Creek", "Red Mesa", "Dry Fork"]))
        add("curtailment", _ts(d, 7), _ts(d, 31), "field", field, False,
            "Midstream asked for 5% gas reduction for 24 hrs", True)

    return pd.DataFrame(rows).sort_values("start_time").reset_index(drop=True)


def apply_background_events(frame: pd.DataFrame, wells: pd.DataFrame,
                            events: pd.DataFrame) -> pd.DataFrame:
    """Change production for the events that really reach wells.

    Feeder blips cost electric wells the blip's hours. Planned shutdowns stop every
    well on the battery for their hours. Curtailment trims gas on the field by 5%.
    """
    out = frame.copy()
    w = wells.set_index("well_id")
    electric = w.index[w["lift_type"].isin(["esp", "rod_pump"])]
    real = events[events["affects_wells"]]
    for _, e in real.iterrows():
        day = e["start_time"].date()
        hours = (e["end_time"] - e["start_time"]).total_seconds() / 3600
        if e["event_type"] == "power_outage":
            hit = w.index[(w["power_feeder_id"] == e["scope_id"])].intersection(electric)
            _lose_hours(out, hit, day, hours)
        elif e["event_type"] == "planned_shutdown":
            hit = w.index[w["facility_id"] == e["scope_id"]]
            remaining = hours
            d = day
            while remaining > 0:
                today = min(remaining, 24.0)
                _lose_hours(out, hit, d, today)
                remaining -= today
                d += timedelta(days=1)
        elif e["event_type"] == "curtailment":
            hit = w.index[w["field_id"] == e["scope_id"]]
            mask = out["well_id"].isin(hit) & (out["date"] == day)
            out.loc[mask, "gas_mcf"] *= 0.95
    return out


def _lose_hours(frame: pd.DataFrame, well_ids, day: date, hours: float) -> None:
    """Take hours of flow away from these wells on this day, scaling volumes to match."""
    mask = frame["well_id"].isin(well_ids) & (frame["date"] == day)
    if not mask.any():
        return
    before = frame.loc[mask, "uptime_hours"]
    after = (before - hours).clip(lower=0)
    scale = np.where(before > 0, after / before, 0)
    for col in ("oil_bbl", "gas_mcf", "water_bbl"):
        frame.loc[mask, col] = frame.loc[mask, col] * scale
    frame.loc[mask, "uptime_hours"] = after
    frame.loc[mask, "uptime_reported"] = after


def to_events_table(events: pd.DataFrame, pinned: dict | None = None) -> pd.DataFrame:
    """Number events EV-001 ... in start order, keeping IDs the docs quote, and drop helper columns."""
    out = events.sort_values("start_time", kind="stable").reset_index(drop=True)
    out["event_id"] = [f"EV-{i:03d}" for i in range(1, len(out) + 1)]
    for match, wanted in (pinned or {}).items():
        scope_id, day = match
        mine = out.index[(out["scope_id"] == scope_id) & (out["start_time"].dt.date == day)]
        holder = out.index[out["event_id"] == wanted]
        if len(mine) and len(holder):
            out.loc[[mine[0], holder[0]], "event_id"] = out.loc[[holder[0], mine[0]], "event_id"].to_numpy()
    cols = ["event_id", "event_type", "start_time", "end_time", "scope_type", "scope_id",
            "is_planned", "description"]
    return out[cols]
