"""Similar past cases: has the field seen a loss that looked like this one before?

Plain words: the database holds about 150 solved cases from 2024 and 2025, each with the
well type, lift, scope, shape, which phases dropped, how tubing and casing pressure moved,
what the crew noted, the confirmed cause, the fix and how long it took.

We describe today's loss the same way and score every past case on how much of that
description it shares:

    well type 0.10   lift 0.10   scope 0.15   shape 0.15   phases dropped 0.15
    tubing trend 0.10   casing trend 0.10   crew symptoms 0.15 (shared words)

Cases scoring at least 0.6 (config: similar_cases.min_similarity) are listed, best 3.

They are shown at the END of the brief, as "the field has seen this before, and it was...".
They never add points to any cause: a past case is a reminder, not evidence about this well.
"""

from __future__ import annotations

import re

import pandas as pd

from catalog import load_catalog
from investigator.config import load_config
from investigator.db import DataStore
from investigator.models import EvidenceSet, Intake, NoteReadingResult, Scoping, SimilarCase

WEIGHTS = {"well type": 0.10, "lift": 0.10, "scope": 0.15, "shape": 0.15, "phases dropped": 0.15,
           "tubing trend": 0.10, "casing trend": 0.10, "crew symptoms": 0.15}
STOP = {"on", "the", "a", "at", "and", "to", "of", "in", "for", "per", "is", "was", "it", "well", "wells", "down"}


def describe(intake: Intake, scoping: Scoping, evidence: EvidenceSet) -> dict:
    """Today's loss in the same terms the past cases use."""
    f = evidence.features
    oil, gas, water = f.get("oil_drop") or 0, f.get("gas_drop") or 0, f.get("water_drop") or 0
    if (f.get("water_cut_change") or 0) >= 0.025 and abs(f.get("liquid_drop") or 0) < 0.1:
        phases = "oil_up_water"
    elif gas > 0.1 and oil < 0.05:
        phases = "gas"
    elif oil > 0.1 and gas < oil / 2 and water < oil / 2:
        phases = "oil"
    elif intake.well_type == "gas" and gas > 0.05:
        phases = "gas"
    else:
        phases = "all"
    tub = f.get("tubing_change") or 0
    cas = f.get("casing_change_pct") or 0
    return {"well type": intake.well_type, "lift": intake.lift_type, "scope": scoping.scope, "shape": intake.shape,
            "phases dropped": phases,
            "tubing trend": "down" if tub < -10 else "up" if tub > 10 else "flat",
            "casing trend": "up" if cas > 0.03 else "down" if cas < -0.03 else "flat"}


def _words(texts) -> set[str]:
    out = set()
    for t in texts:
        out |= {w for w in re.findall(r"[a-z]+", str(t).lower()) if w not in STOP and len(w) > 1}
    return out


def find_similar(store: DataStore, intake: Intake, scoping: Scoping, evidence: EvidenceSet,
                 notes: NoteReadingResult, config: dict | None = None) -> list[SimilarCase]:
    cfg = (config or load_config())["similar_cases"]
    catalog = load_catalog()
    now = describe(intake, scoping, evidence)
    symptoms = _words(f.detail for f in notes.facts
                      if f.about_target and f.production_day >= intake.loss_start - pd.Timedelta(days=5)
                      and f.observation not in ("routine", "well_test"))
    rows = []
    for r in store.past_cases().to_dict(orient="records"):
        score, matched = 0.0, []
        for k, col in (("well type", "well_type"), ("lift", "lift_type"), ("scope", "scope"), ("shape", "shape"),
                       ("phases dropped", "phases_dropped"), ("tubing trend", "tubing_trend"),
                       ("casing trend", "casing_trend")):
            if str(r[col]) == str(now[k]):
                score += WEIGHTS[k]
                matched.append(k)
        past_words = _words(r["note_symptoms"])
        if symptoms and past_words:
            overlap = len(symptoms & past_words) / len(past_words)
            if overlap > 0:
                score += WEIGHTS["crew symptoms"] * min(1.0, overlap)
                matched.append("crew symptoms")
        rows.append((round(score, 2), r, matched))
    rows.sort(key=lambda x: (-x[0], str(x[1]["case_id"])))
    out = []
    for score, r, matched in rows[: cfg["top_k"]]:
        if score < cfg["min_similarity"]:
            break
        out.append(SimilarCase(case_id=r["case_id"], date=r["date"], well_id=r["well_id"], similarity=score,
                               matched_on=matched, cause_id=r["confirmed_cause_id"],
                               cause_name=catalog[r["confirmed_cause_id"]].name, fix=r["fix"],
                               days_to_resolve=int(r["days_to_resolve"])))
    return out
