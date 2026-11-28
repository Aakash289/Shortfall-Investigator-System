"""Write shift handover notes the way field crews really write them.

Plain words: crews hand over at 6:00 AM and 6:00 PM. About 70% of shifts at each
battery leave a short note. Most notes are routine ("all wells up, hauled 3 loads
wtr"). Some mention what actually happened that shift: a well that tripped and was
reset, a choke change, a power blip, a planned shutdown, a cold night.

Notes are built from the frozen phrase bank (datagen/phrase_bank.yaml), then made
messy on purpose:
  * wells named loosely: "112", "12-1H" or "CC 12-1"
  * the wrong well number in about 3% of well mentions
  * small typos in about 5% of words
  * no diagnosis, ever: crews describe what they saw, not why it happened

The NoteWriter class is reused by the scenario planter, so scenario notes get
exactly the same style and messiness as the background notes.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

PHRASE_BANK_PATH = Path(__file__).parent / "phrase_bank.yaml"
NOTE_SHARE = 0.70  # share of shifts that leave a note


def load_phrase_bank(path: Path = PHRASE_BANK_PATH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


class NoteWriter:
    """Turns fragments into messy, realistic note text."""

    def __init__(self, wells: pd.DataFrame, rng: np.random.Generator, bank: dict | None = None):
        self.rng = rng
        self.bank = bank or load_phrase_bank()
        self.wells = wells.set_index("well_id")
        self.by_battery = wells.groupby("facility_id")["well_id"].apply(list).to_dict()

    # ---- naming -----------------------------------------------------------

    def well_ref(self, well_id: str) -> str:
        """Name a well the way a crew might: number, short name or lease initials."""
        if self.rng.random() < self.bank["wrong_well_rate"]:
            return self._wrong_ref(well_id)
        name = self.wells.at[well_id, "well_name"]          # e.g. "Cedar Creek 12-1H"
        lease, number = name.rsplit(" ", 1)                   # "Cedar Creek", "12-1H"
        style = self.rng.integers(0, 3)
        if style == 0:
            return str(int(well_id.split("-")[1]))            # "112"
        if style == 1:
            return number                                     # "12-1H"
        initials = "".join(part[0] for part in lease.split()).upper()
        return f"{initials} {number.rstrip('H')}"             # "CC 12-1"

    def _wrong_ref(self, well_id: str) -> str:
        """A believable slip: a digit swapped or off by one, written as a bare number."""
        digits = list(str(int(well_id.split("-")[1])))
        if len(digits) >= 2 and self.rng.random() < 0.5:
            i = int(self.rng.integers(0, len(digits) - 1))
            digits[i], digits[i + 1] = digits[i + 1], digits[i]
        else:
            i = int(self.rng.integers(0, len(digits)))
            digits[i] = str((int(digits[i]) + int(self.rng.choice([-1, 1]))) % 10)
        wrong = "".join(digits).lstrip("0") or "1"
        if wrong == str(int(well_id.split("-")[1])):
            wrong = str(int(wrong) + 1)
        return wrong

    def battery_ref(self, facility_id: str) -> str:
        number = int(facility_id.split("-")[1])
        return str(self.rng.choice([facility_id, f"batt {number}", f"CTB {number}"]))

    # ---- text -------------------------------------------------------------

    def fragment(self, situation: str, **values) -> str:
        options = self.bank["situations"][situation]
        template = options[int(self.rng.integers(0, len(options)))]
        return template.format(**values) if template else ""

    def add_typos(self, text: str) -> str:
        """Small realistic typos: two letters swapped or one dropped, never in numbers or codes."""
        rate = self.bank["typo_rate"]
        words = text.split(" ")
        for i, word in enumerate(words):
            plain = re.fullmatch(r"[a-z]{4,}", word)
            if not plain or self.rng.random() >= rate:
                continue
            j = int(self.rng.integers(1, len(word) - 1))
            if self.rng.random() < 0.5:
                word = word[:j] + word[j + 1] + word[j] + word[j + 2:]
            else:
                word = word[:j] + word[j + 1:]
            words[i] = word
        return " ".join(words)

    def compose(self, fragments: list[str]) -> str:
        parts = [f.strip() for f in fragments if f and f.strip()]
        text = ". ".join(parts) if parts else self.fragment("routine")
        return self.add_typos(text)


# ---------------------------------------------------------------------------
# Background notes
# ---------------------------------------------------------------------------

def _shift_time(d: date, crew: str, rng: np.random.Generator) -> datetime:
    """Day crew writes around 6 PM, night crew around 6 AM the next morning."""
    if crew == "day":
        base = datetime(d.year, d.month, d.day, 17, 20)
    else:
        nxt = d + timedelta(days=1)
        base = datetime(nxt.year, nxt.month, nxt.day, 5, 20)
    return base + timedelta(minutes=int(rng.integers(0, 80)))


def background_notes(wells: pd.DataFrame, frame: pd.DataFrame, choke_changes: list,
                     events: pd.DataFrame, test_schedule: pd.DataFrame,
                     work_orders: pd.DataFrame, start: date, days: int, seed: int
                     ) -> pd.DataFrame:
    """About 3,000 routine notes, mentioning what really happened at each battery."""
    rng = np.random.default_rng(seed + 30)
    writer = NoteWriter(wells, rng)
    w = wells.set_index("well_id")

    # Index what happened, by (battery, day), so each shift can mention it.
    stops = defaultdict(list)
    short_days = frame[(frame["uptime_hours"] > 0) & (frame["uptime_hours"] < 23.5)]
    for well_id, d, hours in short_days[["well_id", "date", "uptime_hours"]].itertuples(index=False):
        stops[(w.at[well_id, "facility_id"], d)].append((well_id, 24 - hours))

    chokes = defaultdict(list)
    for c in choke_changes:
        chokes[(w.at[c.well_id, "facility_id"], c.date)].append(c)

    tests = defaultdict(list)
    for well_id, d in test_schedule[["well_id", "test_date"]].itertuples(index=False):
        tests[(w.at[well_id, "facility_id"], d)].append(well_id)

    jobs = defaultdict(list)
    for _, job in work_orders.iterrows():
        jobs[(job["facility_id"], job["opened_date"])].append(job)

    battery_feeders = wells.groupby("facility_id")["power_feeder_id"].apply(set).to_dict()
    battery_area = wells.groupby("facility_id")["area"].first().to_dict()
    battery_field = wells.groupby("facility_id")["field_id"].first().to_dict()

    def events_for(battery: str, d: date) -> list:
        hits = []
        for _, e in events.iterrows():
            if not (e["start_time"].date() <= d <= e["end_time"].date()):
                continue
            touches = (
                (e["scope_type"] == "feeder" and e["scope_id"] in battery_feeders[battery])
                or (e["scope_type"] == "facility" and e["scope_id"] == battery)
                or (e["scope_type"] == "area" and e["scope_id"] == battery_area[battery])
                or (e["scope_type"] == "field" and e["scope_id"] == battery_field[battery])
            )
            # Crews talk about the weather even when it does no harm, but a postponed
            # shutdown never happened, so nobody writes about it.
            really_there = bool(e.get("affects_wells", True)) or e["event_type"] == "weather"
            if touches and really_there:
                hits.append(e)
        return hits

    rows = []
    for battery in sorted(wells["facility_id"].unique()):
        for offset in range(days):
            d = start + timedelta(days=offset)
            day_events = events_for(battery, d)
            for crew in ("day", "night"):
                if rng.random() >= NOTE_SHARE:
                    continue
                frags, mentioned = _shift_fragments(
                    writer, battery, d, crew, stops, chokes, tests, jobs, day_events, rng)
                rows.append({
                    "timestamp": _shift_time(d, crew, rng),
                    "crew": crew,
                    "facility_id": battery,
                    "text": writer.compose(frags),
                    "about_wells": mentioned,   # helper only, never stored
                })
    return pd.DataFrame(rows).sort_values("timestamp").reset_index(drop=True)


def _shift_fragments(writer, battery, d, crew, stops, chokes, tests, jobs, day_events, rng):
    """Pick what this crew mentions: real happenings first, then routine filler."""
    frags, mentioned = [], []
    bref = writer.battery_ref(battery)

    # Things that happen in daylight are written up by the day crew.
    if crew == "day":
        for c in chokes.get((battery, d), []):
            if rng.random() < 0.9:
                frags.append(writer.fragment("choke_change", well=writer.well_ref(c.well_id),
                                             choke=c.new_choke, old_choke=c.old_choke))
                mentioned.append(c.well_id)
        for well_id in tests.get((battery, d), []):
            if rng.random() < 0.3:
                frags.append(writer.fragment("test", well=writer.well_ref(well_id)))
                mentioned.append(well_id)
        for job in jobs.get((battery, d), []):
            if rng.random() < 0.4:
                target = job["well_id"] if isinstance(job["well_id"], str) else None
                frags.append(writer.fragment("maintenance", battery=bref,
                                             well=writer.well_ref(target) if target else bref))
                if target:
                    mentioned.append(target)

    for well_id, hours in stops.get((battery, d), [])[:2]:
        if rng.random() < 0.5:
            frags.append(writer.fragment("routine_stop", well=writer.well_ref(well_id),
                                         hours=max(1, round(hours))))
            mentioned.append(well_id)

    for e in day_events:
        if rng.random() >= 0.8:
            continue
        kind = e["event_type"]
        if kind == "power_outage":
            frags.append(writer.fragment("power_blip", feeder=e["scope_id"].split("-")[1],
                                         time=e["start_time"].strftime("%H%M")))
        elif kind == "planned_shutdown":
            frags.append(writer.fragment("planned_shutdown", battery=bref))
        elif kind == "weather":
            situation = {"Hard freeze warning": "weather_cold",
                         "Heat advisory": "weather_heat"}.get(e["description"], "weather_storm")
            frags.append(writer.fragment(situation))
        elif kind == "curtailment":
            frags.append(writer.fragment("curtailment"))

    if not frags or rng.random() < 0.5:
        frags.insert(0, writer.fragment("routine", battery=bref))
    if rng.random() < 0.5:
        frags.append(writer.fragment("hauling", loads=int(rng.integers(1, 6))))
    if rng.random() < 0.2:
        any_well = rng.choice(writer.by_battery[battery])
        frags.append(writer.fragment("chemicals", well=writer.well_ref(any_well), battery=bref))
    if rng.random() < 0.04:
        any_well = rng.choice(writer.by_battery[battery])
        frags.append(writer.fragment("vague", well=writer.well_ref(any_well)))
    if rng.random() < 0.3:
        any_well = rng.choice(writer.by_battery[battery])
        frags.append(writer.fragment("closing", well=writer.well_ref(any_well)))
    return frags[:5], mentioned


def number_notes(notes: pd.DataFrame, pinned: dict | None = None) -> pd.DataFrame:
    """Give notes IDs in time order (N-0001 ...), keeping IDs the docs quote.

    pinned maps a row index (in the input) to the ID it must have, such as N-2231.
    """
    out = notes.copy()
    out["_orig"] = out.index
    out = out.sort_values("timestamp", kind="stable").reset_index(drop=True)
    out["note_id"] = [f"N-{i:04d}" for i in range(1, len(out) + 1)]
    for orig, wanted in (pinned or {}).items():
        mine = out.index[out["_orig"] == orig]
        holder = out.index[out["note_id"] == wanted]
        if len(mine) and len(holder):
            out.loc[[mine[0], holder[0]], "note_id"] = out.loc[[holder[0], mine[0]], "note_id"].to_numpy()
    return out[["note_id", "timestamp", "crew", "facility_id", "text"]]
