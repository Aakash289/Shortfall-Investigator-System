"""Build the synthetic world: fields, batteries, feeders, gathering lines and 300 wells.

Plain words: this module lays out the oilfield before any production happens.
It decides which wells exist, what kind they are (oil or gas, which pump),
and which shared equipment each one hangs off (battery, power feeder,
gathering line, weather area). Shared causes later hit exactly these groups,
which is how scoping can tell a power outage from a battery trip.

Everything is driven by one seed, so the same seed always gives the same world.
A few "anchor" wells (W-112, W-087, W-140, W-143, W-221) are pinned to fixed
names and locations because the docs, demo and example scenarios refer to them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

WELLS_PER_BATTERY = 25


@dataclass(frozen=True)
class FieldSpec:
    """Static description of one field, from the Phase 3 design (section 3)."""

    name: str
    area: str
    county_code: str
    batteries: tuple[str, ...]
    feeders: tuple[str, ...]
    gathering_lines: tuple[str, str]  # first two batteries use [0], last two use [1]
    is_metered: bool                  # False = volumes are allocated (Red Mesa)
    lift_mix: dict[tuple[str, str], int]  # (well_type, lift_type) -> number of wells
    leases: tuple[str, ...]


FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec(
        name="Cedar Creek", area="NORTH", county_code="301",
        batteries=("CTB-01", "CTB-02", "CTB-03", "CTB-04"),
        feeders=("F-6", "F-7", "F-8"),
        gathering_lines=("GL-01", "GL-02"),
        is_metered=True,
        lift_mix={("oil", "esp"): 50, ("oil", "rod_pump"): 20, ("oil", "gas_lift"): 10,
                  ("gas", "natural_flow"): 16, ("gas", "gas_lift"): 4},
        leases=("Cedar Creek", "Hackberry", "Mustang Draw", "Coyote", "Pecan Flat",
                "Juniper", "Lone Oak", "Sandhill", "Bluestem", "Caprock"),
    ),
    FieldSpec(
        name="Red Mesa", area="CENTRAL", county_code="389",
        batteries=("CTB-05", "CTB-06", "CTB-07", "CTB-08"),
        feeders=("F-3", "F-4", "F-5"),
        gathering_lines=("GL-03", "GL-04"),
        is_metered=False,
        lift_mix={("oil", "esp"): 10, ("oil", "rod_pump"): 40, ("oil", "gas_lift"): 10,
                  ("gas", "natural_flow"): 34, ("gas", "gas_lift"): 6},
        leases=("Red Mesa", "Saltgrass", "Thornton", "Big Wells", "Comanche",
                "Antelope", "Windmill", "Copper Ridge", "Larkspur", "Tascosa"),
    ),
    FieldSpec(
        name="Dry Fork", area="SOUTH", county_code="475",
        batteries=("CTB-09", "CTB-10", "CTB-11", "CTB-12"),
        feeders=("F-1", "F-2"),
        gathering_lines=("GL-05", "GL-06"),
        is_metered=True,
        lift_mix={("oil", "esp"): 10, ("oil", "rod_pump"): 15, ("oil", "gas_lift"): 15,
                  ("gas", "natural_flow"): 50, ("gas", "gas_lift"): 10},
        leases=("Dry Fork", "Horsehead", "Quail Run", "Ridgeway", "Cottonwood",
                "Mesquite", "Rattlesnake", "Prairie Dog", "Stockton", "Bitter Lake"),
    ),
)


@dataclass(frozen=True)
class Anchor:
    """A well pinned to a fixed identity because the docs and demo use it."""

    well_id: str
    well_name: str
    api_number: str
    field: str
    battery: str
    feeder: str | None
    well_type: str
    lift_type: str
    first_production: str


ANCHORS: tuple[Anchor, ...] = (
    Anchor("W-112", "Cedar Creek 12-1H", "42-301-31234", "Cedar Creek", "CTB-04", "F-7",
           "oil", "esp", "2024-06-18"),
    Anchor("W-087", "Dry Fork 4-2H", "42-475-30887", "Dry Fork", "CTB-10", "F-1",
           "oil", "esp", "2024-02-03"),
    Anchor("W-140", "Red Mesa 7-2H", "42-389-31140", "Red Mesa", "CTB-06", "F-4",
           "oil", "rod_pump", "2023-09-11"),
    Anchor("W-143", "Red Mesa 7-5H", "42-389-31143", "Red Mesa", "CTB-06", None,
           "oil", "rod_pump", "2023-10-02"),
    Anchor("W-221", "Dry Fork 9-1H", "42-475-31221", "Dry Fork", "CTB-11", "F-2",
           "gas", "natural_flow", "2025-04-22"),
)

FIRST_PRODUCTION_START = date(2023, 3, 1)
FIRST_PRODUCTION_END = date(2025, 10, 31)


def _build_slots(rng: np.random.Generator) -> pd.DataFrame:
    """Lay out 300 well positions with their field, battery, feeder, line, type and lift."""
    rows = []
    for spec in FIELDS:
        # Shuffle this field's well types and lifts, then deal them into battery slots.
        kinds = [k for k, n in spec.lift_mix.items() for _ in range(n)]
        order = rng.permutation(len(kinds))
        kinds = [kinds[i] for i in order]
        for b_idx, battery in enumerate(spec.batteries):
            line = spec.gathering_lines[0] if b_idx < 2 else spec.gathering_lines[1]
            for k in range(WELLS_PER_BATTERY):
                well_type, lift_type = kinds[b_idx * WELLS_PER_BATTERY + k]
                # Each battery spans two feeders and each feeder spans several
                # batteries, so a power outage and a battery trip hit different groups.
                feeder = spec.feeders[(b_idx + k % 2) % len(spec.feeders)]
                rows.append({
                    "field_id": spec.name, "area": spec.area, "county_code": spec.county_code,
                    "facility_id": battery, "power_feeder_id": feeder,
                    "gathering_line_id": line, "well_type": well_type,
                    "lift_type": lift_type, "is_metered": spec.is_metered,
                })
    return pd.DataFrame(rows)


def _place_anchor(slots: pd.DataFrame, anchor: Anchor, taken: set[int]) -> int:
    """Find a slot for an anchor well, swapping well types inside its field if needed.

    Swapping within the same field keeps the field's lift mix unchanged.
    Returns the slot index used.
    """
    in_place = (slots["facility_id"] == anchor.battery) & ~slots.index.isin(taken)
    if anchor.feeder:
        in_place &= slots["power_feeder_id"] == anchor.feeder
    candidates = slots.index[in_place]
    if len(candidates) == 0:
        raise ValueError(f"No free slot on {anchor.battery}/{anchor.feeder} for {anchor.well_id}")

    exact = [i for i in candidates
             if slots.at[i, "well_type"] == anchor.well_type
             and slots.at[i, "lift_type"] == anchor.lift_type]
    if exact:
        return exact[0]

    # No slot with the right type here: swap types with a matching slot elsewhere in the field.
    target = candidates[0]
    donors = slots.index[(slots["field_id"] == anchor.field)
                         & (slots["well_type"] == anchor.well_type)
                         & (slots["lift_type"] == anchor.lift_type)
                         & ~slots.index.isin(taken)
                         & (slots.index != target)]
    if len(donors) == 0:
        raise ValueError(f"No {anchor.well_type}/{anchor.lift_type} well in {anchor.field} to swap")
    donor = donors[0]
    cols = ["well_type", "lift_type"]
    slots.loc[[target, donor], cols] = slots.loc[[donor, target], cols].to_numpy()
    return target


def _random_first_production(rng: np.random.Generator) -> str:
    span = (FIRST_PRODUCTION_END - FIRST_PRODUCTION_START).days
    return (FIRST_PRODUCTION_START + timedelta(days=int(rng.integers(0, span + 1)))).isoformat()


def build_world(seed: int = 7) -> pd.DataFrame:
    """Return the wells table: one row per well, columns as in the data dictionary."""
    rng = np.random.default_rng(seed)
    slots = _build_slots(rng)

    # 1. Pin the anchor wells to their slots.
    taken: set[int] = set()
    assigned: dict[int, Anchor] = {}
    for anchor in ANCHORS:
        idx = _place_anchor(slots, anchor, taken)
        taken.add(idx)
        assigned[idx] = anchor

    # 2. Give every other slot a random, unused well ID, so IDs do not follow battery order.
    anchor_ids = {a.well_id for a in ANCHORS}
    free_ids = [f"W-{n:03d}" for n in range(1, 301) if f"W-{n:03d}" not in anchor_ids]
    free_ids = [free_ids[i] for i in rng.permutation(len(free_ids))]
    free_slots = [i for i in slots.index if i not in assigned]

    used_names = {a.well_name for a in ANCHORS}
    used_api = {a.api_number for a in ANCHORS}
    spec_by_field = {s.name: s for s in FIELDS}
    rows = []

    for idx in slots.index:
        slot = slots.loc[idx]
        if idx in assigned:
            a = assigned[idx]
            well_id, name, api, first_prod = a.well_id, a.well_name, a.api_number, a.first_production
        else:
            well_id = free_ids[free_slots.index(idx)]
            spec = spec_by_field[slot["field_id"]]
            # US style name: lease, section number, well number, H for horizontal.
            while True:
                lease = spec.leases[int(rng.integers(0, len(spec.leases)))]
                name = f"{lease} {int(rng.integers(1, 37))}-{int(rng.integers(1, 9))}H"
                if name not in used_names:
                    break
            while True:
                api = f"42-{slot['county_code']}-{int(rng.integers(30000, 32000))}"
                if api not in used_api:
                    break
            first_prod = _random_first_production(rng)
        used_names.add(name)
        used_api.add(api)
        rows.append({
            "well_id": well_id,
            "well_name": name,
            "api_number": api,
            "field_id": slot["field_id"],
            "facility_id": slot["facility_id"],
            "power_feeder_id": slot["power_feeder_id"],
            "gathering_line_id": slot["gathering_line_id"],
            "area": slot["area"],
            "well_type": slot["well_type"],
            "lift_type": slot["lift_type"],
            "is_metered": bool(slot["is_metered"]),
            "first_production_date": first_prod,
        })

    wells = pd.DataFrame(rows).sort_values("well_id").reset_index(drop=True)
    wells["first_production_date"] = pd.to_datetime(wells["first_production_date"]).dt.date
    return wells


def build_facilities() -> pd.DataFrame:
    """Return one row per battery with its field, area, gathering line and metering."""
    rows = []
    for spec in FIELDS:
        for b_idx, battery in enumerate(spec.batteries):
            rows.append({
                "facility_id": battery,
                "field_id": spec.name,
                "area": spec.area,
                "gathering_line_id": spec.gathering_lines[0] if b_idx < 2 else spec.gathering_lines[1],
                "is_metered": spec.is_metered,
            })
    return pd.DataFrame(rows)
