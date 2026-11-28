"""Stage 10: confidence. How sure is the answer, and why?

Plain words: confidence is not a feeling and not the LLM's opinion. It is a checklist,
run by code, on the leading cause:

  1. Strong score        the leading cause scores at least 8 points (config: confidence.high_threshold)
  2. Two kinds of source  at least 2 kinds of source back it (a note AND a pressure, say),
                          so one bad record cannot carry the answer alone
  3. Timing fits          the loss has the shape the cause usually has, and no event it
                          relies on had ended while the well is still short
  4. No open contradiction  nothing it rests on was set aside by stage 8, and no unconfirmed
                          clash touches its records
  The leading cause is the one explaining the largest share of the loss.

  5. Clear lead           no other cause competing for the same part of the loss is within
                          2 points of it (a power outage and an ESP failure explain different
                          parts, so they do not compete; scale and paraffin do)
  6. Loss accounted for   no more than 25% of the loss is unexplained (config: brief.unexplained_flag)

All pass: High. One fails: Medium. Two or more fail, or no cause was kept: Low.
Every check says in a sentence why it passed or failed, and every failed check says what
would raise the confidence, so an engineer knows what to go and look at.
"""

from __future__ import annotations

from investigator.config import load_config
from investigator.models import (Candidates, Check, Confidence, ContradictionResult, EvidenceSet, ScoreResult)
from investigator.scoring import MEASURED

RAISE = {
    "Strong score": "Confirm it at the well: a well test, a downhole check, or a sample (scale, wax, sand) would make the answer firm.",
    "Two kinds of source": "A second kind of record that agrees, such as a well test, a pressure reading or a note.",
    "Timing fits": "Check whether the cause really started when the loss did, for example from the crew or the event log.",
    "No open contradiction": "Ask the crew which record is right, so the disagreement can be settled.",
    "Clear lead": "Something that tells the close causes apart, such as a downhole check, a wax or scale sample, or a well test.",
    "Loss accounted for": "Look for a second problem: part of the loss is not explained by any cause found.",
}


FIELD_CHECK = {
    "esp_failure": "an electrical test on the ESP motor and cable, or pulling the pump",
    "rod_pump_failure": "a dynamometer card and fluid level shot, or pulling the rods",
    "gas_lift_problem": "checking the injection gas rate and pressure, and the gas lift valves",
    "liquid_loading": "a fluid level shot, or unloading the well and watching it recover",
    "water_breakthrough": "a well test with a water cut sample",
    "scale": "a scale sample or a trial acid treatment",
    "paraffin": "a wax sample or a hot oil run",
    "sand_plugging": "checking the choke and flowline for sand, and a cleanout",
    "fast_decline": "a new well test and a refit of the decline curve",
    "battery_trip": "the compressor and battery alarm logs",
    "power_outage": "the utility's outage report for the feeder",
    "line_constraint": "a gathering line pressure survey",
    "hydrates_freeze": "checking for freezing at the wellhead and the methanol injection",
    "weather_access": "confirming with the crew which wells they could not reach",
    "curtailment": "the gas buyer's cutback notice",
    "planned_shutdown": "the shutdown permit and when it really started and ended",
    "choke_change": "confirming the choke setting at the wellhead",
    "offset_frac_shutin": "confirming the shut-in with the completions team",
    "stale_forecast": "a new well test and a refit of the forecast",
    "allocation_error": "a well test on the wells at the battery, and the downtime records",
    "meter_fault": "a meter check or calibration",
}


def run_confidence(scores: ScoreResult, evidence: EvidenceSet, candidates: Candidates,
                   contradictions: ContradictionResult | None = None, config: dict | None = None) -> Confidence:
    cfg = config or load_config()
    high_at = cfg["confidence"]["high_threshold"]
    min_sources = cfg["confidence"]["min_source_types"]
    flag = cfg["brief"]["unexplained_flag"]

    order = {c: i for i, c in enumerate(scores.kept)}
    main = sorted([s for s in scores.causes if s.cause_id in scores.kept], key=lambda s: order[s.cause_id])
    if not main:
        checks = [Check(name="Strong score", passed=False,
                        says=f"No cause reached the keep threshold, so there is no leading cause.")]
        lead = f" The best lead is {scores.best_lead.replace('_', ' ')}, which needs checking." if scores.best_lead else ""
        return Confidence(level="Low", checks=checks,
                          why="Low: no cause has enough evidence yet. The loss is reported as unexplained." + lead,
                          what_would_raise_it=[RAISE["Strong score"]])
    top = main[0]
    items = [e for e in evidence.items if e.cause_id == top.cause_id] + \
            ([e for e in contradictions.added_evidence if e.cause_id == top.cause_id] if contradictions else [])
    cand = next((c for c in candidates.candidates if c.cause_id == top.cause_id), None)
    checks = []

    checks.append(Check(name="Strong score", passed=top.score >= high_at,
                        says=f"{top.name} scores {top.score} points ({'at or above' if top.score >= high_at else 'below'} {high_at})."))

    n = len(top.sources)
    checks.append(Check(name="Two kinds of source", passed=n >= min_sources,
                        says=f"It is backed by {n} kind{'s' if n != 1 else ''} of source"
                             f"{': ' + ', '.join(top.sources) if top.sources else ''}."))

    ended = [e for e in items if not e.supports and "ended" in e.says and e.source == "events"]
    shape_ok = cand is None or cand.shape_fits is not False
    checks.append(Check(name="Timing fits", passed=shape_ok and not ended,
                        says=("The loss has the shape this cause usually has" if shape_ok else
                              "The loss does not have the shape this cause usually has") +
                             (", but an event it relies on ended while the well is still short." if ended else ".")))

    cited = {r for e in items if e.supports for r in e.record_ids}
    set_aside = [e for e in items if e.set_aside]
    open_ = [c for c in (contradictions.contradictions if contradictions else [])
             if not c.verified and ({c.record_a, c.record_b} & cited)]
    ok = not set_aside and not open_
    checks.append(Check(name="No open contradiction", passed=ok,
                        says="Nothing it rests on is disputed." if ok else
                        "Some of its evidence is disputed: " + "; ".join(
                            [f"{c.record_a} against {c.record_b} is not settled" for c in open_] +
                            [f"{e.record_ids} set aside" for e in set_aside]) + "."))

    # Competitors: other main causes that take their share from the same leftover part.
    same_kind = [s for s in main[1:] if (s.cause_id in MEASURED) == (top.cause_id in MEASURED)]
    close = [s for s in same_kind if top.score - s.score <= 2]
    runner = next((s for s in scores.causes if s.cause_id != top.cause_id and s.cause_id not in scores.kept), None)
    close += [runner] if runner and runner.score >= 1 and top.score - runner.score <= 2 and \
        (runner.cause_id in MEASURED) == (top.cause_id in MEASURED) else []
    checks.append(Check(name="Clear lead", passed=not close,
                        says=f"No competing cause is within 2 points." if not close else
                        "Close behind: " + ", ".join(f"{s.name} ({s.score})" for s in close) + "."))

    un = scores.unexplained_share
    checks.append(Check(name="Loss accounted for", passed=un <= flag,
                        says=f"{1 - un:.0%} of the loss is explained by the causes found" +
                             (f"; {un:.0%} is not." if un > 0.005 else ".")))

    failed = [c for c in checks if not c.passed]
    check = FIELD_CHECK.get(top.cause_id)
    raise_it = dict(RAISE)
    if check:
        raise_it["Strong score"] = f"Confirm {top.name.lower()} at the well: {check}."
    level = "High" if not failed else "Medium" if len(failed) == 1 else "Low"
    if not failed:
        why = (f"High: {top.name} scores {top.score} from {n} kinds of source, the timing fits, nothing it rests "
               f"on is disputed, nothing else is close, and the causes found explain the loss.")
    else:
        why = f"{level}: " + " ".join(c.says for c in failed)
        good = [c.name.lower() for c in checks if c.passed]
        if good:
            why += f" Passed: {', '.join(good)}."
    return Confidence(level=level, checks=checks, why=why, what_would_raise_it=[raise_it[c.name] for c in failed])
