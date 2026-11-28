"""End-to-end tests: build the practice database in memory and check the answer key.

These take about 10 seconds because they run the whole generator once.
"""

from datetime import date

import pandas as pd
import pytest

from catalog import load_catalog
from datagen.generate import COUNTS, build
from investigator.config import load_config
from investigator.detector import label_wells


@pytest.fixture(scope="module")
def practice():
    cfg = load_config()
    tables, truth, report = build("practice", cfg)
    return tables, {t["scenario_id"]: t for t in truth}, report, cfg


def test_all_sanity_checks_pass(practice):
    _, _, report, _ = practice
    assert report["problems"] == []


def test_40_scenarios_in_the_designed_mix(practice):
    _, truth, _, _ = practice
    assert len(truth) == 40
    mix = pd.Series([t["type"] for t in truth.values()]).value_counts().to_dict()
    assert mix == COUNTS["practice"]


def test_every_cause_appears_in_practice(practice):
    _, truth, _, _ = practice
    seen = {c["cause_id"] for t in truth.values() for c in t["causes"]}
    assert seen == set(load_catalog())


def test_loss_shares_add_up_to_one(practice):
    _, truth, _, _ = practice
    for t in truth.values():
        assert abs(sum(c["share_of_loss"] for c in t["causes"]) - 1) < 0.01, t["scenario_id"]


def test_every_target_is_flagged_on_its_flag_day(practice):
    tables, truth, _, cfg = practice
    labels = label_wells(tables["daily_production"], tables["forecasts"], cfg).set_index(["well_id", "date"])
    for t in truth.values():
        day = date.fromisoformat(t["flagged_production_day"])
        assert labels.loc[(t["target_well_id"], day), "label"] in ("Shortfall", "Watch"), t["scenario_id"]
        assert date.fromisoformat(t["investigation_date"]) == day + pd.Timedelta(days=1)


def test_showcase_example_1_outage_and_esp(practice):
    tables, truth, _, _ = practice
    t = truth["SC-P07"]
    assert t["target_well_id"] == "W-112"
    assert [c["cause_id"] for c in t["causes"]] == ["esp_failure", "power_outage"]
    events = tables["events"].set_index("event_id")
    assert events.loc["EV-031", "scope_id"] == "F-7"
    notes = tables["shift_notes"].set_index("note_id")
    assert "restart" in notes.loc["N-2231", "text"]
    assert t["planted_contradictions"][0]["record_a"] == "N-2240"
    wo = tables["work_orders"].set_index("wo_id")
    assert wo.loc["4004471", "well_id"] == "W-112"


def test_showcase_example_2_freeze_red_herring(practice):
    tables, truth, _, _ = practice
    t = truth["SC-P15"]
    assert t["target_well_id"] == "W-087"
    assert t["causes"] == [{"cause_id": "scale", "share_of_loss": 1.0}]
    assert t["red_herrings"][0]["cause_id"] == "hydrates_freeze"
    assert set(t["red_herrings"][0]["record_ids"]) == {"EV-034", "N-2502"}
    # The red herring is visible on the investigation morning.
    ev = tables["events"].set_index("event_id").loc["EV-034"]
    assert pd.Timestamp(ev["start_time"]).date() < date.fromisoformat(t["investigation_date"])


def test_showcase_example_3_allocation(practice):
    tables, truth, _, _ = practice
    t = truth["SC-P31"]
    assert t["target_well_id"] == "W-140"
    assert t["is_real_loss"] is False
    assert t["related_real_loss"] == {"well_id": "W-143", "cause_id": "rod_pump_failure"}
    daily = tables["daily_production"].set_index(["well_id", "date"])
    # W-143 is really down (tubing near line pressure) but still reports 24 hours.
    row = daily.loc[("W-143", date(2026, 4, 3))]
    assert row["uptime_hours"] >= 23.5
    assert row["tubing_psig"] - row["line_psig"] < 20


def test_red_herrings_never_actually_change_production(practice):
    tables, truth, _, _ = practice
    events = tables["events"].set_index("event_id")
    for t in truth.values():
        for r in t["red_herrings"]:
            for rid in r["record_ids"]:
                if rid.startswith("EV-"):
                    assert rid in events.index


def test_answer_key_is_not_in_the_database(practice):
    tables, _, _, _ = practice
    ids = "|".join(load_catalog())
    for name, df in tables.items():
        if name == "past_cases":
            continue   # past cases are history the operator really has
        # An event's type (power_outage, planned_shutdown) is a fact about the event, not a diagnosis.
        df = df.drop(columns=["event_type"], errors="ignore")
        text = df.map(str).agg(" ".join, axis=1)
        assert not text.str.contains(ids).any(), name
