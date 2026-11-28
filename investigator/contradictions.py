"""Stage 8: contradictions (LLM, Sonnet, checked by code). Which records cannot all be true?

Plain words: crews write hopeful notes ("12-1H back on") before anyone checks, and an
allocated battery can show a stopped well "running 24 hours". If the investigation trusts
the wrong record, it reaches the wrong answer. So:

  1. Build a case file: the well's daily rows, the rows of any neighbour a note or a
     stage 2 finding mentions, the note facts from stage 5, work orders, events and tests,
     each with its record ID and production day.
  2. Sonnet, with a senior-engineer reviewer persona (prompts/contradiction_checker.md),
     lists every pair of records about the same well and day that cannot both be true,
     and which to believe under five trust rules.
  3. The code checks every proposal:
       - both IDs must be in the case file, and must describe the same production day;
       - the trust rules are applied by the code itself; if the model picked the other
         record, the code's answer stands and the change is written down;
       - where the code can test the claim in the data (a note says "running" and the well
         ran 0 hours), the contradiction is marked verified.
  4. The code also runs those same tests on its own, so an obvious pair the model missed
     is still caught (found_by "code").
  5. Effects on the evidence: note evidence that rests only on a record not to believe is
     set aside, and a confirmed "stopped but still reported 24 hours" adds strong
     evidence for an allocation error.

The trust rules, first that applies wins:
  1 measured beats a note   2 measured beats allocated   3 a test under 30 days beats
  allocation   4 a later note beats an earlier one   5 a note beats an allocated number
  when a measured pressure agrees with the note
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

import re

import pandas as pd

from investigator.config import load_config
from investigator.db import DataStore
from investigator.detector import BOE_PER_MCF
from investigator.llm.client import LLMClient
from investigator.llm.prompts import load_prompt
from investigator.models import (Contradiction, ContradictionReport, ContradictionResult, ContextPack, Evidence,
                                 EvidenceSet, Intake, NoteReadingResult, RealityCheck)

DOWN_HOURS = 4            # a day with fewer hours than this counts as "down"
RUNNING_OBS = {"restarted"}
DOWN_OBS = {"stopped", "would_not_restart", "waiting_on_rig"}


@dataclass
class Rec:
    id: str
    kind: str                  # production, note, test, work_order, event
    well: str | None
    day: date | None
    measured: bool = False     # metered volume and hours, or a valid test
    allocated: bool = False
    row: dict | None = None


def _day_of_production_id(rid: str) -> date:
    return datetime.strptime(rid.rsplit("-", 1)[1], "%Y%m%d").date()


# ---- the case file ---------------------------------------------------------------------------

def build_case_file(store: DataStore, intake: Intake, reality: RealityCheck, context: ContextPack,
                    notes: NoteReadingResult):
    wells = store.wells().set_index("well_id")
    start = intake.loss_start - timedelta(days=3)
    recs: dict[str, Rec] = {}

    def add_rows(df):
        for r in df.to_dict(orient="records"):
            metered = bool(wells.at[r["well_id"], "is_metered"])
            recs[r["record_id"]] = Rec(r["record_id"], "production", r["well_id"], r["date"],
                                       measured=metered, allocated=not metered, row=r)

    target = store.production([intake.well_id], start=start)
    add_rows(target)

    # Neighbours worth showing: named in stage 2 findings, or named by a note in the window.
    others = set()
    for f in reality.findings:
        for rid in f.record_ids:
            if rid.startswith("P-") and not rid.startswith(f"P-{intake.well_id[2:]}-"):
                others.add("W-" + rid.split("-")[1])
    for f in notes.facts:
        if f.production_day >= start:
            for w in f.well_ids:
                if w != intake.well_id and wells.at[w, "facility_id"] == intake.facility_id:
                    others.add(w)
    others = sorted(others)[:6]
    other_rows = store.production(others, start=start) if others else pd.DataFrame()
    if len(other_rows):
        add_rows(other_rows)

    facts = [f for f in notes.facts if f.production_day >= start]
    for f in facts:
        recs.setdefault(f.note_id, Rec(f.note_id, "note", None, f.production_day))
    for t in context.well_tests:
        d = pd.Timestamp(t["test_date"]).date()
        recs[t["test_id"]] = Rec(t["test_id"], "test", t["well_id"], d, measured=bool(t["is_valid"]), row=t)
    for w in context.work_orders:
        recs[str(w["wo_id"])] = Rec(str(w["wo_id"]), "work_order", w.get("well_id"), pd.Timestamp(w["opened_date"]).date(), row=w)
    evs = [e for e in context.events if pd.Timestamp(e["end_time"]).date() >= start - timedelta(days=1)]
    for e in evs:
        recs[e["event_id"]] = Rec(e["event_id"], "event", None, pd.Timestamp(e["start_time"]).date(), row=e)

    def prow(r):
        return (f"{r['record_id']} | {pd.Timestamp(r['date']):%m/%d/%Y} | oil {r['oil_bbl']:.1f} bbl | gas {r['gas_mcf']:.1f} Mcf | "
                f"water {r['water_bbl']:.1f} bbl | hours {r['uptime_hours']:.1f} | tubing {r['tubing_psig']} psig | "
                f"line {r['line_psig']} psig | {'allocated' if r['is_allocated'] else 'metered'}")

    text = {
        "production": "\n".join(prow(r) for r in target.to_dict(orient="records")) or "(none)",
        "other_production": ("Daily production for neighbours named in notes or earlier findings:\n" +
                             "\n".join(prow(r) for r in other_rows.to_dict(orient="records"))) if len(other_rows) else "",
        "notes": "\n".join(f"{f.note_id} | {f.timestamp} | day {f.production_day:%m/%d/%Y} | "
                           f"{', '.join(f.well_ids) or intake.facility_id + ' (battery)'} | {f.observation} | "
                           f"{f.status_after} | {f.detail}" for f in facts) or "(none)",
        "work_orders": "\n".join(f"{w['wo_id']} | {w.get('well_id') or w['facility_id']} | {w['equipment']} | {w['description']} | "
                                 f"opened {pd.Timestamp(w['opened_date']):%m/%d/%Y} | {w['status']}"
                                 for w in context.work_orders) or "(none)",
        "events": "\n".join(f"{e['event_id']} | {e['event_type']} | {e['scope_type']} {e['scope_id']} | "
                            f"{pd.Timestamp(e['start_time']):%m/%d/%Y %H:%M} to {pd.Timestamp(e['end_time']):%m/%d/%Y %H:%M} | "
                            f"{'planned' if e['is_planned'] else 'unplanned'} | {e['description']}" for e in evs) or "(none)",
        "tests": "\n".join(f"{t['test_id']} | {t['well_id']} | {pd.Timestamp(t['test_date']):%m/%d/%Y} | oil {t['oil_bbl_d']} bbl/d | "
                           f"gas {t['gas_mcf_d']} Mcf/d | {'valid' if t['is_valid'] else 'invalid'}" for t in context.well_tests) or "(none)",
    }
    return text, recs, facts


# ---- the code's own checks -------------------------------------------------------------------------

def _normal(store_rows: pd.DataFrame, well: str, before: date):
    rows = store_rows[(store_rows["well_id"] == well) & (store_rows["date"] < before)].tail(14)
    if rows.empty:
        return None, None
    boe = (rows["oil_bbl"] + rows["gas_mcf"] * BOE_PER_MCF).median()
    lift = (rows["tubing_psig"] - rows["line_psig"]).median()
    return boe, lift


HOURS_DOWN = re.compile(r"down\s+(\d+(?:\.\d+)?)\s*(?:hr|hour)")
NORMAL_WORDS = ("normal", "flowing good", "fixed", "pumping", "good after")
ALL_UP_WORDS = ("all wells", "everything up", "all up", "all producing", "all running", "rest of", "all good")


def code_checks(recs: dict[str, Rec], facts, intake: Intake, history: pd.DataFrame, last_day: date) -> list[Contradiction]:
    """The pairs the code can test on its own: a note's claim about a well against that
    well's own daily row for the same production day.

      running?  the note says the well is running or back on, but the well's row shows it down
      normal?   the note says it is flowing normally, but the well made well under its usual rate
      down?     the note says it is down, but the row shows a full day (and, at an allocated
                battery, the measured tubing pressure says it really was down)
      all up?   on the last day, a battery-wide "all wells up" note while the flagged well was down
    """
    out = []
    by_well_day = {(r.well, r.day): r for r in recs.values() if r.kind == "production"}
    notes_about_target = {f.note_id for f in facts if intake.well_id in f.well_ids}
    for f in facts:
        low = f.detail.lower()
        # "back on", "reset and running", "tripped, reset OK": all claim the well is running.
        # "unit running but no fluid" does not: the pumping unit runs, the well does not produce.
        back = any(x in low for x in ("back on", "back up", "came back", "restarted", "running again"))
        restarted = bool(f.well_ids) and (f.observation in RUNNING_OBS or (f.status_after == "running" and (
            back or f.observation in ("reset", "trip_or_alarm"))))
        says_normal = f.status_after == "running" and any(w in low for w in NORMAL_WORDS)
        m = HOURS_DOWN.search(low)
        hours_down = float(m.group(1)) if m else None
        claims_down = f.observation in DOWN_OBS and f.status_after != "running" and not restarted
        # A name that fits two wells, or a doubtful match, cannot prove a clash.
        doubtful = f.well_match == "unsure" or bool(f.also_could_be)
        wells = list(f.well_ids)
        battery_wide = (not wells and f.subject == "battery" and f.status_after == "running"
                        and any(w in low for w in ALL_UP_WORDS) and f.production_day == last_day
                        and f.note_id not in notes_about_target)
        if battery_wide:
            wells = [intake.well_id]          # "all wells up": checked against the well under investigation
        for w in wells:
            p = by_well_day.get((w, f.production_day))
            if p is None:
                continue
            r = p.row
            boe = r["oil_bbl"] + r["gas_mcf"] * BOE_PER_MCF
            normal_boe, normal_lift = _normal(history, w, intake.loss_start)
            lift = (r["tubing_psig"] - r["line_psig"]) if pd.notna(r["tubing_psig"]) else None
            no_lift = lift is not None and normal_lift and lift < max(15, 0.35 * normal_lift)
            down_in_data = r["uptime_hours"] < DOWN_HOURS or bool(normal_boe and boe < 0.15 * normal_boe) or \
                bool(p.allocated and no_lift)
            short_in_data = bool(normal_boe and boe < 0.7 * normal_boe)
            what = f"ran {r['uptime_hours']:.0f} hours and made {boe:.0f} boe" + \
                   (f" (usually about {normal_boe:.0f})" if normal_boe else "")
            if p.allocated and no_lift:
                what = f"tubing {r['tubing_psig']:.0f} psig, sitting on line pressure ({r['line_psig']:.0f}): no flow"
            # "Back on" at 06:05 only promises the last 55 minutes of the production day, so the
            # well must show at least most of the hours left after the note, or it was not running.
            written = datetime.strptime(f.timestamp, "%m/%d/%Y %H:%M")
            day_end = datetime.combine(f.production_day + timedelta(days=1), datetime.min.time()).replace(hour=7)
            left = max(0.0, (day_end - written).total_seconds() / 3600)
            too_few = r["uptime_hours"] < 0.8 * left - 0.25 and r["uptime_hours"] < 20
            if (restarted or battery_wide) and (too_few or (p.allocated and no_lift)):
                out.append(Contradiction(
                    record_a=f.note_id, record_b=p.id, well_id=w, production_day=f.production_day,
                    a_says=f"{'all wells up' if battery_wide else w + ' running again'} at {written:%H:%M}: \"{f.detail}\"",
                    b_says=what, trust=p.id, distrust=f.note_id, rule=1,
                    reason="A measured value beats a crew note: " +
                           ("the tubing pressure shows no flow." if p.allocated and no_lift else
                            f"the note leaves {left:.1f} hours of the production day, but the well ran only "
                            f"{r['uptime_hours']:.1f}."),
                    found_by="code", verified=True))
            elif says_normal and short_in_data and not down_in_data and w == intake.well_id:
                out.append(Contradiction(
                    record_a=f.note_id, record_b=p.id, well_id=w, production_day=f.production_day,
                    a_says=f"{w} flowing normally: \"{f.detail}\"", b_says=what,
                    trust=p.id, distrust=f.note_id, rule=1,
                    reason="A measured value beats a crew note: the well is running but well short of its usual rate.",
                    found_by="code", verified=True))
            elif claims_down:
                # "down 21 hrs" against 24 reported is a clash; "went down" with no hours
                # needs a full 24 to clash (a short stop and restart is normal).
                need = min(23.9, 24 - hours_down + 3) if hours_down is not None else 23.9
                # A handover note can describe the shift before it, so the stop may sit in the
                # previous production day. Only a full day on both counts as a clash.
                prev = by_well_day.get((w, f.production_day - timedelta(days=1)))
                prev_full = prev is None or prev.row["uptime_hours"] >= need
                if r["uptime_hours"] < need or not prev_full:
                    continue                   # "down 2 hrs" and 22 hours reported: they agree
                if p.allocated and (no_lift or hours_down is not None):
                    out.append(Contradiction(
                        record_a=p.id, record_b=f.note_id, well_id=w, production_day=f.production_day,
                        a_says=f"{w} reported {r['uptime_hours']:.0f} hours (allocated)",
                        b_says=f"{w} down: \"{f.detail}\"", trust=f.note_id, distrust=p.id, rule=5,
                        reason="Reported hours at an allocated battery are bookkeeping" +
                               (f", and the measured tubing pressure ({r['tubing_psig']:.0f} psig against "
                                f"{r['line_psig']:.0f} line) agrees with the note." if no_lift else ", and the note gives the hours lost."),
                        found_by="code", verified=bool(no_lift)))
                elif p.measured and not short_in_data:
                    out.append(Contradiction(
                        record_a=f.note_id, record_b=p.id, well_id=w, production_day=f.production_day,
                        a_says=f"{w} down: \"{f.detail}\"", b_says=what,
                        trust=p.id, distrust=f.note_id, rule=1,
                        reason="A measured value beats a crew note: the meter shows the well ran a full day. "
                               "The note may name the wrong well.",
                        found_by="code", verified=True))
    seen, uniq = set(), []
    for c in out:                              # one per pair
        k = frozenset((c.record_a, c.record_b))
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return uniq


def decide(a: Rec, b: Rec) -> tuple[str | None, int | None]:
    """The trust rules applied by the code to two record types. None when the rules alone
    cannot decide (two notes on different days, a work order against an event)."""
    def rank(r):
        if r.kind == "production" and r.measured:
            return "measured"
        if r.kind == "test" and r.measured:
            return "test"
        if r.kind == "production" and r.allocated:
            return "allocated"
        return r.kind
    ra, rb = rank(a), rank(b)
    pair = {ra, rb}
    if "measured" in pair and "note" in pair:
        return (a.id if ra == "measured" else b.id), 1
    if "measured" in pair and "allocated" in pair:
        return (a.id if ra == "measured" else b.id), 2
    if "test" in pair and "allocated" in pair:
        return (a.id if ra == "test" else b.id), 3
    if "test" in pair and "note" in pair:
        return (a.id if ra == "test" else b.id), 1
    return None, None


# ---- the stage ---------------------------------------------------------------------------------

def run_contradictions(store: DataStore, intake: Intake, reality: RealityCheck, context: ContextPack,
                       notes: NoteReadingResult, evidence: EvidenceSet, client: LLMClient | None = None,
                       config: dict | None = None) -> ContradictionResult:
    cfg = config or load_config()
    client = client or LLMClient(cfg)
    prompt = load_prompt("contradiction_checker")
    text, recs, facts = build_case_file(store, intake, reality, context, notes)
    history = store.production(sorted({r.well for r in recs.values() if r.kind == "production"}),
                               start=intake.loss_start - timedelta(days=20))

    user = prompt.user(well=intake.well_id, well_name=intake.well_name, lift=intake.lift_type.replace("_", " "),
                       metering="metered" if intake.is_metered else "allocated", battery=intake.facility_id,
                       as_of=f"{store.as_of:%m/%d/%Y}", start=f"{intake.loss_start:%m/%d/%Y}",
                       end=f"{intake.loss_end:%m/%d/%Y}", **text)
    report, _ = client.structured(model=cfg["llm"]["contradiction_model"], system=prompt.system, user=user,
                                  schema=ContradictionReport, prompt_id=prompt.id, prompt_version=prompt.version)

    found = code_checks(recs, facts, intake, history, store.last_day)
    by_pair = {frozenset((c.record_a, c.record_b)): c for c in found}
    final: list[Contradiction] = []
    rejected: list[str] = []
    for p in report.contradictions:
        if p.record_a not in recs or p.record_b not in recs:
            missing = [x for x in (p.record_a, p.record_b) if x not in recs]
            rejected.append(f"{p.record_a} / {p.record_b}: {', '.join(missing)} not in the case file")
            continue
        if p.record_a == p.record_b:
            rejected.append(f"{p.record_a}: a record cannot contradict itself")
            continue
        a, b = recs[p.record_a], recs[p.record_b]
        if a.day and b.day and a.kind in ("production", "note") and b.kind in ("production", "note") and a.day != b.day:
            rejected.append(f"{p.record_a} / {p.record_b}: different production days ({a.day:%m/%d} and {b.day:%m/%d})")
            continue
        key = frozenset((p.record_a, p.record_b))
        if key in by_pair:                       # the code found it too: keep the code's checked version
            c = by_pair.pop(key)
            c.found_by = "both"
            if c.trust != p.trust:
                c.notes.append(f"The model trusted {p.trust}; under rule {c.rule} the code trusts {c.trust}.")
            final.append(c)
            continue
        trust, rule = decide(a, b)
        notes_ = []
        if trust is None:
            trust = p.trust if p.trust in (p.record_a, p.record_b) else p.record_b
            rule = p.rule
        elif trust != p.trust:
            notes_.append(f"The model trusted {p.trust}; under rule {rule} the code trusts {trust}.")
        notes_.append("The code could not test this claim in the data; treated as unconfirmed.")
        day = a.day or b.day or intake.loss_end
        final.append(Contradiction(record_a=p.record_a, record_b=p.record_b, well_id=p.well_id, production_day=day,
                                   a_says=p.a_says, b_says=p.b_says, trust=trust,
                                   distrust=p.record_b if trust == p.record_a else p.record_a,
                                   rule=rule, reason=p.reason, found_by="model", verified=False, notes=notes_))
    final.extend(by_pair.values())               # obvious pairs the model missed

    # A note a measurement has proven wrong cannot win against another note by being later
    # (rule 4). The note that agrees with the measurement wins instead.
    proven_wrong = {c.distrust for c in final if c.verified and recs.get(c.distrust) and recs[c.distrust].kind == "note"}
    proven_right = {c.trust for c in final if c.verified and recs.get(c.trust) and recs[c.trust].kind == "note"}
    for c in final:
        if c.verified or not (recs[c.record_a].kind == "note" and recs[c.record_b].kind == "note"):
            continue
        a, b = c.record_a, c.record_b
        winner = (b if a in proven_wrong else a if b in proven_wrong else
                  a if a in proven_right else b if b in proven_right else None)
        if winner and winner != c.trust:
            loser = b if winner == a else a
            c.notes.append(f"Rule {c.rule} picked {c.trust} as the later note, but a measured record contradicts "
                           f"{loser if loser in proven_wrong else c.trust} and agrees with {winner}, so {winner} is believed.")
            c.trust, c.distrust, c.rule = winner, loser, 1
        if winner:
            c.verified = True
            c.notes = [x for x in c.notes if "could not test" not in x]
    final.sort(key=lambda c: (c.production_day, c.record_a))

    # ---- effects on the evidence ----
    # A note can be wrong about one well and right about another ("12-5H" may name two pads),
    # so only a note shown wrong about the well under investigation, or about the whole
    # battery, sets aside evidence about that well.
    distrusted = {c.distrust for c in final if c.verified and c.well_id in (intake.well_id, intake.facility_id)}
    discounted = []
    for e in evidence.items:
        if e.source == "notes" and e.record_ids and all(r in distrusted for r in e.record_ids):
            e.set_aside = f"rests only on {', '.join(e.record_ids)}, which a measured record contradicts"
            discounted.append(f"{e.cause_id}: {e.says[:80]}")
    added, seen_wells = [], set()
    for c in final:
        if c.verified and c.rule == 5 and c.well_id != intake.well_id and (c.well_id, c.production_day) not in seen_wells:
            seen_wells.add((c.well_id, c.production_day))         # one item per hidden-downtime well-day
            added.append(Evidence(cause_id="allocation_error", supports=True, strength="strong", source="notes",
                                  says=f"{c.trust} says {c.well_id} was down on {c.production_day:%m/%d/%Y} while it reported "
                                       f"full hours ({c.distrust}), so its share of the battery's oil went to the wrong wells",
                                  record_ids=[c.trust, c.distrust]))
    calls = [x.__dict__ for x in client.calls if x.prompt_id == prompt.id]
    return ContradictionResult(contradictions=final, rejected=rejected, added_evidence=added,
                               discounted=discounted, calls=calls)
