"""Run stages 1 to 4 for one well and print what each stage found.

Plain words: a quick way to look inside the investigator before the LLM stages exist.

    python -m investigator.run_stages --scenario SC-P07
    python -m investigator.run_stages --well W-112 --date 2026-03-15
    python -m investigator.run_stages --scenario SC-P31 --json      (full output as JSON)
    python -m investigator.run_stages --scenario SC-P07 --notes     (also stage 5: calls Claude)
    python -m investigator.run_stages --scenario SC-P07 --evidence  (stages 5 to 7)
    python -m investigator.run_stages --scenario SC-P07 --contradictions  (stages 5 to 8)
    python -m investigator.run_stages --scenario SC-P07 --score     (stages 5 to 10)
    python -m investigator.run_stages --scenario SC-P07 --brief     (all 12 stages: brief, checks, trace)

The later LangGraph pipeline replaces this, but the stage functions stay the same.
"""

from __future__ import annotations

import argparse
import json
from datetime import date

from investigator.config import ROOT, load_config
from investigator.context import run_context
from investigator.db import DataStore
from investigator.intake import run_intake
from investigator.reality_check import run_reality_check
from investigator.scoping import run_scoping


def run(well_id: str, as_of: date, split: str = "practice", notes: bool = False, evidence: bool = False,
        contradictions: bool = False, score: bool = False, client=None, checker=None) -> dict:
    cfg = load_config()
    store = DataStore(ROOT / cfg["data"][f"{split}_db"], as_of=as_of)
    try:
        intake = run_intake(store, well_id, cfg)
        reality = run_reality_check(store, intake, cfg)
        scoping = run_scoping(store, intake, reality, cfg)
        context = run_context(store, intake, scoping, cfg)
        out = {"intake": intake, "reality_check": reality, "scoping": scoping, "context": context}
        contradictions = contradictions or score
        evidence = evidence or contradictions
        if notes or evidence:
            from investigator.note_reading import run_note_reading
            out["note_reading"] = run_note_reading(store, intake, context, client=client, config=cfg)
        if evidence:
            from investigator.candidates import run_candidates
            from investigator.evidence import run_evidence
            out["candidates"] = run_candidates(intake, scoping)
            out["evidence"] = run_evidence(store, intake, reality, scoping, context, out["note_reading"], out["candidates"])
        if contradictions:
            from investigator.contradictions import run_contradictions
            out["contradictions"] = run_contradictions(store, intake, reality, context, out["note_reading"],
                                                       out["evidence"], client=checker, config=cfg)
        if score:
            from investigator.confidence import run_confidence
            from investigator.scoring import run_scoring
            out["scores"] = run_scoring(store, intake, reality, scoping, context, out["candidates"], out["evidence"],
                                        out["contradictions"], cfg)
            out["confidence"] = run_confidence(out["scores"], out["evidence"], out["candidates"],
                                               out["contradictions"], cfg)
    finally:
        store.close()
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", help="a scenario ID from the answer key, e.g. SC-P07")
    ap.add_argument("--well", help="well ID, e.g. W-112")
    ap.add_argument("--date", help="investigation morning, MM/DD/YYYY or YYYY-MM-DD")
    ap.add_argument("--split", default="practice", choices=["practice", "heldout"])
    ap.add_argument("--json", action="store_true", help="print the full stage outputs as JSON")
    ap.add_argument("--notes", action="store_true", help="also run stage 5 note reading (needs the API key)")
    ap.add_argument("--evidence", action="store_true", help="also run stages 5 to 7 (needs the API key)")
    ap.add_argument("--contradictions", action="store_true", help="also run stages 5 to 8 (needs the API key)")
    ap.add_argument("--score", action="store_true", help="also run stages 5 to 10 (needs the API key)")
    ap.add_argument("--brief", action="store_true", help="run all 12 stages and save the brief and trace")
    a = ap.parse_args()

    if a.scenario:
        key = json.loads((ROOT / "ground_truth" / f"{a.split}.json").read_text())
        sc = next(s for s in key if s["scenario_id"] == a.scenario)
        well, as_of = sc["target_well_id"], date.fromisoformat(sc["investigation_date"])
    else:
        well = a.well
        d = a.date
        as_of = date.fromisoformat(d) if "-" in d else date(int(d[6:]), int(d[:2]), int(d[3:5]))
    from investigator.llm.client import LLMError
    if a.brief:
        from investigator.pipeline import investigate
        try:
            out = investigate(well, as_of, a.split)
        except LLMError as e:
            raise SystemExit(f"Could not run: {e}")
        v = out["validation"]
        print(out["brief"].markdown)
        print(f"\n---\nStage 12  Validation: {'passed' if v.passed else 'problems found'} "
              f"({v.checked_ids} record IDs, {v.checked_numbers} numbers checked)")
        for x in v.fixed:
            print(f"  fixed: {x}")
        for x in v.problems:
            print(f"  problem: {x}")
        calls = out["llm_calls"]
        print(f"  Model calls: {len(calls)} ({sum(1 for c in calls if c['from_cache'])} from cache), "
              f"{out['run']['seconds']} s")
        print(f"  Path: {' > '.join(out['path'])}")
        print(f"  Brief: {out['brief_path']}\n  Trace: {out['trace_path']}")
        return
    try:
        out = run(well, as_of, a.split, notes=a.notes, evidence=a.evidence, contradictions=a.contradictions,
                  score=a.score)
    except LLMError as e:
        raise SystemExit(f"Stage 5 could not run: {e}")

    if a.json:
        print(json.dumps({k: v.model_dump(mode="json") for k, v in out.items()}, indent=2))
        return
    i, r, s, c = out["intake"], out["reality_check"], out["scoping"], out["context"]
    print(f"\n{i.well_id} ({i.well_name}, {i.lift_type} {i.well_type} well at {i.facility_id}), "
          f"investigated the morning of {as_of:%m/%d/%Y}")
    print("\nStage 1  Intake")
    print(f"  Loss started {i.loss_start:%m/%d/%Y}, {i.days} day(s), {i.shape}. "
          f"Lost {i.lost_boe:,.0f} boe ({i.gap_pct:.0%} of forecast). Last day {i.flag_day_gap:.0%} short ({i.flag_label}).")
    for ph, v in i.phases.items():
        unit = "Mcf" if ph == "gas" else "bbl"
        print(f"    {ph:5} forecast {v.forecast:9,.1f} {unit}  actual {v.actual:9,.1f}  lost {v.lost:8,.1f}")
    p = lambda x: "n/a" if x is None else f"{x:.0f}"
    print(f"  Hours lost {i.uptime_lost_hours:.0f}. Tubing {p(i.tubing_psig.before)} -> {p(i.tubing_psig.during)} psig. "
          f"Casing {p(i.casing_psig.before)} -> {p(i.casing_psig.during)} psig. Choke changes {len(i.choke_changes)}.")
    print("\nStage 2  Reality check")
    if r.forecast:
        print(f"  Forecast {r.forecast.version} ({r.forecast.method}), made {r.forecast.created_date:%m/%d/%Y}, {r.forecast.age_days} days old")
    for f in r.findings:
        print(f"  [{f.strength}] {f.kind}: {f.says}  {', '.join(f.record_ids[:4])}")
    print(f"  -> {r.summary}")
    print("\nStage 3  Scoping")
    for g in s.groups:
        print(f"  {g.group_type:14} {g.group_id:9} {g.dropped:3}/{g.pool_size:<3} dropped ({g.share:.0%}) "
              f"{'SHARED' if g.shared else ''} {' '.join(g.event_ids)}")
    print(f"  -> scope {s.scope} {s.scope_id}, route {s.route}. {s.summary}")
    print("\nStage 4  Context")
    print(f"  {c.window_start:%m/%d/%Y} to {c.window_end:%m/%d/%Y}, batteries {', '.join(c.facility_ids)}: "
          f"{len(c.notes)} notes, {len(c.work_orders)} work orders, {len(c.events)} events, "
          f"{len(c.well_tests)} tests, {len(c.neighbours)} neighbours, {len(c.record_ids)} record IDs\n")
    if "note_reading" in out:
        n = out["note_reading"]
        hits = sum(1 for c in n.calls if c["from_cache"])
        print(f"Stage 5  Note reading  ({n.notes_read} notes, {len(n.facts)} facts, "
              f"{len(n.calls)} call(s), {hits} from cache)")
        for f in n.facts:
            if f.about_target or f.subject != "well":
                flag = "" if f.well_match == "certain" else f" [{f.well_match}]"
                print(f"  {f.timestamp}  {f.note_id:7} day {f.production_day:%m/%d}  {f.observation:18} "
                      f"{f.status_after:8} {f.detail}{flag}")
        for d in n.dropped:
            print(f"  dropped: {d}")
        for m in n.missed_mentions:
            print(f"  missed: {m}")
        print()
    if "evidence" in out:
        cands, ev = out["candidates"], out["evidence"]
        print(f"Stage 6  Candidates  ({len(cands.candidates)} possible, {len(cands.ruled_out)} ruled out)")
        for x in cands.ruled_out:
            print(f"  out: {x.cause_id:20} {x.why}")
        print("\nStage 7  Evidence  (+ for, - against; points shown only as a preview of stage 9)")
        pts = {"strong": 3, "moderate": 2, "weak": 1}
        tally = {}
        for e in ev.items:
            tally[e.cause_id] = tally.get(e.cause_id, 0) + (pts[e.strength] if e.supports else -pts[e.strength])
        for cause, total in sorted(tally.items(), key=lambda kv: -kv[1]):
            if total <= 0 and not any(e.supports for e in ev.items if e.cause_id == cause):
                continue
            print(f"  {cause}  (net {total:+d})")
            for e in ev.items:
                if e.cause_id == cause:
                    print(f"    {'+' if e.supports else '-'} {e.strength:8} {e.source:11} {e.says}"
                          f"{'  [' + ', '.join(e.record_ids[:4]) + ']' if e.record_ids else ''}")
        print()
    if "contradictions" in out:
        cr = out["contradictions"]
        hits = sum(1 for c in cr.calls if c["from_cache"])
        print(f"Stage 8  Contradictions  ({len(cr.contradictions)} found, {len(cr.rejected)} rejected, "
              f"{len(cr.calls)} call(s), {hits} from cache)")
        for c in cr.contradictions:
            print(f"  {c.production_day:%m/%d}  {c.record_a} vs {c.record_b}  ({c.well_id}, found by {c.found_by}, "
                  f"{'verified' if c.verified else 'unconfirmed'})")
            print(f"     A: {c.a_says}")
            print(f"     B: {c.b_says}")
            print(f"     -> believe {c.trust} (rule {c.rule}). {c.reason}")
            for x in c.notes:
                print(f"     note: {x}")
        for x in cr.rejected:
            print(f"  rejected: {x}")
        for e in cr.added_evidence:
            print(f"  adds evidence: + {e.strength} {e.cause_id}: {e.says}")
        for x in cr.discounted:
            print(f"  set aside: {x}")
        print()
    if "scores" in out:
        sc, cf = out["scores"], out["confidence"]
        print("Stage 9  Score and loss split")
        for x in sc.causes:
            if x.score >= 1 or x.kept:
                share = f"  -> {x.share:.0%} of the loss ({x.lost_boe:,.0f} boe): {x.split_basis}" if x.cause_id in sc.kept else ""
                print(f"  {x.explanation}{share}")
        print(f"  -> {sc.summary}  Real loss: {sc.real_loss}.\n")
        print(f"Stage 10  Confidence: {cf.level}")
        for c in cf.checks:
            print(f"  [{'x' if c.passed else ' '}] {c.name}: {c.says}")
        print(f"  -> {cf.why}")
        for r in cf.what_would_raise_it:
            print(f"  To raise it: {r}")
        print()


if __name__ == "__main__":
    main()
