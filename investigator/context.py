"""Stage 4: context. Gather every record the later stages may read, in one pack.

Plain words: once we know the well, the loss window and the scope, we collect the
records an engineer would pull up: shift notes, work orders, the events calendar, well
tests, the battery's daily totals and how the neighbours did. The window runs from 14
days before the loss started to the last visible day, so slow build-ups show their early
signs. Everything is already cut off at the investigation morning by the DataStore.

The pack also lists every record ID in it. Stage 12 uses that list to check that the
brief only cites records that were really in front of the investigator.
"""

from __future__ import annotations

from datetime import timedelta

import pandas as pd

from investigator.config import load_config
from investigator.db import DataStore
from investigator.detector import gap_table
from investigator.models import ContextPack, Intake, Scoping


def _records(df: pd.DataFrame) -> list[dict]:
    out = []
    for r in df.to_dict(orient="records"):
        out.append({k: (None if (not isinstance(v, (list, dict)) and pd.isna(v)) else
                        v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()})
    return out


def run_context(store: DataStore, intake: Intake, scoping: Scoping, config: dict | None = None) -> ContextPack:
    cfg = config or load_config()
    lookback = cfg["context"]["lookback_days"]
    start = intake.loss_start - timedelta(days=lookback)
    wells = store.wells()

    # Notes are written per battery. For a shared scope, read every battery the group touches.
    affected = set(scoping.affected_well_ids) | {intake.well_id}
    facilities = sorted(set(wells.loc[wells["well_id"].isin(affected), "facility_id"]) | {intake.facility_id})

    notes = store.notes(facilities, start)
    work_orders = store.work_orders(facility_ids=facilities, well_ids=sorted(affected), start=start)
    events = store.events(start)
    tests = store.well_tests([intake.well_id], start=start - timedelta(days=60))   # the last couple of tests
    fac = store.facility_daily(facilities, start)

    # Neighbours at the same battery: their gap before and during the loss window.
    nb = wells.loc[wells["facility_id"] == intake.facility_id, "well_id"].tolist()
    g = gap_table(store.production(nb, start=start), store.forecasts(nb, start=start))
    during = g["date"] >= intake.loss_start
    summary = (g.assign(phase=during.map({True: "during", False: "before"}))
                 .groupby(["well_id", "phase"])["gap"].mean().unstack())
    neighbours = []
    for wid, row in summary.iterrows():
        if wid == intake.well_id:
            continue
        neighbours.append({"well_id": wid, "gap_before": round(float(row.get("before", float("nan"))), 3),
                           "gap_during": round(float(row.get("during", float("nan"))), 3)})

    ids = (list(intake.record_ids) + g["record_id"].tolist() + notes["note_id"].tolist() + work_orders["wo_id"].tolist()
           + events["event_id"].tolist() + tests["test_id"].tolist() + fac["record_id"].tolist())
    return ContextPack(window_start=start, window_end=store.last_day, facility_ids=facilities,
                       notes=_records(notes), work_orders=_records(work_orders), events=_records(events),
                       well_tests=_records(tests), facility_daily=_records(fac), neighbours=neighbours,
                       record_ids=sorted(set(map(str, ids))))
