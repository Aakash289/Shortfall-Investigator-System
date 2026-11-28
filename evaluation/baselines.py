"""Three simple baselines, to show what the investigator adds.

Plain words: a result means little without something to compare it with. Each baseline is
a shortcut an engineer might take on a busy morning, using only what is cheap to look at:

  most_common     always guess the cause seen most often in the past cases (ESP failure)
  rule_of_thumb   guess from the lift type and the shape of the loss only:
                  ESP and sudden -> ESP failure, rod pump -> rod pump failure,
                  gas lift -> gas lift problem, gas well -> liquid loading,
                  a gradual slide -> scale, anything else sudden -> sand plugging
  nearest_case    the cause of the most similar past case, matched on the production
                  pattern alone (no notes, no records, no contradictions)

None of them can say a loss is only on paper, or that a group dropped together: they
always answer "real" and "this well". That is exactly the gap the investigator fills.
"""

from __future__ import annotations

from investigator.db import DataStore
from investigator.past_cases import describe, WEIGHTS


def most_common(store: DataStore) -> str:
    pc = store.past_cases()
    counts = pc["confirmed_cause_id"].value_counts()
    top = counts[counts == counts.max()].index
    return sorted(top)[0]


def rule_of_thumb(intake) -> str:
    if intake.well_type == "gas":
        return "liquid_loading"
    if intake.lift_type == "rod_pump":
        return "rod_pump_failure"
    if intake.lift_type == "gas_lift":
        return "gas_lift_problem"
    if intake.shape == "gradual":
        return "scale"
    if intake.lift_type == "esp":
        return "esp_failure"
    return "sand_plugging"


def nearest_case(store: DataStore, intake, scoping, evidence) -> str | None:
    now = describe(intake, scoping, evidence)
    best, best_score = None, -1.0
    for r in store.past_cases().to_dict(orient="records"):
        score = sum(WEIGHTS[k] for k, col in (("well type", "well_type"), ("lift", "lift_type"), ("scope", "scope"),
                                              ("shape", "shape"), ("phases dropped", "phases_dropped"),
                                              ("tubing trend", "tubing_trend"), ("casing trend", "casing_trend"))
                    if str(r[col]) == str(now[k]))
        if score > best_score:
            best, best_score = r["confirmed_cause_id"], score
    return best


def score_baselines(key: dict, out: dict, store: DataStore, common: str) -> dict:
    truth = {c["cause_id"]: c["share_of_loss"] for c in key["causes"]}
    main = max(truth, key=truth.get)
    real = key["is_real_loss"] is True
    well_scope = key["expected_scope"] == "well"
    guesses = {"most_common": common, "rule_of_thumb": rule_of_thumb(out["intake"]),
               "nearest_case": nearest_case(store, out["intake"], out["scoping"], out["evidence"])}
    return {name: {"main_cause": g == main, "real_or_paper": real, "scope": well_scope, "guess": g}
            for name, g in guesses.items()}
