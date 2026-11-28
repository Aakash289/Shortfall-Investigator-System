"""Stage 7: evidence. For every candidate cause, what speaks for it and what against it?

Plain words: first measure the well once (the "features": how far each phase fell, how
the water cut, pressures, hours and choke moved, how steady or erratic the slide is).
Then run each candidate's rules from investigator/causes.py over those measurements and
over the records in the evidence pack: note facts from stage 5, work orders, events,
the battery's daily totals, the neighbours and the reality check findings.

Every piece of evidence says which cause it is about, whether it is for or against,
how strong it is (strong 3, moderate 2, weak 1 point in stage 9), which kind of source
it came from, one plain sentence, and the record IDs behind it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

from investigator.db import DataStore
from investigator.detector import BOE_PER_MCF, gap_table
from investigator.models import (Candidates, ContextPack, Evidence, EvidenceSet, Intake, NoteReadingResult,
                                 RealityCheck, Scoping)

RECENT = 3          # "now" = the mean of the last 3 days of the window


@dataclass
class Case:
    """Everything the cause rules may look at, in one place."""
    intake: Intake
    reality: RealityCheck
    scoping: Scoping
    context: ContextPack
    notes: NoteReadingResult
    f: dict                                   # features
    prod: pd.DataFrame                        # the well's rows, 14 days before the loss to the last day
    events: pd.DataFrame
    work_orders: pd.DataFrame
    facility: pd.DataFrame
    store_last_day: date
    extra: dict = field(default_factory=dict)


def _mean(s) -> float | None:
    s = pd.Series(s).dropna()
    return float(s.mean()) if len(s) else None


def _rel(now, before) -> float | None:
    if now is None or before is None or before <= 0:
        return None
    return round(1 - now / before, 3)


def measure(intake: Intake, prod: pd.DataFrame, fc: pd.DataFrame) -> dict:
    """The well's features, comparing the last days of the window with the 14 days before."""
    g = gap_table(prod, fc)
    before = g[(g["date"] < intake.loss_start) & (g["date"] >= intake.loss_start - timedelta(days=14))]
    win = g[g["date"] >= intake.loss_start]
    now = win.tail(RECENT)
    f: dict = {"days": len(win), "shape": intake.shape}

    for ph in ("oil_bbl", "gas_mcf", "water_bbl"):
        f[f"{ph.split('_')[0]}_drop"] = _rel(_mean(now[ph]), _mean(before[ph]))
    liq_b = _mean(before["oil_bbl"] + before["water_bbl"])
    liq_n = _mean(now["oil_bbl"] + now["water_bbl"])
    f["liquid_drop"] = _rel(liq_n, liq_b)
    boe_b = _mean(before["actual_boe"])
    f["zero_days"] = int((win["actual_boe"] < 0.05 * (boe_b or 1)).sum())
    f["zero_days_recent"] = int((now["actual_boe"] < 0.05 * (boe_b or 1)).sum())

    def cut(df):
        liq = df["oil_bbl"] + df["water_bbl"]
        return _mean(df["water_bbl"][liq > 0] / liq[liq > 0])
    cb, cn = cut(before), cut(now)
    f["water_cut_before"], f["water_cut_now"] = cb, cn
    f["water_cut_change"] = None if cb is None or cn is None else round(cn - cb, 3)

    lift = g["tubing_psig"] - g["line_psig"]
    lb, ln = _mean(lift[before.index]), _mean(lift[now.index])
    f["lift_before"], f["lift_now"] = lb, ln
    f["lift_ratio"] = None if lb is None or ln is None or lb <= 0 else round(ln / lb, 3)
    f["tubing_change"] = None if _mean(before["tubing_psig"]) is None or _mean(now["tubing_psig"]) is None else \
        round(_mean(now["tubing_psig"]) - _mean(before["tubing_psig"]), 1)
    cbf, cnw = _mean(before["casing_psig"]), _mean(now["casing_psig"])
    f["casing_change"] = None if cbf is None or cnw is None else round(cnw - cbf, 1)
    f["casing_change_pct"] = None if not cbf else round((cnw - cbf) / cbf, 3) if cnw is not None else None
    f["line_change"] = round(_mean(now["line_psig"]) - _mean(before["line_psig"]), 1) \
        if _mean(before["line_psig"]) is not None and _mean(now["line_psig"]) is not None else None

    f["uptime_lost_hours"] = round(float((24 - win["uptime_hours"].fillna(24)).sum()), 1)
    f["uptime_lost_last_day"] = round(float(24 - win["uptime_hours"].fillna(24).iloc[-1]), 1) if len(win) else 0.0

    # How fast the loss is growing, as share of forecast per day (gradual losses).
    if len(win) >= 4:
        f["slide_per_day"] = round(float(np.polyfit(np.arange(len(win)), win["gap"].to_numpy(), 1)[0]), 4)
    else:
        f["slide_per_day"] = None
    # Erratic: day-to-day swings in volume during the window compared with before.
    sw_b = before["actual_boe"].pct_change().abs().median() if len(before) > 3 else None
    sw_n = win["actual_boe"].pct_change().abs().median() if len(win) > 3 else None
    f["erratic_ratio"] = None if not sw_b or sw_n is None or pd.isna(sw_b) or pd.isna(sw_n) else round(float(sw_n / sw_b), 2)
    f["gap_now"] = round(float(now["gap"].mean()), 3) if len(now) else None
    f["boe_before"] = round(boe_b, 1) if boe_b else None
    return f


def run_evidence(store: DataStore, intake: Intake, reality: RealityCheck, scoping: Scoping,
                 context: ContextPack, notes: NoteReadingResult, candidates: Candidates,
                 lead_scale: int = 1) -> EvidenceSet:
    """lead_scale > 1 is the wider second pass: notes and work orders are looked for that
    many times further back before the loss started."""
    from investigator.causes import RULES, common_checks
    start = context.window_start
    prod = store.production([intake.well_id], start=start)
    fc = store.forecasts([intake.well_id], start=start)
    f = measure(intake, prod, fc)
    case = Case(intake=intake, reality=reality, scoping=scoping, context=context, notes=notes, f=f,
                prod=prod, events=pd.DataFrame(context.events), work_orders=pd.DataFrame(context.work_orders),
                facility=pd.DataFrame(context.facility_daily), store_last_day=store.last_day,
                extra={"lead_scale": lead_scale})
    items: list[Evidence] = []
    for c in candidates.candidates:
        found = RULES[c.cause_id](case) + common_checks(case, c)
        items.extend(found)
    return EvidenceSet(items=items, features=f)


def boe_of(row) -> float:
    return float(row["oil_bbl"] + row["gas_mcf"] * BOE_PER_MCF)
