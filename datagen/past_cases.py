"""Write the past_cases table: about 150 solved problems from 2024 to 2025.

Plain words: a real operator remembers how earlier problems turned out. This module
writes that history, so the brief can end with "this looked like PC-031, which was
an ESP failure fixed by replacing the pump".

Each past case is placed on a real well where its cause is physically possible
(hydrates only on gas wells, ESP failures only on ESP wells), dated after the well
started producing and before the 180-day test window, so no past case ever
overlaps a test scenario. Common causes appear more often than rare ones, as in
real life. Past cases are used for reference only and never change a diagnosis.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from catalog import load_catalog

HISTORY_START, HISTORY_END = date(2024, 1, 1), date(2025, 12, 31)

# How often each cause turned up in the operator's history (relative weights).
WEIGHTS = {
    "esp_failure": 18, "rod_pump_failure": 20, "gas_lift_problem": 8, "liquid_loading": 15,
    "water_breakthrough": 6, "scale": 12, "paraffin": 8, "sand_plugging": 6, "fast_decline": 4,
    "battery_trip": 8, "power_outage": 10, "line_constraint": 5, "hydrates_freeze": 8,
    "weather_access": 3, "curtailment": 3, "planned_shutdown": 6, "choke_change": 3,
    "offset_frac_shutin": 4, "stale_forecast": 5, "allocation_error": 3, "meter_fault": 4,
}

# What each cause looked like at the time, and how it was fixed.
# (phases_dropped, tubing_trend, casing_trend, symptom keywords, fixes, days to resolve)
PROFILES = {
    "esp_failure": ("all", "down", "up", ["wont restart", "OL trip", "faulted"],
                    ["Replaced ESP", "Replaced ESP and cable", "Replaced ESP motor"], (2, 5)),
    "rod_pump_failure": ("oil", "down", "up", ["parted rods", "pump not filling", "waiting on rig"],
                         ["Fished and replaced rods", "Replaced downhole pump"], (2, 7)),
    "gas_lift_problem": ("oil", "flat", "down", ["no inj gas", "erratic flow", "valve stuck"],
                         ["Restored injection gas", "Replaced gas lift valve"], (1, 4)),
    "liquid_loading": ("gas", "down", "up", ["well heading", "dying", "blew down"],
                       ["Swabbed well", "Installed plunger lift", "Added soap sticks"], (2, 10)),
    "water_breakthrough": ("oil_up_water", "flat", "flat", ["more wtr", "high water cut"],
                           ["Water shut-off job", "Resized pump for more water"], (10, 30)),
    "scale": ("all", "down", "flat", ["rate sliding", "tight at choke"],
              ["Acid job", "Scale inhibitor squeeze"], (3, 10)),
    "paraffin": ("oil", "down", "flat", ["wax at wellhead", "cold", "hard to pump"],
                 ["Hot oil treatment", "Wax cutting"], (1, 3)),
    "sand_plugging": ("all", "down", "flat", ["sand at choke", "pump stuck"],
                      ["Cleanout with coiled tubing", "Replaced choke"], (2, 6)),
    "fast_decline": ("all", "down", "down", ["rate low", "nothing found"],
                     ["Updated forecast", "No fix, natural decline"], (1, 3)),
    "battery_trip": ("all", "up", "up", ["comp down", "high line press", "batt tripped"],
                     ["Restarted compressor", "Repaired compressor valve"], (1, 2)),
    "power_outage": ("all", "down", "up", ["power out", "pumps down on feeder"],
                     ["Utility restored power, wells restarted"], (1, 2)),
    "line_constraint": ("all", "up", "up", ["high line press", "line restricted"],
                        ["Pigged gathering line", "Cleared separator restriction"], (1, 4)),
    "hydrates_freeze": ("gas", "up", "up", ["froze up", "methanol", "cold"],
                        ["Methanol injection, heat trace", "Thawed line, added methanol"], (1, 2)),
    "weather_access": ("all", "down", "flat", ["roads closed", "couldnt get to wells"],
                       ["Crews caught up after storm"], (2, 5)),
    "curtailment": ("gas", "up", "up", ["choked back for midstream", "pipeline limit"],
                    ["Buyer lifted curtailment"], (1, 4)),
    "planned_shutdown": ("all", "down", "up", ["planned work", "batt SI"],
                         ["Planned work completed"], (1, 3)),
    "choke_change": ("all", "up", "up", ["choked back per eng"],
                     ["Intentional, no fix needed"], (1, 1)),
    "offset_frac_shutin": ("all", "up", "up", ["SI for offset frac"],
                           ["Returned to production after frac"], (7, 21)),
    "stale_forecast": ("all", "flat", "flat", ["rate looks low", "test looks normal"],
                       ["Forecast updated"], (1, 2)),
    "allocation_error": ("all", "flat", "flat", ["neighbor down", "batt total low"],
                         ["Recorded downtime, reran allocation"], (1, 2)),
    "meter_fault": ("all", "flat", "flat", ["meter reading zero", "meter stuck"],
                    ["Repaired meter", "Replaced meter"], (1, 3)),
}


def _counts(total: int) -> dict[str, int]:
    """Split the total across causes by weight, with every cause at least once."""
    weights = pd.Series(WEIGHTS, dtype=float)
    raw = weights / weights.sum() * total
    counts = raw.round().astype(int).clip(lower=1)
    while counts.sum() > total:
        counts[counts.idxmax()] -= 1
    while counts.sum() < total:
        counts[(raw - counts).idxmax()] += 1
    return counts.to_dict()


def build_past_cases(wells: pd.DataFrame, seed: int, total: int = 150) -> pd.DataFrame:
    """Return the past_cases table, one row per solved case."""
    rng = np.random.default_rng(seed + 40)
    catalog = load_catalog()
    first_prod = pd.to_datetime(wells.set_index("well_id")["first_production_date"]).dt.date
    rows = []
    for cause_id, n in _counts(total).items():
        cause = catalog[cause_id]
        fits = wells[[cause.can_affect(t, l) for t, l in zip(wells["well_type"], wells["lift_type"])]]
        phases, tubing, casing, symptoms, fixes, (d_lo, d_hi) = PROFILES[cause_id]
        for _ in range(n):
            well = fits.iloc[int(rng.integers(0, len(fits)))]
            earliest = max(HISTORY_START, first_prod[well["well_id"]] + timedelta(days=30))
            span = (HISTORY_END - earliest).days
            when = earliest + timedelta(days=int(rng.integers(0, max(span, 1))))
            shape = cause.shape if cause.shape != "either" else str(rng.choice(["sudden", "gradual"]))
            picked = rng.choice(symptoms, size=min(2, len(symptoms)), replace=False)
            rows.append({
                "date": when,
                "well_id": well["well_id"],
                "well_type": well["well_type"],
                "lift_type": well["lift_type"],
                "scope": cause.scope,
                "shape": shape,
                "phases_dropped": phases,
                "tubing_trend": tubing,
                "casing_trend": casing,
                "note_symptoms": list(picked),
                "confirmed_cause_id": cause_id,
                "fix": str(rng.choice(fixes)),
                "days_to_resolve": int(rng.integers(d_lo, d_hi + 1)),
            })
    out = pd.DataFrame(rows).sort_values(["date", "well_id"]).reset_index(drop=True)
    out.insert(0, "case_id", [f"PC-{i:03d}" for i in range(1, len(out) + 1)])
    return out
