"""Plant the test scenarios: realistic problems with a known answer.

Plain words: the field built so far is healthy apart from routine noise. This module
breaks it on purpose, the way real wells break, and writes down the true answer.

It has three layers:

  1. Field: small primitives that change TRUE production for a well on given
     days (stop it for some hours, slow it down, choke it back, let water in,
     move its pressures) and record exactly how much volume each change took.
  2. Planters: one function per cause in the catalogue. Each follows the cause's
     data signature and writes the records a real situation would leave behind
     (events, work orders, crew notes), describing symptoms, never diagnoses.
  3. Scenario recipes: clean, multi-cause, red herring, shared and no-real-loss
     scenarios built from the planters, plus decoys (red herrings) and planted
     contradictions (a hopeful note, a job closed too early).

Every record a scenario writes carries a `ref` key, so generate.py can swap it for
the final record ID and write the answer key with real IDs.

Time convention: a production day runs 7:00 AM to 7:00 AM and is named by the day
it starts, so an outage at 07:30 on 03/14 counts against production day 03/14.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from catalog import load_catalog
from datagen.notes import NoteWriter

DAY_START_HOUR = 7
BOE_PER_MCF = 1 / 6


def production_day(ts: datetime) -> date:
    return (ts - timedelta(hours=DAY_START_HOUR)).date()


def day_window(d: date) -> tuple[datetime, datetime]:
    start = datetime(d.year, d.month, d.day, DAY_START_HOUR)
    return start, start + timedelta(days=1)


def overlap_hours(a0: datetime, a1: datetime, b0: datetime, b1: datetime) -> float:
    return max(0.0, (min(a1, b1) - max(a0, b0)).total_seconds() / 3600)


# ---------------------------------------------------------------------------
# Layer 1: the field and its primitives
# ---------------------------------------------------------------------------

class Field:
    """Wraps the true production table so scenarios can change it and measure the change.

    Every change is booked against a cause label, per well and per day, in
    `self.losses[label][(well_id, day)] = boe lost`. The answer key's loss split
    comes straight from these bookings.
    """

    def __init__(self, frame: pd.DataFrame, wells: pd.DataFrame):
        self.f = frame.set_index(["well_id", "date"]).sort_index()
        if "reported_factor" not in self.f:
            self.f["reported_factor"] = 1.0
        self.wells = wells.set_index("well_id")
        self.dates = sorted(self.f.index.get_level_values("date").unique())
        self.losses: dict[str, dict] = defaultdict(lambda: defaultdict(float))
        self.compressor: dict[tuple[str, date], str] = {}

    # ---- reading -----------------------------------------------------------

    def boe(self, well_id: str, d: date) -> float:
        row = self.f.loc[(well_id, d)]
        return float(row["oil_bbl"] + row["gas_mcf"] * BOE_PER_MCF)

    def has(self, d: date) -> bool:
        return self.dates[0] <= d <= self.dates[-1]

    def _book(self, label: str, well_id: str, d: date, before: float) -> None:
        lost = before - self.boe(well_id, d)
        if abs(lost) > 1e-9:
            self.losses[label][(well_id, d)] += lost

    # ---- primitives --------------------------------------------------------

    def stop(self, label: str, well_id: str, t0: datetime, t1: datetime,
             report_downtime: bool = True) -> None:
        """Stop a well from t0 to t1. Volumes and uptime fall in proportion to hours lost.

        For pumped oil wells tubing pressure falls toward line pressure while stopped.
        For flowing gas wells shut in at the wellhead, tubing climbs instead.
        With report_downtime=False the reported hours stay as they were (unreported downtime).
        """
        d = production_day(t0)
        while True:
            w0, w1 = day_window(d)
            if w0 >= t1 or not self.has(d):
                break
            hours = overlap_hours(t0, t1, w0, w1)
            if hours > 0:
                key = (well_id, d)
                before = self.boe(well_id, d)
                row = self.f.loc[key]
                up = float(row["uptime_hours"])
                new_up = max(0.0, up - hours)
                scale = new_up / up if up > 0 else 0.0
                for col in ("oil_bbl", "gas_mcf", "water_bbl"):
                    self.f.at[key, col] = row[col] * scale
                self.f.at[key, "uptime_hours"] = new_up
                if report_downtime:
                    self.f.at[key, "uptime_reported"] = new_up
                share_down = 1 - scale
                line = float(row["line_psig"])
                if self.wells.at[well_id, "lift_type"] == "natural_flow":
                    self.f.at[key, "tubing_psig"] = row["tubing_psig"] + share_down * 250
                else:
                    self.f.at[key, "tubing_psig"] = row["tubing_psig"] - share_down * (row["tubing_psig"] - line - 4)
                self.f.at[key, "casing_psig"] = row["casing_psig"] * (1 + 0.06 * share_down)
                self._book(label, well_id, d, before)
            d += timedelta(days=1)

    def scale_rate(self, label: str, well_id: str, d0: date, factors: list[float],
                   tubing_follow: float = 1.0, casing_add: list[float] | None = None) -> None:
        """Multiply a well's volumes day by day from d0 (factor 1 = unchanged).

        Tubing pressure above line pressure shrinks with flow (tubing_follow = 1),
        or can be told to rise against a restriction (tubing_follow negative).
        """
        for i, factor in enumerate(factors):
            d = d0 + timedelta(days=i)
            if not self.has(d):
                break
            key = (well_id, d)
            before = self.boe(well_id, d)
            row = self.f.loc[key]
            for col in ("oil_bbl", "gas_mcf", "water_bbl"):
                self.f.at[key, col] = row[col] * factor
            line = float(row["line_psig"])
            above = float(row["tubing_psig"]) - line
            if tubing_follow >= 0:
                self.f.at[key, "tubing_psig"] = line + above * (factor ** (0.5 * tubing_follow))
            else:
                self.f.at[key, "tubing_psig"] = row["tubing_psig"] * (1 + (-tubing_follow) * (1 - factor))
            if casing_add is not None:
                self.f.at[key, "casing_psig"] = row["casing_psig"] + casing_add[min(i, len(casing_add) - 1)]
            self._book(label, well_id, d, before)

    def water_in(self, label: str, well_id: str, d0: date, extra_cut: list[float]) -> None:
        """Water breakthrough: water cut rises, oil falls, total liquid stays about the same."""
        for i, add in enumerate(extra_cut):
            d = d0 + timedelta(days=i)
            if not self.has(d):
                break
            key = (well_id, d)
            before = self.boe(well_id, d)
            row = self.f.loc[key]
            liquid = row["oil_bbl"] + row["water_bbl"]
            if liquid <= 0:
                continue
            cut = min(0.97, row["water_bbl"] / liquid + add)
            gor = row["gas_mcf"] / row["oil_bbl"] if row["oil_bbl"] > 0 else 0
            self.f.at[key, "oil_bbl"] = liquid * (1 - cut)
            self.f.at[key, "water_bbl"] = liquid * cut
            self.f.at[key, "gas_mcf"] = liquid * (1 - cut) * gor
            self._book(label, well_id, d, before)

    def choke(self, label: str, well_id: str, d0: date, new_choke: int, days: int | None = None) -> int:
        """Change a well's choke from d0 on. Smaller choke: less flow, higher tubing pressure."""
        old = int(self.f.loc[(well_id, d0), "choke_64ths"])
        factor = float(np.sqrt(new_choke / old))
        span = days if days is not None else len([d for d in self.dates if d >= d0])
        for i in range(span):
            d = d0 + timedelta(days=i)
            if not self.has(d):
                break
            key = (well_id, d)
            self.f.at[key, "choke_64ths"] = new_choke
        self.scale_rate(label, well_id, d0, [factor] * span, tubing_follow=-0.6)
        return old

    def line_pressure(self, line_id: str, d0: date, add: list[float]) -> None:
        mask = self.f.index.get_level_values("well_id").isin(
            self.wells.index[self.wells["gathering_line_id"] == line_id])
        for i, extra in enumerate(add):
            d = d0 + timedelta(days=i)
            sel = mask & (self.f.index.get_level_values("date") == d)
            self.f.loc[sel, "line_psig"] += extra
            self.f.loc[sel, "tubing_psig"] += extra

    def mis_meter(self, label: str, well_id: str, d0: date, factors: list[float]) -> None:
        """A meter fault: the reported volume is wrong, the true volume is not."""
        for i, factor in enumerate(factors):
            d = d0 + timedelta(days=i)
            if not self.has(d):
                break
            self.f.at[(well_id, d), "reported_factor"] = factor
            # Booked now from true volume; generate.py uses this to split the paper loss.
            self.losses[label][(well_id, d)] += self.boe(well_id, d) * (1 - factor)

    def table(self) -> pd.DataFrame:
        return self.f.reset_index()


# ---------------------------------------------------------------------------
# Records written by scenarios
# ---------------------------------------------------------------------------

@dataclass
class Records:
    """Everything scenarios write besides production. Each row has a unique `ref`."""
    events: list = field(default_factory=list)
    work_orders: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    counter: int = 0

    def _ref(self, kind: str) -> str:
        self.counter += 1
        return f"{kind}-{self.counter:04d}"

    def event(self, event_type, t0, t1, scope_type, scope_id, is_planned, description,
              affects=True) -> str:
        ref = self._ref("ev")
        self.events.append({"ref": ref, "event_type": event_type, "start_time": t0, "end_time": t1,
                            "scope_type": scope_type, "scope_id": scope_id, "is_planned": is_planned,
                            "description": description, "affects_wells": affects})
        return ref

    def work_order(self, well_id, facility_id, equipment, wo_type, priority, description,
                   opened: date, closed: date | None) -> str:
        ref = self._ref("wo")
        self.work_orders.append({"ref": ref, "well_id": well_id, "facility_id": facility_id,
                                 "equipment": equipment, "wo_type": wo_type, "priority": priority,
                                 "description": description, "opened_date": opened,
                                 "closed_date": closed, "status": "closed" if closed else "open"})
        return ref

    def note(self, ts: datetime, facility_id: str, text: str) -> str:
        ref = self._ref("note")
        crew = "day" if 12 <= ts.hour < 24 else "night"
        self.notes.append({"ref": ref, "timestamp": ts, "crew": crew,
                           "facility_id": facility_id, "text": text})
        return ref


# ---------------------------------------------------------------------------
# Layer 2 and 3: the planter and scenario recipes
# ---------------------------------------------------------------------------

def evening(d: date, minute: int = 40) -> datetime:
    return datetime(d.year, d.month, d.day, 18, minute)


def morning_after(d: date, minute: int = 20) -> datetime:
    n = d + timedelta(days=1)
    return datetime(n.year, n.month, n.day, 6, minute)


@dataclass
class Scenario:
    """One planted scenario and what the answer key needs to know about it."""
    scenario_id: str
    type: str
    target_well_id: str
    start: date
    causes: list[str]
    affected_well_ids: list[str]
    is_real_loss: bool | str = True
    red_herrings: list[dict] = field(default_factory=list)
    contradictions: list[dict] = field(default_factory=list)
    expected_scope: str = "well"
    expected_shape: str = "sudden"
    difficulty: str = "normal"
    explanation: str = ""
    loss_labels: list[str] = field(default_factory=list)   # labels booked in Field.losses
    labels_to_cause: dict = field(default_factory=dict)
    pins: dict = field(default_factory=dict)                # record ref -> ID the docs quote
    related_real_loss: dict | None = None                   # for allocation errors: the well really down
    active: tuple | None = None                             # days a paper problem was in force
    pending_decoys: list = field(default_factory=list)      # (kind, well, pinned IDs) placed once the flag day is known


class Planter:
    """Plants scenarios into a Field and writes their records."""

    def __init__(self, fld: Field, wells: pd.DataFrame, forecast_kinds: pd.Series,
                 split: str, seed: int):
        self.fld = fld
        self.wells = wells.set_index("well_id")
        self.kinds = forecast_kinds
        self.split = split
        self.rng = np.random.default_rng(seed + 50)
        self.writer = NoteWriter(wells, self.rng)
        self.rec = Records()
        self.catalog = load_catalog()
        self.used: dict[str, list[tuple[date, date]]] = defaultdict(list)
        self.scenarios: list[Scenario] = []

    # ---- helpers ------------------------------------------------------------

    def W(self, well_id: str) -> str:
        return self.writer.well_ref(well_id)

    def battery(self, well_id: str) -> str:
        return self.wells.at[well_id, "facility_id"]

    def free(self, key: str, d0: date, d1: date) -> bool:
        return all(d1 + timedelta(days=14) < a or b + timedelta(days=14) < d0 for a, b in self.used[key])

    def reserve(self, keys: list[str], d0: date, d1: date) -> None:
        for k in keys:
            self.used[k].append((d0, d1))

    def pick_well(self, cause_id: str, d0: date, d1: date, where=None,
                  avoid_kinds=("stale", "type_curve", "reforecast"), metered_only: bool = True) -> str:
        """A random well where the cause is possible, free on these dates, with a good forecast.

        Single-well problems are planted on metered wells: at Red Mesa allocation smears one
        well's loss across its neighbours, so a short single-well problem would be invisible.
        """
        cause = self.catalog[cause_id]
        pool = [w for w, r in self.wells.iterrows()
                if cause.can_affect(r["well_type"], r["lift_type"])
                and self.kinds.get(w, "good") not in avoid_kinds
                and w not in ("W-112", "W-087", "W-140", "W-143", "W-221")
                and (where is None or where(r))
                and (bool(r["is_metered"]) or not metered_only)
                and self.free(w, d0, d1)
                and self.free("shared:" + r["facility_id"], d0, d1)
                and self.free("shared:" + r["power_feeder_id"], d0, d1)]
        if not pool:
            raise RuntimeError(f"No free well for {cause_id} on {d0}")
        return str(self.rng.choice(pool))

    def random_start(self, earliest: date = date(2026, 2, 15), latest: date = date(2026, 6, 10)) -> date:
        span = (latest - earliest).days
        return earliest + timedelta(days=int(self.rng.integers(0, span)))

    def decline(self, days: int, per_day: float) -> list[float]:
        return [(1 - per_day) ** (i + 1) for i in range(days)]

    # ---- cause planters (one per catalogue cause) ---------------------------

    def esp_failure(self, label, w, t0: datetime, repair_days: int, trips_before=True,
                    hopeful_note=False, early_close=False):
        d0 = production_day(t0)
        back = d0 + timedelta(days=repair_days)
        refs = {}
        if trips_before:
            for k in (3, 2):
                dd = d0 - timedelta(days=k)
                self.fld.stop(label + ":trips", w, datetime(dd.year, dd.month, dd.day, 23), datetime(dd.year, dd.month, dd.day, 23, 45))
                refs[f"trip_note_{k}"] = self.rec.note(morning_after(dd, 10 + k), self.battery(w),
                                                       self.writer.compose([f"{self.W(w)} ESP trippd on OL, reset", "holding for now"]))
        self.fld.stop(label, w, t0, datetime(back.year, back.month, back.day, 14))
        refs["fail_note"] = self.rec.note(evening(d0), self.battery(w), self.writer.compose(
            [f"{self.W(w)} wont restart, faulted on restart x2 OL", "left SI pls send elec + pump hand"]))
        closed = back - timedelta(days=1) if early_close else back
        refs["wo"] = self.rec.work_order(w, self.battery(w), "ESP", "corrective", 1,
                                         "ESP FAIL TO RESTART - PULL & REPLACE", d0 + timedelta(days=1), closed)
        if hopeful_note:
            refs["hopeful_note"] = self.rec.note(morning_after(d0, 5), self.battery(w),
                                                 self.writer.compose([f"{self.W(w)} back on", "rest of batt normal"]))
        return refs, back

    def rod_pump_failure(self, label, w, d0: date, mode: str, days: int, early: bool = False):
        refs = {}
        if mode == "sudden":
            t0 = datetime(d0.year, d0.month, d0.day, 7, 10) if early else \
                datetime(d0.year, d0.month, d0.day, 9 + int(self.rng.integers(0, 8)))
            back = d0 + timedelta(days=days)
            self.fld.stop(label, w, t0, datetime(back.year, back.month, back.day, 15))
            refs["note"] = self.rec.note(evening(d0), self.battery(w), self.writer.compose(
                [f"{self.W(w)} down, unit running but no fluid", "think rods parted, waiting on rig"]))
            refs["wo"] = self.rec.work_order(w, self.battery(w), "rod pump", "corrective", 2,
                                             "PARTED RODS - RIG REQ", d0 + timedelta(days=1), back)
            return refs, back
        factors = self.decline(days, 0.02)
        self.fld.scale_rate(label, w, d0, factors, casing_add=[i * 1.5 for i in range(days)])
        refs["note"] = self.rec.note(evening(d0 + timedelta(days=days // 2)), self.battery(w),
                                     self.writer.compose([f"{self.W(w)} pumping off, low fluid", "will watch"]))
        return refs, d0 + timedelta(days=days)

    def gas_lift_problem(self, label, w, d0: date, days: int):
        self.fld.scale_rate(label, w, d0, [0.6] * days, tubing_follow=0.5, casing_add=[-250] * days)
        refs = {"note": self.rec.note(evening(d0), self.battery(w), self.writer.compose(
            [f"{self.W(w)} flow erratic", "inj meter reading low, will chk"]))}
        refs["wo"] = self.rec.work_order(w, self.battery(w), "gas lift", "corrective", 2,
                                         "GAS LIFT INJ LOW - CHECK VALVE & METER", d0 + timedelta(days=1),
                                         d0 + timedelta(days=days))
        return refs, d0 + timedelta(days=days)

    def liquid_loading(self, label, w, d0: date, days: int):
        base = self.decline(days, 0.025)
        wobble = 1 + self.rng.normal(0, 0.10, days)
        factors = [max(0.05, b * x) for b, x in zip(base, wobble)]
        self.fld.scale_rate(label, w, d0, factors, tubing_follow=1.5, casing_add=[i * 6 for i in range(days)])
        refs = {"note": self.rec.note(evening(d0 + timedelta(days=days // 2)), self.battery(w),
                                      self.writer.compose([f"{self.W(w)} heading, blew down to tank", "csg press up"]))}
        return refs, d0 + timedelta(days=days)

    def water_breakthrough(self, label, w, d0: date, days: int):
        self.fld.water_in(label, w, d0, [0.012 * (i + 1) for i in range(days)])
        refs = {"note": self.rec.note(evening(d0 + timedelta(days=days // 2)), self.battery(w),
                                      self.writer.compose([f"more wtr on {self.W(w)} lately", "tanks filling faster"]))}
        return refs, d0 + timedelta(days=days)

    def scale(self, label, w, d0: date, days: int, per_day: float = 0.02):
        self.fld.scale_rate(label, w, d0, self.decline(days, per_day), tubing_follow=1.2)
        return {}, d0 + timedelta(days=days)

    def paraffin(self, label, w, d0: date, days: int):
        self.fld.scale_rate(label, w, d0, self.decline(days, 0.018), tubing_follow=0.8)
        refs = {"note": self.rec.note(evening(d0 + timedelta(days=days // 2)), self.battery(w),
                                      self.writer.compose([f"wax at wellhead on {self.W(w)}", "cold one"]))}
        return refs, d0 + timedelta(days=days)

    def sand_plugging(self, label, w, d0: date, days: int):
        factors = [0.45 + 0.1 * self.rng.random() for _ in range(days)]
        self.fld.scale_rate(label, w, d0, factors, tubing_follow=-0.4)
        refs = {"note": self.rec.note(evening(d0), self.battery(w), self.writer.compose(
            [f"sand at choke on {self.W(w)}", "cleaned out, still restricted"]))}
        refs["wo"] = self.rec.work_order(w, self.battery(w), "wellhead", "corrective", 2,
                                         "SAND IN CHOKE - CLEANOUT", d0 + timedelta(days=1), d0 + timedelta(days=days))
        return refs, d0 + timedelta(days=days)

    def fast_decline(self, label, w, d0: date, days: int):
        self.fld.scale_rate(label, w, d0, self.decline(days, 0.006), tubing_follow=1.0)
        return {}, d0 + timedelta(days=days)

    def battery_trip(self, label, battery: str, t0: datetime, hours: float, held_back: float = 0.6):
        wells = list(self.wells.index[self.wells["facility_id"] == battery])
        d0 = production_day(t0)
        share = hours / 24
        for w in wells:
            # Wells keep reporting full hours but are held back by back pressure while the compressor is down.
            self.fld.scale_rate(label, w, d0, [1 - held_back * share], tubing_follow=-0.8)
        self.fld.compressor[(battery, d0)] = "tripped"
        refs = {"note": self.rec.note(evening(d0), battery, self.writer.compose(
            [f"comp down at {battery} around {t0:%H%M}, high line press", f"restarted {t0 + timedelta(hours=hours):%H%M}"]))}
        refs["wo"] = self.rec.work_order(None, battery, "compressor", "corrective", 1,
                                         "COMPRESSOR SD - HI DISCHARGE TEMP", d0, d0 + timedelta(days=1))
        return refs, wells

    def power_outage(self, label, feeder: str, t0: datetime, t1: datetime):
        hit = list(self.wells.index[(self.wells["power_feeder_id"] == feeder)
                                    & self.wells["lift_type"].isin(["esp", "rod_pump"])])
        for w in hit:
            self.fld.stop(label, w, t0, t1)
        refs = {"event": self.rec.event("power_outage", t0, t1, "feeder", feeder, False,
                                        f"Utility outage on {feeder}, restored {t1:%H:%M}")}
        batteries = sorted({self.battery(w) for w in hit})
        refs["note"] = self.rec.note(evening(production_day(t0), 30), batteries[0], self.writer.compose(
            [f"F{feeder.split('-')[1]} power out {t0:%H%M} to {t1:%H%M}", "restarted pumps"]))
        return refs, hit

    def line_constraint(self, label, line: str, d0: date, days: int):
        hit = list(self.wells.index[self.wells["gathering_line_id"] == line])
        cut = 0.75
        for w in hit:
            self.fld.scale_rate(label, w, d0, [cut] * days, tubing_follow=-0.3)
        self.fld.line_pressure(line, d0, [45] * days)
        battery = self.battery(hit[0])
        refs = {"note": self.rec.note(evening(d0), battery, self.writer.compose(
            [f"high line press on {line}", "wells backing up"]))}
        refs["wo"] = self.rec.work_order(None, battery, "flowline", "corrective", 2,
                                         f"PIG {line} - HIGH DIFF PRESS", d0 + timedelta(days=1), d0 + timedelta(days=days))
        return refs, hit

    def hydrates_freeze(self, label, area: str, d0: date, days: int, keep=None):
        hit = list(self.wells.index[(self.wells["area"] == area) & (self.wells["well_type"] == "gas")])
        # Wells busy with other planted work are left alone (the freeze missed them),
        # so this loss does not bleed into another scenario. `keep` is always hit.
        busy = {w for w in hit if w != keep and not self.free(w, d0, d0 + timedelta(days=days))}
        chosen = [w for w in hit if self.rng.random() < 0.6 and w not in busy]
        for w in chosen:
            self.fld.scale_rate(label, w, d0, [0.25 + 0.2 * self.rng.random() for _ in range(days)], tubing_follow=-0.5)
        refs = {"event": self.rec.event("weather", datetime(d0.year, d0.month, d0.day, 0),
                                        datetime(d0.year, d0.month, d0.day, 0) + timedelta(days=days),
                                        "area", area, False, "Hard freeze, temps below 20F")}
        battery = self.battery(chosen[0])
        refs["note"] = self.rec.note(morning_after(d0), battery, self.writer.compose(
            ["froze up overnight, several gas wells off", "running methanol"]))
        return refs, chosen

    def weather_access(self, label, area: str, d0: date, days: int):
        pool = [w for w in self.wells.index[self.wells["area"] == area]
                if self.free(w, d0, d0 + timedelta(days=days))]
        chosen = list(self.rng.choice(pool, size=5, replace=False))
        for w in chosen:
            t0 = datetime(d0.year, d0.month, d0.day, 10)
            self.fld.stop(label, w, t0, t0 + timedelta(days=days))
        refs = {"event": self.rec.event("weather", datetime(d0.year, d0.month, d0.day, 8),
                                        datetime(d0.year, d0.month, d0.day, 8) + timedelta(days=days),
                                        "area", area, False, "Severe storms, flooding on lease roads")}
        refs["note"] = self.rec.note(evening(d0), self.battery(chosen[0]), self.writer.compose(
            ["roads closed, couldnt get to several wells", "will catch up when dry"]))
        return refs, chosen

    def curtailment(self, label, field_id: str, d0: date, days: int):
        hit = list(self.wells.index[(self.wells["field_id"] == field_id) & (self.wells["well_type"] == "gas")])
        for w in hit:
            self.fld.scale_rate(label, w, d0, [0.6] * days, tubing_follow=-0.4)
        refs = {"event": self.rec.event("curtailment", datetime(d0.year, d0.month, d0.day, 7),
                                        datetime(d0.year, d0.month, d0.day, 7) + timedelta(days=days),
                                        "field", field_id, False, "Midstream capacity limit, gas intake cut 40%")}
        refs["note"] = self.rec.note(evening(d0), self.battery(hit[0]), self.writer.compose(
            ["pipeline asked for less gas, choked back gas wells"]))
        return refs, hit

    def planned_shutdown(self, label, battery: str, d0: date, hours: float):
        wells = list(self.wells.index[self.wells["facility_id"] == battery])
        t0 = datetime(d0.year, d0.month, d0.day, 7)
        for w in wells:
            self.fld.stop(label, w, t0, t0 + timedelta(hours=hours))
        refs = {"event": self.rec.event("planned_shutdown", t0, t0 + timedelta(hours=hours), "facility",
                                        battery, True, "Planned vessel inspection, battery down")}
        refs["note"] = self.rec.note(evening(d0), battery, self.writer.compose([f"{battery} SI for planned work, LOTO in place"]))
        return refs, wells

    def choke_change(self, label, w, d0: date):
        old = int(self.fld.f.loc[(w, d0), "choke_64ths"])
        new = max(8, int(old * 0.55))
        if new >= old:              # already near the smallest choke: still make a real step down
            new = max(6, old - 4)
        self.fld.choke(label, w, d0, new)
        refs = {"note": self.rec.note(evening(d0), self.battery(w), self.writer.compose(
            [f"choked back {self.W(w)} to {new}/64 per eng", "watch csg"]))}
        return refs, None

    def offset_frac_shutin(self, label, w, d0: date, days: int):
        t0 = datetime(d0.year, d0.month, d0.day, 8)
        self.fld.stop(label, w, t0, t0 + timedelta(days=days))
        refs = {"note": self.rec.note(evening(d0), self.battery(w), self.writer.compose(
            [f"SI {self.W(w)} for offset frac per completions"]))}
        return refs, d0 + timedelta(days=days)

    def meter_fault(self, label, w, d0: date, days: int):
        self.fld.mis_meter(label, w, d0, [0.0] * days)
        refs = {"note": self.rec.note(evening(d0 + timedelta(days=1)), self.battery(w), self.writer.compose(
            [f"meter on {self.W(w)} reading zero", "well flowing fine, press normal"]))}
        refs["wo"] = self.rec.work_order(w, self.battery(w), "meter", "corrective", 3,
                                         "METER READING ZERO - REPAIR", d0 + timedelta(days=2), d0 + timedelta(days=days))
        return refs, d0 + timedelta(days=days)

    # ---- decoys (red herrings) -----------------------------------------------

    def decoy_freeze(self, w, d: date) -> dict:
        area = self.wells.at[w, "area"]
        ev = self.rec.event("weather", datetime(d.year, d.month, d.day, 0), datetime(d.year, d.month, d.day, 0) + timedelta(hours=36),
                            "area", area, False, "Hard freeze warning", affects=False)
        note = self.rec.note(morning_after(d - timedelta(days=1), 15), self.battery(w), self.writer.compose(
            [f"cold one last nite, {self.W(w)} rate down again", "heater on sep ok"]))
        return {"cause_id": "hydrates_freeze", "refs": [ev, note]}

    def decoy_postponed_shutdown(self, w, d: date) -> dict:
        b = self.battery(w)
        ev = self.rec.event("planned_shutdown", datetime(d.year, d.month, d.day, 7),
                            datetime(d.year, d.month, d.day, 19), "facility", b, True,
                            "Planned separator inspection", affects=False)
        return {"cause_id": "planned_shutdown", "refs": [ev]}

    def decoy_storm(self, w, d: date) -> dict:
        area = self.wells.at[w, "area"]
        ev = self.rec.event("weather", datetime(d.year, d.month, d.day, 14), datetime(d.year, d.month, d.day, 22),
                            "area", area, False, "Severe thunderstorm watch", affects=False)
        note = self.rec.note(evening(d, 50), self.battery(w), self.writer.compose(
            ["storms rolling in, roads muddy", f"{self.W(w)} looks slow"]))
        return {"cause_id": "weather_access", "refs": [ev, note]}

    def decoy_blip(self, w, d: date) -> dict:
        feeder = self.wells.at[w, "power_feeder_id"]
        t0 = datetime(d.year, d.month, d.day, 11)
        ev = self.rec.event("power_outage", t0, t0 + timedelta(minutes=25), "feeder", feeder, False,
                            f"Utility blip on {feeder}, 25 min", affects=False)
        return {"cause_id": "power_outage", "refs": [ev]}

    def place_decoys(self, sc: "Scenario", flag_day: date) -> None:
        """Add a scenario's red herrings on the day it is flagged, so the engineer sees them.

        Decoys are only records (an event that never reached the well, a misleading note),
        so placing them after detection cannot change any production number.
        """
        makers = {"freeze": self.decoy_freeze, "postponed": self.decoy_postponed_shutdown,
                  "storm": self.decoy_storm, "blip": self.decoy_blip}
        for kind, well_id, pinned in sc.pending_decoys:
            decoy = makers[kind](well_id, flag_day)
            sc.red_herrings.append(decoy)
            for ref, wanted in zip(decoy["refs"], pinned):
                sc.pins[ref] = wanted
            sc.explanation += (f" A {decoy['cause_id'].replace('_', ' ')} lookalike on {flag_day:%m/%d}"
                               f" did not affect it.") if sc.scenario_id != "SC-P15" else ""
        sc.pending_decoys = []

    # ---- bookkeeping -----------------------------------------------------------

    def add(self, sc: Scenario, keys: list[str], d0: date, d1: date) -> Scenario:
        self.reserve(keys, d0, d1)
        self.scenarios.append(sc)
        return sc

    def sid(self) -> str:
        prefix = "SC-P" if self.split == "practice" else "SC-H"
        return f"{prefix}{len(self.scenarios) + 1:02d}"


# ---------------------------------------------------------------------------
# Scenario recipes
# ---------------------------------------------------------------------------

def plant_showcase(p: Planter) -> None:
    """The three scenarios the docs and demo use, planted exactly as described."""
    # Example 1: power outage on F-7 exposes a weak ESP on W-112 (multi-cause).
    t0, t1 = datetime(2026, 3, 14, 7, 30), datetime(2026, 3, 14, 15, 0)
    out_refs, hit = p.power_outage("SC-P07|power_outage", "F-7", t0, t1)
    esp_refs, back = p.esp_failure("SC-P07|esp_failure", "W-112", datetime(2026, 3, 14, 15, 0), 3,
                                   trips_before=True, hopeful_note=True)
    sc = Scenario("SC-P07", "multi_cause", "W-112", date(2026, 3, 14), ["esp_failure", "power_outage"], ["W-112"],
                  expected_scope="well", expected_shape="sudden",
                  explanation="A power outage on F-7 stopped every electric well. The others restarted, but W-112's weak ESP failed to restart.",
                  loss_labels=["SC-P07|esp_failure", "SC-P07|power_outage"],
                  labels_to_cause={"SC-P07|esp_failure": "esp_failure", "SC-P07|power_outage": "power_outage"})
    sc.contradictions.append({"a": esp_refs["hopeful_note"], "b": ("production", "W-112", date(2026, 3, 14)), "true": "b",
                              "about": "The night note says W-112 is back on, but it made nothing and ran 0 hours that production day"})
    sc.pins = {out_refs["event"]: "EV-031", esp_refs["wo"]: "4004471",
               esp_refs["fail_note"]: "N-2231", esp_refs["hopeful_note"]: "N-2240"}
    p.reserve(["W-112", "shared:CTB-04", "shared:F-7"], date(2026, 3, 10), back)
    p.scenarios.append(sc)

    # Example 2: scale on W-087 from 03/01, with a freeze warning on 03/20 as the red herring.
    # A slow slide: Watch from about 03/09, crossing the Shortfall line around 03/20,
    # the same morning the freeze warning arrives.
    p.scale("SC-P15|scale", "W-087", date(2026, 3, 1), 30, per_day=0.0055)
    # The real clue, easy to overlook: the scale inhibitor pump on W-087 stopped stroking
    # a few days before the slide began, so the well went unprotected.
    p.rec.note(datetime(2026, 2, 26, 18, 20), "CTB-10", p.writer.compose(["chem pump on 4-2H not stroking", "will call vendor"]))
    p.rec.work_order("W-087", "CTB-10", "chemical pump", "corrective", 3, "SCALE INHIBITOR PUMP NOT STROKING - REPAIR",
                     date(2026, 2, 27), date(2026, 3, 9))
    sc = Scenario("SC-P15", "red_herring", "W-087", date(2026, 3, 1), ["scale"], ["W-087"],
                  expected_scope="well", expected_shape="gradual",
                  explanation="W-087 has been sliding since 03/01 from scale: its scale inhibitor pump stopped on 02/26 and was only fixed on 03/09. A freeze warning on the morning it is flagged looks guilty, but W-087 is an oil well and the decline began weeks earlier.",
                  loss_labels=["SC-P15|scale"], labels_to_cause={"SC-P15|scale": "scale"})
    sc.pending_decoys.append(("freeze", "W-087", ["EV-034", "N-2502"]))
    p.reserve(["W-087"], date(2026, 3, 1), date(2026, 3, 31))
    p.scenarios.append(sc)

    # Example 3: W-143 rods part but its downtime is not reported, so W-140 looks short (no real loss).
    t0 = datetime(2026, 4, 2, 10)
    p.fld.stop("SC-P31|neighbour_down", "W-143", t0, datetime(2026, 4, 6, 15), report_downtime=False)
    note = p.rec.note(evening(date(2026, 4, 2), 55), "CTB-06", "143 down waiting on rig, rest of battery normal")
    wo = p.rec.work_order("W-143", "CTB-06", "rod pump", "corrective", 2, "PARTED RODS - RIG REQ",
                          date(2026, 4, 3), date(2026, 4, 6))
    sc = Scenario("SC-P31", "no_real_loss", "W-140", date(2026, 4, 2), ["allocation_error"], ["W-140"],
                  is_real_loss=False, expected_scope="battery", expected_shape="sudden",
                  explanation="W-143 stopped with parted rods but still reported 24 hours, so allocation spread its loss over healthy wells like W-140.",
                  loss_labels=["SC-P31|allocation_error"], labels_to_cause={"SC-P31|allocation_error": "allocation_error"})
    sc.contradictions.append({"a": ("production", "W-143", date(2026, 4, 2)), "b": note, "true": "b",
                              "about": "W-143 reports 24 hours but its tubing pressure and the note say it was down"})
    sc.related_real_loss = {"well_id": "W-143", "cause_id": "rod_pump_failure"}
    sc.active = (date(2026, 4, 2), date(2026, 4, 6))
    sc.pins = {note: "N-2788", wo: "4004518"}
    showcase_feeders = ["shared:" + f for f in sorted(p.wells.loc[p.wells["facility_id"] == "CTB-06", "power_feeder_id"].unique())]
    p.reserve(["W-140", "W-143", "shared:CTB-06", "shared:GL-03"] + showcase_feeders, date(2026, 4, 2), date(2026, 4, 6))
    p.scenarios.append(sc)


CLEAN_CAUSES = ["esp_failure", "rod_pump_failure", "gas_lift_problem", "liquid_loading", "water_breakthrough",
                "scale", "paraffin", "sand_plugging", "fast_decline", "choke_change", "offset_frac_shutin",
                "rod_pump_failure"]


def plant_single(p: Planter, cause_id: str, sid: str, start: date, scenario_type: str = "clean",
                 well: str | None = None, contradiction: bool = False) -> tuple[Scenario, str, date]:
    """Plant one well-level cause and return its scenario, well and end date."""
    label = f"{sid}|{cause_id}"
    if cause_id == "paraffin":
        start = date(2026, 2, int(p.rng.integers(10, 25)))
    w = well or p.pick_well(cause_id, start - timedelta(days=5), start + timedelta(days=35))
    shape = p.catalog[cause_id].shape
    refs: dict = {}
    if cause_id == "esp_failure":
        # With a planted contradiction the pump fails just after 7:00 AM, so that production
        # day shows (almost) no hours and next morning's hopeful "back on" note is provably
        # wrong from the day's own record. A failure at 3 PM would leave it undecidable.
        hour = 7 if contradiction else 9 + int(p.rng.integers(0, 9))
        t0 = datetime(start.year, start.month, start.day, hour, 10 if contradiction else 0)
        refs, end = p.esp_failure(label, w, t0, int(p.rng.integers(2, 5)), trips_before=bool(p.rng.random() < 0.5),
                                  hopeful_note=contradiction)
    elif cause_id == "rod_pump_failure":
        mode = "sudden" if (p.rng.random() < 0.5 or contradiction) else "gradual"
        shape = mode
        refs, end = p.rod_pump_failure(label, w, start, mode, int(p.rng.integers(3, 6)) if mode == "sudden" else 18,
                                       early=contradiction)
    elif cause_id == "gas_lift_problem":
        refs, end = p.gas_lift_problem(label, w, start, int(p.rng.integers(3, 7)))
    elif cause_id == "liquid_loading":
        refs, end = p.liquid_loading(label, w, start, 20)
    elif cause_id == "water_breakthrough":
        refs, end = p.water_breakthrough(label, w, start, 22)
    elif cause_id == "scale":
        refs, end = p.scale(label, w, start, 25, per_day=0.015)
    elif cause_id == "paraffin":
        refs, end = p.paraffin(label, w, start, 20)
    elif cause_id == "sand_plugging":
        shape = "sudden"
        refs, end = p.sand_plugging(label, w, start, int(p.rng.integers(3, 6)))
    elif cause_id == "fast_decline":
        refs, end = p.fast_decline(label, w, start, 40)
    elif cause_id == "choke_change":
        refs, _ = p.choke_change(label, w, start)
        end = start + timedelta(days=10)
    elif cause_id == "offset_frac_shutin":
        refs, end = p.offset_frac_shutin(label, w, start, int(p.rng.integers(7, 12)))
    else:
        raise ValueError(cause_id)
    sc = Scenario(sid, scenario_type, w, start, [cause_id], [w], expected_scope="well", expected_shape=shape,
                  explanation=f"{p.catalog[cause_id].name} on {w}.", loss_labels=[label],
                  labels_to_cause={label: cause_id})
    hopeful = {"esp_failure": "{w} back on", "rod_pump_failure": "{w} back up and pumping",
               "sand_plugging": "{w} flowing good after cleanout", "gas_lift_problem": "{w} inj fixed, flowing normal"}
    if contradiction and cause_id in hopeful and shape == "sudden" and "hopeful_note" not in refs:
        refs["hopeful_note"] = p.rec.note(morning_after(start, 8), p.battery(w), p.writer.compose(
            [hopeful[cause_id].format(w=p.W(w)), "rest of batt normal"]))
    if contradiction and "hopeful_note" in refs:
        sc.contradictions.append({"a": refs["hopeful_note"], "b": ("production", w, start), "true": "b",
                                  "about": f"A note says {w} is running again, but production that day shows it was still down or restricted"})
    p.reserve([w], start, end)
    return sc, w, end


def plant_split(p: Planter, counts: dict[str, int]) -> list[Scenario]:
    """Plant all scenarios for one database. counts: scenarios per type."""
    rng = p.rng
    if p.split == "practice":
        plant_showcase(p)
        counts = dict(counts)
        counts["multi_cause"] -= 1
        counts["red_herring"] -= 1
        counts["no_real_loss"] -= 1

    def next_id():
        taken = {s.scenario_id for s in p.scenarios}
        prefix = "SC-P" if p.split == "practice" else "SC-H"
        n = 1
        while f"{prefix}{n:02d}" in taken:
            n += 1
        return f"{prefix}{n:02d}"

    # Clean single-cause scenarios: cycle through the well-level causes.
    clean = list(rng.permutation(CLEAN_CAUSES))
    for i in range(counts["clean"]):
        cause = clean[i % len(clean)]
        sid = next_id()
        sc, _, _ = plant_single(p, cause, sid, p.random_start(), "clean", contradiction=bool(rng.random() < 0.6))
        p.scenarios.append(sc)

    # Red herrings: a real cause plus a decoy that looks guilty on the day it is flagged.
    decoys = ["freeze", "postponed", "storm", "blip"]
    real_for_decoy = ["scale", "rod_pump_failure", "esp_failure", "paraffin", "water_breakthrough", "sand_plugging"]
    for i in range(counts["red_herring"]):
        kind = decoys[i % len(decoys)]
        cause = real_for_decoy[int(rng.integers(0, len(real_for_decoy)))]
        if kind == "freeze":
            start = date(2026, 2, int(rng.integers(1, 15)))
            cause = str(rng.choice(["scale", "paraffin", "water_breakthrough", "rod_pump_failure"]))
        else:
            start = p.random_start()
        sid = next_id()
        if kind == "blip":
            where = lambda r: r["lift_type"] == "natural_flow" and r["well_type"] == "gas"
        elif kind == "freeze":
            where = lambda r: r["well_type"] == "oil"   # hydrates cannot touch an oil well
        else:
            where = None
        if kind == "blip":
            cause = "liquid_loading"
        sc, w, end = plant_single(p, cause, sid, start, "red_herring", contradiction=bool(rng.random() < 0.5),
                                  well=p.pick_well(cause, start - timedelta(days=5), start + timedelta(days=35), where=where))
        sc.pending_decoys.append((kind, w, []))
        p.scenarios.append(sc)

    # Multi-cause: two causes overlapping on one well.
    combos = [("power_outage", "esp_failure"), ("scale", "water_breakthrough"),
              ("battery_trip", "rod_pump_failure"), ("hydrates_freeze", "liquid_loading"),
              ("power_outage", "rod_pump_failure"), ("choke_change", "scale")]
    for i in range(counts["multi_cause"]):
        a, b = combos[i % len(combos)]
        sid = next_id()
        sc = plant_multi(p, sid, a, b)
        p.scenarios.append(sc)

    # Shared causes: one target well inside a group that all dropped.
    if p.split == "practice":
        # Multi-cause scenarios already cover battery trips, outages and hydrates, so the
        # causes only a shared scenario can show come first.
        shared = ["planned_shutdown", "line_constraint", "curtailment", "weather_access",
                  "battery_trip", "power_outage", "hydrates_freeze"]
    else:
        shared = list(rng.permutation(["battery_trip", "power_outage", "line_constraint", "hydrates_freeze",
                                       "curtailment", "weather_access", "planned_shutdown"]))
    for i in range(counts["shared"]):
        sid = next_id()
        p.scenarios.append(plant_shared(p, sid, shared[i % len(shared)]))

    # No real loss: stale forecasts, allocation errors, meter faults, two hiding a real cause.
    paper = ["stale_forecast", "allocation_error", "meter_fault", "stale_mixed", "allocation_error", "meter_fault"]
    for i in range(counts["no_real_loss"]):
        sid = next_id()
        p.scenarios.append(plant_paper(p, sid, paper[i % len(paper)]))

    return p.scenarios


def plant_multi(p: Planter, sid: str, a: str, b: str) -> Scenario:
    rng = p.rng
    if a == "power_outage":
        start = p.random_start()
        lift = "esp" if b == "esp_failure" else "rod_pump"
        w = p.pick_well(b, start - timedelta(days=5), start + timedelta(days=20),
                        where=lambda r: r["lift_type"] == lift)
        feeder = p.wells.at[w, "power_feeder_id"]
        t0 = datetime(start.year, start.month, start.day, 8 + int(rng.integers(0, 4)))
        t1 = t0 + timedelta(hours=int(rng.integers(4, 9)))
        refs, hit = p.power_outage(f"{sid}|power_outage", feeder, t0, t1)
        if b == "esp_failure":
            r2, end = p.esp_failure(f"{sid}|esp_failure", w, t1, int(rng.integers(2, 5)), trips_before=True)
        else:
            back = start + timedelta(days=int(rng.integers(3, 6)))
            p.fld.stop(f"{sid}|rod_pump_failure", w, t1, datetime(back.year, back.month, back.day, 14))
            p.rec.note(evening(start), p.battery(w), p.writer.compose(
                [f"power back but {p.W(w)} wont pump up", "unit running, no fluid, need rig"]))
            p.rec.work_order(w, p.battery(w), "rod pump", "corrective", 2, "NO FLUID AFTER RESTART - RIG REQ",
                             start + timedelta(days=1), back)
            end = back
        p.reserve([w, "shared:" + feeder], start - timedelta(days=3), end)
        return Scenario(sid, "multi_cause", w, start, [b, "power_outage"], [w], expected_shape="sudden",
                        explanation=f"A power outage on {feeder} stopped {w}, which then failed to restart ({b.replace('_', ' ')}).",
                        loss_labels=[f"{sid}|{b}", f"{sid}|power_outage"],
                        labels_to_cause={f"{sid}|{b}": b, f"{sid}|power_outage": "power_outage"})
    if a == "battery_trip":
        start = p.random_start()
        w = p.pick_well(b, start - timedelta(days=5), start + timedelta(days=25),
                        where=lambda r: r["lift_type"] == "rod_pump")
        battery = p.battery(w)
        t0 = datetime(start.year, start.month, start.day, 10)
        # The pump started wearing 10 days before the trip, so both are visible on the flag day.
        r2, end = p.rod_pump_failure(f"{sid}|rod_pump_failure", w, start - timedelta(days=10), "gradual", 18)
        p.battery_trip(f"{sid}|battery_trip", battery, t0, 10)
        p.reserve([w, "shared:" + battery], start - timedelta(days=3), end)
        return Scenario(sid, "multi_cause", w, start, ["rod_pump_failure", "battery_trip"], [w], expected_shape="either",
                        explanation=f"A compressor trip at {battery} held every well back for a day, while {w}'s pump was wearing out.",
                        loss_labels=[f"{sid}|rod_pump_failure", f"{sid}|battery_trip"],
                        labels_to_cause={f"{sid}|rod_pump_failure": "rod_pump_failure", f"{sid}|battery_trip": "battery_trip"})
    if a == "hydrates_freeze":
        start = date(2026, 2, int(rng.integers(1, 20)))
        w = p.pick_well("liquid_loading", start - timedelta(days=12), start + timedelta(days=25),
                        where=lambda r: r["area"] == "SOUTH")
        p.liquid_loading(f"{sid}|liquid_loading", w, start - timedelta(days=8), 22)
        refs, hit = p.hydrates_freeze(f"{sid}|hydrates_freeze", "SOUTH", start, 2, keep=w)
        if w not in hit:
            p.fld.scale_rate(f"{sid}|hydrates_freeze", w, start, [0.35, 0.4], tubing_follow=-0.5)
        p.reserve([w, "shared:SOUTH"], start - timedelta(days=8), start + timedelta(days=14))
        return Scenario(sid, "multi_cause", w, start - timedelta(days=8), ["liquid_loading", "hydrates_freeze"], [w],
                        expected_shape="either",
                        explanation=f"{w} was already loading up with liquid when a hard freeze plugged it with hydrates.",
                        loss_labels=[f"{sid}|liquid_loading", f"{sid}|hydrates_freeze"],
                        labels_to_cause={f"{sid}|liquid_loading": "liquid_loading", f"{sid}|hydrates_freeze": "hydrates_freeze"})
    if a == "choke_change":
        start = p.random_start()
        w = p.pick_well("scale", start - timedelta(days=5), start + timedelta(days=30))
        p.scale(f"{sid}|scale", w, start, 25, per_day=0.012)
        p.choke_change(f"{sid}|choke_change", w, start + timedelta(days=10))
        p.reserve([w], start, start + timedelta(days=25))
        return Scenario(sid, "multi_cause", w, start, ["scale", "choke_change"], [w], expected_shape="either",
                        explanation=f"{w} was sliding from scale, then was choked back on purpose 10 days in.",
                        loss_labels=[f"{sid}|scale", f"{sid}|choke_change"],
                        labels_to_cause={f"{sid}|scale": "scale", f"{sid}|choke_change": "choke_change"})
    # scale + water breakthrough
    start = p.random_start()
    w = p.pick_well("water_breakthrough", start - timedelta(days=5), start + timedelta(days=30))
    p.water_breakthrough(f"{sid}|water_breakthrough", w, start, 22)
    p.scale(f"{sid}|scale", w, start + timedelta(days=4), 20, per_day=0.012)
    p.reserve([w], start, start + timedelta(days=25))
    return Scenario(sid, "multi_cause", w, start, ["water_breakthrough", "scale"], [w], expected_shape="gradual",
                    explanation=f"Water broke through on {w} while scale built up in the tubing.",
                    loss_labels=[f"{sid}|water_breakthrough", f"{sid}|scale"],
                    labels_to_cause={f"{sid}|water_breakthrough": "water_breakthrough", f"{sid}|scale": "scale"})


def plant_shared(p: Planter, sid: str, cause: str) -> Scenario:
    rng = p.rng
    start = p.random_start()
    label = f"{sid}|{cause}"
    W = p.wells

    def conflicts(key: str, members, d0: date, days: int) -> int:
        """How many pieces of other planted work this group would touch on these dates.
        Zero means the shared loss cannot bleed into another scenario's window."""
        d1 = d0 + timedelta(days=days)
        return 100 * (not p.free("shared:" + key, d0, d1)) + sum(not p.free(w, d0, d1) for w in members)

    def pick(options: dict, days: int) -> str:
        """A group and start date with no conflicts, trying up to 40 start dates;
        failing that, the least crowded choice seen."""
        nonlocal start
        best = None
        for attempt in range(40):
            d0 = start if attempt == 0 else p.random_start()
            for k in sorted(options):
                c = conflicts(k, options[k], d0, days)
                if best is None or c < best[0]:
                    best = (c, k, d0)
            clean = [k for k in sorted(options) if conflicts(k, options[k], d0, days) == 0]
            if clean:
                start = d0
                return str(rng.choice(clean))
        start = best[2]
        return best[1]

    if cause == "battery_trip":
        battery = pick({b: W.index[W["facility_id"] == b] for b in W["facility_id"].unique()}, 3)
        t0 = datetime(start.year, start.month, start.day, 9)
        refs, hit = p.battery_trip(label, battery, t0, 14, held_back=0.7)
        keys, scope = [battery], "battery"
    elif cause == "power_outage":
        feeder = pick({f: W.index[(W["power_feeder_id"] == f) & W["lift_type"].isin(["esp", "rod_pump"])]
                       for f in W["power_feeder_id"].unique()}, 2)
        t0 = datetime(start.year, start.month, start.day, 8)
        refs, hit = p.power_outage(label, feeder, t0, t0 + timedelta(hours=10))
        keys, scope = [feeder], "feeder"
    elif cause == "line_constraint":
        line = pick({gl: W.index[W["gathering_line_id"] == gl] for gl in W["gathering_line_id"].unique()}, 3)
        refs, hit = p.line_constraint(label, line, start, 3)
        keys = [line] + sorted(W.loc[W["gathering_line_id"] == line, "facility_id"].unique())
        scope = "gathering_line"
    elif cause == "hydrates_freeze":
        start = date(2026, 1, int(rng.integers(10, 28)))
        refs, hit = p.hydrates_freeze(label, "SOUTH", start, 2)
        keys, scope = ["SOUTH"], "area"
    elif cause == "curtailment":
        field_id = pick({f: W.index[(W["field_id"] == f) & (W["well_type"] == "gas")] for f in ["Red Mesa", "Dry Fork"]}, 3)
        refs, hit = p.curtailment(label, field_id, start, 3)
        keys, scope = [field_id], "field"
    elif cause == "weather_access":
        start = date(2026, 4, int(rng.integers(5, 28)))
        area = str(rng.choice(["NORTH", "CENTRAL", "SOUTH"]))
        refs, hit = p.weather_access(label, area, start, 3)
        keys, scope = [area], "area"
    else:  # planned_shutdown
        battery = pick({b: W.index[W["facility_id"] == b] for b in W["facility_id"].unique()}, 3)
        refs, hit = p.planned_shutdown(label, battery, start, 30)
        keys, scope = [battery], "battery"
    # Target: an affected well with a good forecast and enough volume to be flagged.
    candidates = [w for w in hit if p.kinds.get(w, "good") == "good"]
    target = str(rng.choice(candidates or hit))
    # Every hit well is reserved, so later scenarios do not pick a well this loss touched.
    p.reserve(["shared:" + k for k in keys] + [target] + list(hit), start, start + timedelta(days=4))
    return Scenario(sid, "shared", target, start, [cause], list(hit), expected_scope=scope, expected_shape="sudden",
                    explanation=f"{p.catalog[cause].name} hit {len(hit)} wells at once.",
                    loss_labels=[label], labels_to_cause={label: cause})


def plant_paper(p: Planter, sid: str, kind: str) -> Scenario:
    rng = p.rng
    if kind in ("stale_forecast", "stale_mixed"):
        stale = [w for w in p.kinds.index[p.kinds == "stale"] if w != "W-233" and p.free(w, date(2026, 4, 1), date(2026, 6, 29))]
        w = str(rng.choice(stale))
        if kind == "stale_mixed":
            start = date(2026, 5, int(rng.integers(1, 20)))
            p.scale(f"{sid}|scale", w, start, 25, per_day=0.012)
            p.reserve([w], start, start + timedelta(days=25))
            return Scenario(sid, "no_real_loss", w, start, ["stale_forecast", "scale"], [w], is_real_loss="partly",
                            expected_shape="gradual", difficulty="tricky",
                            explanation=f"{w}'s forecast is stale (made in 02/2025), and on top of that scale started building on {start:%m/%d}.",
                            loss_labels=[f"{sid}|scale", f"{sid}|stale_forecast"],
                            labels_to_cause={f"{sid}|scale": "scale", f"{sid}|stale_forecast": "stale_forecast"})
        p.reserve([w], date(2026, 4, 1), date(2026, 6, 29))
        return Scenario(sid, "no_real_loss", w, date(2026, 1, 1), ["stale_forecast"], [w], is_real_loss=False,
                        expected_shape="gradual",
                        explanation=f"{w}'s forecast was made in 02/2025 with too gentle a decline. The well is healthy.",
                        loss_labels=[f"{sid}|stale_forecast"], labels_to_cause={f"{sid}|stale_forecast": "stale_forecast"})
    if kind == "allocation_error":
        # A battery and dates clear of other planted work, wells included, so a shared loss
        # (say a field-wide gas cutback) does not overlap the allocation trap.
        def line_of(b):
            return str(p.wells.loc[p.wells["facility_id"] == b, "gathering_line_id"].iloc[0])

        def groups_of(b):
            """The battery, its gathering line and its feeders: a second trap on another battery
            sharing a line or a feeder would make that group look like it dropped together."""
            feeders = sorted(p.wells.loc[p.wells["facility_id"] == b, "power_feeder_id"].unique())
            return ["shared:" + b, "shared:" + line_of(b)] + ["shared:" + f for f in feeders]

        def clear(b, d0):
            members = p.wells.index[p.wells["facility_id"] == b]
            return all(p.free(k, d0, d0 + timedelta(days=6)) for k in groups_of(b)) \
                and all(p.free(w, d0, d0 + timedelta(days=6)) for w in members)
        for _ in range(60):
            start = p.random_start()
            ok = [b for b in ["CTB-05", "CTB-06", "CTB-07", "CTB-08"] if clear(b, start)]
            if ok:
                break
        else:
            ok = [b for b in ["CTB-05", "CTB-06", "CTB-07", "CTB-08"] if p.free("shared:" + b, start, start + timedelta(days=6))]
        battery = str(rng.choice(ok))
        wells_here = list(p.wells.index[p.wells["facility_id"] == battery])
        pumped = [w for w in wells_here if p.wells.at[w, "lift_type"] in ("rod_pump", "esp") and w not in ("W-140", "W-143")]
        # The two strongest pumped wells on one pad: a small well's unreported downtime
        # would barely move its neighbours once it is spread across 25 wells.
        pumped = sorted(pumped, key=lambda x: -p.fld.f.loc[(x, start), "oil_bbl"])
        down, down2, down3 = pumped[0], pumped[1], pumped[2]
        healthy = [w for w in wells_here if w not in (down, down2, down3) and p.kinds.get(w, "good") == "good"
                   and p.wells.at[w, "well_type"] == "oil" and w not in ("W-140", "W-143")]
        target = max(healthy, key=lambda x: p.fld.f.loc[(x, start), "oil_bbl"])
        days = int(rng.integers(3, 5))
        t0 = datetime(start.year, start.month, start.day, 10)
        p.fld.stop(f"{sid}|neighbour_down", down, t0, t0 + timedelta(days=days), report_downtime=False)
        p.fld.stop(f"{sid}|neighbour_down", down2, t0, t0 + timedelta(days=days), report_downtime=False)
        p.fld.stop(f"{sid}|neighbour_down", down3, t0, t0 + timedelta(days=days), report_downtime=False)
        note = p.rec.note(evening(start, 50), battery, p.writer.compose(
            [f"{p.W(down)}, {p.W(down2)} and {p.W(down3)} down, pad waiting on rig", "rest of battery normal"]))
        p.rec.work_order(down, battery, "rod pump", "corrective", 2, "NO FLUID - RIG REQ", start + timedelta(days=1),
                         start + timedelta(days=days))
        p.reserve(groups_of(battery) + [down, down2, down3, target] + list(wells_here), start, start + timedelta(days=days))
        sc = Scenario(sid, "no_real_loss", target, start, ["allocation_error"], [target], is_real_loss=False,
                      expected_scope="battery", expected_shape="sudden",
                      explanation=f"A pad of three wells ({down}, {down2}, {down3}) stopped but still reported 24 hours, so allocation made healthy wells like {target} look short.",
                      loss_labels=[f"{sid}|allocation_error"], labels_to_cause={f"{sid}|allocation_error": "allocation_error"})
        sc.contradictions.append({"a": ("production", down, start), "b": note, "true": "b",
                                  "about": f"{down} reports 24 hours but its pressure and the note say it was down"})
        sc.related_real_loss = {"well_id": down, "cause_id": "rod_pump_failure"}
        sc.active = (start, start + timedelta(days=days))
        return sc
    # meter fault on a metered well
    start = p.random_start()
    w = p.pick_well("meter_fault", start - timedelta(days=3), start + timedelta(days=8),
                    where=lambda r: bool(r["is_metered"]))
    days = int(rng.integers(3, 6))
    p.meter_fault(f"{sid}|meter_fault", w, start, days)
    p.reserve([w], start, start + timedelta(days=days))
    return Scenario(sid, "no_real_loss", w, start, ["meter_fault"], [w], is_real_loss=False, expected_shape="sudden",
                    explanation=f"{w}'s meter read zero for {days} days while the well kept flowing normally.",
                    loss_labels=[f"{sid}|meter_fault"], labels_to_cause={f"{sid}|meter_fault": "meter_fault"})
