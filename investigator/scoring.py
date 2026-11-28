"""Stage 9: score and loss split. Which causes are kept, and how much of the loss is each?

Plain words:

1. Score. Every piece of evidence is worth points: strong 3, moderate 2, weak 1. Evidence
   for a cause adds, evidence against subtracts. Evidence stage 8 set aside (it rests on a
   record not to believe) counts for nothing; evidence stage 8 added counts like any other.
   A cause is kept if its score is at least 4 (config: scoring.keep_threshold).

2. Loss split. The lost volume (boe over the loss window) is shared out between the kept
   causes in two steps:
     a. Causes whose effect can be measured get exactly that: a power outage gets the hours
        it lasted times the well's forecast rate; a choke cut gets the flow the smaller
        choke takes away; a line squeeze or a gas cutback gets the drop its whole group saw;
        a stale forecast gets the gap that was already there before the loss started.
     b. What is left goes to the other kept causes (a pump failure, scale, an allocation
        error...) in proportion to their scores.
   Anything no kept cause can account for is reported as unexplained, never forced onto a
   cause. If no cause is kept at all, the best-scoring one is named as a lead to check,
   clearly marked as not confirmed. A kept cause explaining under 10% of the loss (config: scoring.min_loss_share)
   stays in the list but is not called a cause of this loss.

3. Real or paper. If the causes explaining the loss are stale forecast, allocation error or
   meter fault, the loss is on paper; a mix is "partly".
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pandas as pd

from catalog import load_catalog
from investigator.config import load_config
from investigator.db import DataStore
from investigator.detector import gap_table
from investigator.models import (Candidates, CauseScore, ContextPack, ContradictionResult, EvidenceSet, Intake,
                                 RealityCheck, ScoreResult, Scoping)

POINTS = {"strong": 3, "moderate": 2, "weak": 1}
PAPER = {"stale_forecast", "allocation_error", "meter_fault"}
MEASURED = {"power_outage", "planned_shutdown", "choke_change", "line_constraint", "curtailment", "battery_trip",
            "stale_forecast"}


def _explain(name, items, score, kept, threshold):
    def part(xs):
        if not xs:
            return "nothing"
        return ", ".join(f"{e.strength} {e.source} {POINTS[e.strength]}" for e in xs)
    pro = [e for e in items if e.supports]
    con = [e for e in items if not e.supports]
    pf, pa = sum(POINTS[e.strength] for e in pro), sum(POINTS[e.strength] for e in con)
    return (f"{name}: {pf} for ({part(pro)}), {pa} against ({part(con)}). Score {score}, "
            f"{'kept' if kept else 'not kept'} (keep threshold {threshold}).")


def _event_hours_by_day(ev: pd.DataFrame, days: list) -> dict:
    """Hours of each event overlapping each production day (7:00 AM to 7:00 AM)."""
    out = {}
    for d in days:
        lo = datetime.combine(d, time(7))
        hi = lo + timedelta(days=1)
        h = 0.0
        for _, r in ev.iterrows():
            s, e = pd.Timestamp(r["start_time"]).to_pydatetime(), pd.Timestamp(r["end_time"]).to_pydatetime()
            h += max(0.0, (min(hi, e) - max(lo, s)).total_seconds() / 3600)
        out[d] = min(24.0, h)
    return out


def run_scoring(store: DataStore, intake: Intake, reality: RealityCheck, scoping: Scoping, context: ContextPack,
                candidates: Candidates, evidence: EvidenceSet, contradictions: ContradictionResult | None = None,
                config: dict | None = None) -> ScoreResult:
    cfg = config or load_config()
    keep_at = cfg["scoring"]["keep_threshold"]
    min_share = cfg["scoring"]["min_loss_share"]
    catalog = load_catalog()

    items = [e for e in evidence.items if not e.set_aside] + (contradictions.added_evidence if contradictions else [])
    scores: list[CauseScore] = []
    for c in candidates.candidates:
        mine = [e for e in items if e.cause_id == c.cause_id]
        pf = sum(POINTS[e.strength] for e in mine if e.supports)
        pa = sum(POINTS[e.strength] for e in mine if not e.supports)
        score = pf - pa
        kept = score >= keep_at
        scores.append(CauseScore(cause_id=c.cause_id, name=c.name, group=c.group, points_for=pf, points_against=pa,
                                 score=score, sources=sorted({e.source for e in mine if e.supports}), kept=kept,
                                 explanation=_explain(c.name, mine, score, kept, keep_at)))
    scores.sort(key=lambda s: (-s.score, s.cause_id))
    kept = [s for s in scores if s.kept]

    # ---- the loss window, day by day ----
    prod = store.production([intake.well_id], start=intake.loss_start)
    g = gap_table(prod, store.forecasts([intake.well_id], start=intake.loss_start))
    g = g[g["date"] >= intake.loss_start]
    days = list(g["date"])
    fc = dict(zip(g["date"], g["forecast_boe"]))
    lost_day = dict(zip(g["date"], g["lost_boe"].clip(lower=0)))
    total = float(sum(lost_day.values()))

    # ---- a. causes with a measurable effect ----
    events = pd.DataFrame(context.events)
    f = evidence.features
    measured: dict[str, tuple[float, str]] = {}
    for s in kept:
        cid = s.cause_id
        if cid not in MEASURED:
            continue
        boe, basis = 0.0, ""
        if cid in ("power_outage", "planned_shutdown") and len(events):
            if cid == "power_outage":
                ev = events[(events["event_type"] == "power_outage") & (events["scope_id"] == intake.power_feeder_id)]
            else:
                ev = events[(events["event_type"] == "planned_shutdown") & (events["scope_id"] == intake.facility_id)
                            & events["is_planned"]]
            hrs = _event_hours_by_day(ev, days)
            boe = sum(min(lost_day[d], fc[d] * hrs[d] / 24) for d in days)
            basis = f"{sum(hrs.values()):.1f} hours of {', '.join(ev['event_id'])} times the forecast rate"
        elif cid == "choke_change":
            cuts = [x for x in intake.choke_changes if x.to_64ths < x.from_64ths]
            if cuts:
                x = cuts[0]
                drop = 1 - (x.to_64ths / x.from_64ths) ** 0.5
                boe = sum(min(lost_day[d], fc[d] * drop) for d in days if d >= x.date)
                basis = f"the choke cut from {x.from_64ths}/64 to {x.to_64ths}/64 takes about {drop:.0%} of the flow"
        elif cid in ("line_constraint", "curtailment", "battery_trip"):
            drop = scoping.group_median_drop if scoping.group_median_drop is not None else None
            if drop is None and scoping.shared_group is not None and scoping.route == "shared":
                drop = max(0.0, scoping.target_drop)
            if drop:
                active = days if cid != "battery_trip" else days[:1]
                boe = sum(min(lost_day[d], fc[d] * drop) for d in active)
                basis = f"the drop its whole group saw (about {drop:.0%})"
        elif cid == "stale_forecast":
            before = gap_table(store.production([intake.well_id], start=intake.loss_start - timedelta(days=14)),
                               store.forecasts([intake.well_id], start=intake.loss_start - timedelta(days=14)))
            before = before[before["date"] < intake.loss_start]
            base = float(before["gap"].median()) if len(before) else None
            if base is None or len(kept) == 1:
                boe, basis = total, "the forecast is wrong, so the whole gap is on paper"
            elif base > 0:
                boe = sum(min(lost_day[d], fc[d] * base) for d in days)
                basis = f"the gap of about {base:.0%} that was already there before the loss started"
        if boe > 0:
            measured[cid] = (boe, basis)
    m_total = sum(b for b, _ in measured.values())
    if m_total > total > 0:                           # never more than was lost
        measured = {k: (b * total / m_total, basis + " (scaled so the parts add up to the loss)")
                    for k, (b, basis) in measured.items()}
        m_total = total

    # ---- b. the rest, by score ----
    rest = max(0.0, total - m_total)
    others = [s for s in kept if s.cause_id not in measured]
    weight = sum(max(s.score, 1) for s in others)
    for s in scores:
        if s.cause_id in measured:
            s.lost_boe, s.split_basis = measured[s.cause_id]
        elif s in others and weight:
            s.lost_boe = rest * max(s.score, 1) / weight
            s.split_basis = (("the whole loss" if not measured else "the part no measured cause accounts for")
                             if len(others) == 1 else
                             f"the part no measured cause accounts for, shared by score with "
                             f"{', '.join(o.cause_id for o in others if o is not s)}")
        s.share = round(s.lost_boe / total, 3) if total > 0 else 0.0
        s.lost_boe = round(s.lost_boe, 1)
    explained = sum(s.lost_boe for s in scores)
    unexplained = max(0.0, total - explained)

    # Kept but explaining less than the minimum share: listed, not called a cause of this loss.
    for s in kept:
        if s.share < min_share:
            s.split_basis += f" (under {min_share:.0%} of the loss, so noted but not a main cause)"
    main = sorted([s for s in kept if s.share >= min_share], key=lambda s: (-s.share, -s.score))
    # Nothing kept: still name the best-scoring cause as a lead for the engineer to check.
    lead = None
    if not main:
        best = next((s for s in scores if s.score >= 1 and s.points_for > 0), None)
        lead = best.cause_id if best else None

    paper = sum(s.share for s in main if s.cause_id in PAPER)
    real = "no" if main and paper >= 0.9 else "partly" if paper >= 0.1 else "yes"

    if not main:
        summary = (f"No cause reached the keep threshold of {keep_at} points: the loss of {total:,.0f} boe is "
                   f"unexplained for now.")
        if lead:
            b = next(s for s in scores if s.cause_id == lead)
            summary += f" Best lead to check: {catalog[lead].name} ({b.score} points)."
    else:
        parts = "; ".join(f"{catalog[s.cause_id].name} {s.share:.0%} ({s.lost_boe:,.0f} boe)" for s in main)
        summary = f"Of {total:,.0f} boe lost: {parts}" + (f"; unexplained {unexplained / total:.0%}" if total and unexplained / total >= 0.05 else "") + "."
        if real == "no":
            summary += " The loss is on paper only: the well itself is producing."
        elif real == "partly":
            summary += f" About {paper:.0%} of it is on paper only."
    return ScoreResult(causes=scores, kept=[s.cause_id for s in main], best_lead=lead, lost_boe=round(total, 1),
                       unexplained_share=round(unexplained / total, 3) if total else 1.0,
                       unexplained_boe=round(unexplained, 1), real_loss=real, summary=summary)
