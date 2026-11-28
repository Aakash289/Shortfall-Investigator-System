"""Tests for well tests, background work orders and background events."""

from datetime import date

import pandas as pd
import pytest

from datagen.production import draw_well_params, simulate_true_production
from datagen.records import (
    apply_background_events, background_events, background_work_orders,
    measure_well_tests, number_well_tests, number_work_orders,
    schedule_well_tests, to_events_table,
)
from datagen.world import build_world

START, DAYS, SEED = date(2026, 1, 1), 180, 42


@pytest.fixture(scope="module")
def base():
    wells = build_world(7)
    params = draw_well_params(wells, SEED)
    frame, _ = simulate_true_production(wells, params, START, DAYS, SEED)
    return wells, frame


@pytest.fixture(scope="module")
def tests_table(base):
    wells, frame = base
    sched = schedule_well_tests(wells, START, DAYS, SEED)
    return number_well_tests(measure_well_tests(sched, frame, SEED))


def test_about_1800_well_tests(tests_table):
    assert 1600 < len(tests_table) < 2100
    assert tests_table["test_id"].is_unique


def test_every_well_tested_at_least_monthly(tests_table):
    gaps = (tests_table.sort_values("test_date").groupby("well_id")["test_date"]
            .apply(lambda s: pd.Series(s).diff().dt.days.max()))
    assert gaps.max() <= 36


def test_about_three_percent_invalid(tests_table):
    invalid = ~tests_table["is_valid"]
    assert 0.01 < invalid.mean() < 0.06
    assert (tests_table.loc[invalid, "duration_hours"] < 20).all()


def test_tests_measure_close_to_true_rate(tests_table, base):
    _, frame = base
    t = tests_table[tests_table["is_valid"]].merge(
        frame, left_on=["well_id", "test_date"], right_on=["well_id", "date"])
    full_day = t[t["uptime_hours"] == 24]
    ratio = full_day["oil_bbl_d"] / full_day["oil_bbl"]
    assert abs(ratio.median() - 1) < 0.01


def test_pinned_tests_match_the_docs(tests_table):
    by_id = tests_table.set_index("test_id")
    assert by_id.loc["WT-0912", "well_id"] == "W-112"
    assert by_id.loc["WT-0912", "test_date"] == date(2026, 3, 2)
    assert by_id.loc["WT-1377", "well_id"] == "W-140"
    assert by_id.loc["WT-1377", "test_date"] == date(2026, 3, 28)
    assert by_id.loc["WT-0912", "is_valid"]


def test_background_work_orders(base):
    wells, _ = base
    wo = number_work_orders(background_work_orders(wells, START, DAYS, SEED))
    assert 400 < len(wo) < 520
    assert wo["wo_id"].str.fullmatch(r"\d{7}").all()
    assert set(wo["wo_type"]) == {"preventive", "corrective"}
    assert (wo.loc[wo["status"] == "closed", "closed_date"].notna()).all()
    # Descriptions describe work, never a diagnosis.
    assert not wo["description"].str.contains("CAUSE", case=False).any()


def test_background_events_mix(base):
    wells, _ = base
    ev = background_events(wells, START, DAYS, SEED)
    counts = ev["event_type"].value_counts()
    assert counts["power_outage"] == 20
    assert counts["planned_shutdown"] == 6
    assert counts["weather"] == 13
    assert counts["curtailment"] == 3
    # Freeze warnings only in January and February.
    freezes = ev[ev["description"] == "Hard freeze warning"]
    assert (freezes["start_time"].dt.month <= 2).all()


def test_planned_shutdown_stops_the_battery(base):
    wells, frame = base
    ev = background_events(wells, START, DAYS, SEED)
    after = apply_background_events(frame, wells, ev)
    ctb09 = wells.loc[wells["facility_id"] == "CTB-09", "well_id"]
    # EV-028 runs 03/10 06:00 to 03/11 18:00: the first day fully down, the second half down.
    first = after[(after["well_id"].isin(ctb09)) & (after["date"] == date(2026, 3, 10))]
    second = after[(after["well_id"].isin(ctb09)) & (after["date"] == date(2026, 3, 11))]
    assert (first["uptime_hours"] < 1).all()
    assert first["oil_bbl"].sum() < 1
    assert (second["uptime_hours"] <= 12.0).all()


def test_postponed_shutdown_and_freeze_warnings_change_nothing(base):
    wells, frame = base
    ev = background_events(wells, START, DAYS, SEED)
    only_harmless = ev[~ev["affects_wells"]]
    after = apply_background_events(frame, wells, only_harmless)
    pd.testing.assert_frame_equal(after, frame)


def test_event_ids_follow_time_and_keep_ev028(base):
    wells, _ = base
    ev = to_events_table(background_events(wells, START, DAYS, SEED),
                         pinned={("CTB-09", date(2026, 3, 10)): "EV-028"})
    assert ev["event_id"].is_unique
    row = ev[ev["event_id"] == "EV-028"].iloc[0]
    assert row["scope_id"] == "CTB-09" and row["event_type"] == "planned_shutdown"
