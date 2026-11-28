"""Stage 3: scoping. Is this one well's problem, or did a whole group drop together?

Plain words: a well belongs to several groups at once:

  feeder          the power line feeding its pump (only electric wells: ESP and rod pump)
  battery         the facility its production flows to
  gathering_line  the pipe carrying gas and fluid away
  area / field    the whole field (for a gas well, its gas-well neighbours, since a
                  pipeline cut or a hard freeze hits gas wells)

For each group we look at every member around the day the loss started (one day either
side) and ask: did it drop more than 10% below its own normal level? If at least half the
group dropped together, the cause is shared. A calendar event aimed at the group (a feeder
outage, a storm on the area) also counts when at least 3 wells in it dropped hard, because
a storm may only close the roads to a handful of wells.

If several groups qualify, the highest share wins (within 10 points counts as a tie),
then one with an event aimed at it, then the bigger group (a pipeline cut drops every
battery in the field, and the field is the true scope).

Finally: is the flagged well WORSE than its group (by more than 25 points of gap), or
was it already more than 10% short in the 3 days before the group dropped? Its neighbours lost 40% for a few
hours of outage and came back; it lost 100% and stayed down. Then the shared event is
part of the story, but the well has its own problem too, so the route stays single-well
and the shared event becomes one of the candidate causes.

One more battery-level case comes from stage 2: if a neighbour stopped but still reported
24 hours, the problem sits in the battery's allocation, so the scope is the battery even
though each neighbour only moved a few percent.
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from investigator.config import load_config
from investigator.db import DataStore
from investigator.detector import gap_table
from investigator.models import GroupCheck, Intake, RealityCheck, Scoping

DROP = 0.10              # a member "dropped" if it fell this far below its own normal gap
HARD_DROP = 0.5          # for event-backed groups, a drop this big (a storm closes roads: wells stop)
EVENT_MIN_WELLS = 3
ELECTRIC = ("esp", "rod_pump")
EVENT_SCOPE = {"feeder": "feeder", "facility": "battery", "gathering_line": "gathering_line",
               "area": "area", "field": "field"}


def _pools(intake: Intake, wells: pd.DataFrame) -> list[tuple[str, str, str, pd.Series]]:
    """(group_type, group_id, plain description, member mask) for the groups this well is in."""
    w = wells
    out = []
    if intake.lift_type in ELECTRIC:
        out.append(("feeder", intake.power_feeder_id, f"electric wells on {intake.power_feeder_id}",
                    (w["power_feeder_id"] == intake.power_feeder_id) & w["lift_type"].isin(ELECTRIC)))
    out.append(("battery", intake.facility_id, f"all wells at {intake.facility_id}",
                w["facility_id"] == intake.facility_id))
    out.append(("gathering_line", intake.gathering_line_id, f"all wells on {intake.gathering_line_id}",
                w["gathering_line_id"] == intake.gathering_line_id))
    if intake.well_type == "gas":
        out.append(("field", intake.field_id, f"gas wells in {intake.field_id}",
                    (w["field_id"] == intake.field_id) & (w["well_type"] == "gas")))
    else:
        out.append(("field", intake.field_id, f"all wells in {intake.field_id}", w["field_id"] == intake.field_id))
    return out


def drop_table(store: DataStore, well_ids: list[str], loss_start, last_day) -> pd.DataFrame:
    """Each well's gap minus its own normal gap (median of the 14 days before), per day."""
    start = loss_start - timedelta(days=16)
    g = gap_table(store.production(well_ids, start=start), store.forecasts(well_ids, start=start))
    base_days = (g["date"] < loss_start - timedelta(days=1))
    base = g[base_days].groupby("well_id")["gap"].median()
    g = g[g["date"] >= loss_start - timedelta(days=1)].copy()
    g["drop"] = g["gap"] - g["well_id"].map(base).fillna(0)
    return g.pivot(index="well_id", columns="date", values="drop")


def gaps_for(store: DataStore, well_id: str, days: list) -> pd.Series:
    g = gap_table(store.production([well_id], start=min(days)), store.forecasts([well_id], start=min(days)))
    return g.set_index("date")["gap"].reindex(days)


def run_scoping(store: DataStore, intake: Intake, reality: RealityCheck | None = None,
                config: dict | None = None) -> Scoping:
    cfg = (config or load_config())["scoping"]
    wells = store.wells()
    pools = _pools(intake, wells)
    members = sorted(set().union(*[set(wells.loc[m, "well_id"]) for *_, m in pools]))
    drops = drop_table(store, members, intake.loss_start, store.last_day)

    tol = cfg["start_tolerance_days"]
    days = [d for d in drops.columns if abs((d - intake.loss_start).days) <= tol]
    at_start = drops[days].max(axis=1)            # biggest drop around the start, per well
    target_drop = float(at_start.get(intake.well_id, np.nan))

    events = store.events(intake.loss_start - timedelta(days=tol))
    lo = pd.Timestamp(intake.loss_start - timedelta(days=tol))
    hi = pd.Timestamp(intake.loss_start + timedelta(days=tol + 1))
    events = events[(pd.to_datetime(events["start_time"]) < hi) & (pd.to_datetime(events["end_time"]) > lo)]

    groups: list[GroupCheck] = []
    for gtype, gid, desc, mask in pools:
        ids = [x for x in wells.loc[mask, "well_id"] if x in at_start.index]
        d = at_start.reindex(ids).dropna()
        dropped = sorted(d[d > DROP].index)
        share = len(dropped) / len(d) if len(d) else 0.0
        ev = events[events["scope_type"].map(EVENT_SCOPE).isin([gtype] if gtype != "field" else ["field", "area"])
                     & events["scope_id"].isin([gid, intake.area] if gtype == "field" else [gid])]
        hard = d[d > HARD_DROP].index
        event_backed = (len(ev) > 0 and len(hard) >= EVENT_MIN_WELLS and intake.well_id in hard)
        shared = share >= cfg["shared_share"] or event_backed
        if event_backed and share < cfg["shared_share"]:
            dropped = sorted(hard)      # a handful of wells hit hard; the 10% list is mostly noise
        if gtype == "field" and len(ev) and (ev["scope_type"] == "area").any() and not (ev["scope_type"] == "field").any():
            gtype, gid = "area", intake.area
        if shared:
            why = (f"{len(dropped)} of {len(d)} {desc} dropped more than {DROP:.0%} together"
                   + (f", and the calendar has {', '.join(ev['event_id'])} aimed at this group." if len(ev) else "."))
        else:
            why = f"Only {len(dropped)} of {len(d)} {desc} dropped more than {DROP:.0%} around {intake.loss_start:%m/%d/%Y}."
        groups.append(GroupCheck(group_type=gtype, group_id=gid, pool=desc, pool_size=len(d), dropped=len(dropped),
                                 share=round(share, 3), dropped_well_ids=dropped, event_ids=list(ev["event_id"]),
                                 shared=shared, why=why))

    shared = [g for g in groups if g.shared]
    best = None
    if shared:
        top = max(g.share for g in shared)
        best = max(shared, key=lambda g: (g.share >= top - 0.1, bool(g.event_ids), g.pool_size, g.share))

    # Allocation: a neighbour's unreported downtime is a battery-level problem, even when
    # the neighbours' drop is too small to count as a shared drop (it is spread thin).
    alloc = [f for f in (reality.findings if reality else []) if f.kind == "unreported_downtime"]
    if alloc and (best is None or best.group_type != "battery"):
        bat = next(g for g in groups if g.group_type == "battery")
        return Scoping(groups=groups, scope="battery", scope_id=intake.facility_id, shared_group=bat,
                       target_drop=round(target_drop, 3), group_median_drop=None, worse_than_group=False,
                       affected_well_ids=[intake.well_id], route="shared",
                       summary=(f"The problem sits at battery {intake.facility_id}: {alloc[0].says} "
                                f"So {intake.well_id}'s shortfall is likely an allocation effect."))

    if best is None:
        return Scoping(groups=groups, scope="well", scope_id=intake.well_id, shared_group=None,
                       target_drop=round(target_drop, 3), group_median_drop=None, worse_than_group=False,
                       affected_well_ids=[intake.well_id], route="single",
                       summary=f"No group around {intake.well_id} dropped together. This looks like the well's own problem.")

    # Is the flagged well worse than the group, on any day of the window?
    others = [w for w in best.dropped_well_ids if w != intake.well_id]
    window = [d for d in drops.columns if d >= intake.loss_start]
    worse = False
    group_med = float(np.nanmedian(drops.loc[others, window].to_numpy())) if others and window else None
    if others and window:
        # The flagged well is measured against its forecast (raw gap), not against its own
        # recent level: if it was already sliding before the shared event, that slide is
        # exactly the extra problem we are looking for. Neighbours are measured by their drop.
        target = gaps_for(store, intake.well_id, window)
        diff = target - drops.loc[others, window].median(axis=0)
        worse = bool((diff > cfg["worse_than_group_margin"]).any())
        # Already short before the shared drop, while the group was not: its own problem
        # was there first (a gas well loading up before the freeze hit).
        pre = gaps_for(store, intake.well_id, [intake.loss_start - timedelta(days=k) for k in range(3, 0, -1)])
        if pre.notna().any() and pre.mean() > 0.10:
            worse = True

    if worse:
        return Scoping(groups=groups, scope="well", scope_id=intake.well_id, shared_group=best,
                       target_drop=round(target_drop, 3), group_median_drop=round(group_med, 3), worse_than_group=True,
                       affected_well_ids=[intake.well_id], route="single",
                       summary=(f"{best.why} But {intake.well_id} lost more than its neighbours, so it has a problem of "
                                f"its own as well. Investigating it as a single well, with the shared drop as one candidate."))
    return Scoping(groups=groups, scope=best.group_type, scope_id=best.group_id, shared_group=best,
                   target_drop=round(target_drop, 3), group_median_drop=None if group_med is None else round(group_med, 3),
                   worse_than_group=False, affected_well_ids=best.dropped_well_ids, route="shared",
                   summary=f"Shared loss across {best.group_type.replace('_', ' ')} {best.group_id}: {best.why}")
