"""Tests for the production simulator, sensor problems and allocation."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from datagen.production import (
    allocate, apply_sensor_problems, battery_totals, draw_well_params,
    simulate_true_production, to_daily_production,
)
from datagen.world import build_world

START, DAYS, SEED = date(2026, 1, 1), 180, 42


@pytest.fixture(scope="module")
def world():
    return build_world(seed=7)


@pytest.fixture(scope="module")
def true_frame(world):
    params = draw_well_params(world, SEED)
    frame, changes = simulate_true_production(world, params, START, DAYS, SEED)
    return frame, changes


def simple_tests(frame: pd.DataFrame) -> pd.DataFrame:
    """Stand-in well tests for these unit tests: one every 30 days, true rate, all valid."""
    f = frame.copy()
    f["day"] = (pd.to_datetime(f["date"]) - pd.Timestamp(START)).dt.days
    picked = f[f["day"] % 30 == 0]
    hours = picked["uptime_hours"] / 24
    return pd.DataFrame({
        "well_id": picked["well_id"], "test_date": picked["date"],
        "oil_bbl_d": picked["oil_bbl"] / hours, "gas_mcf_d": picked["gas_mcf"] / hours,
        "water_bbl_d": picked["water_bbl"] / hours, "is_valid": True,
    })


def test_one_row_per_well_per_day(true_frame):
    frame, _ = true_frame
    assert len(frame) == 300 * 180
    assert not frame.duplicated(["well_id", "date"]).any()


def test_oil_well_rates_are_realistic(true_frame, world):
    frame, _ = true_frame
    oil_wells = world.loc[world["well_type"] == "oil", "well_id"]
    median_oil = frame[frame["well_id"].isin(oil_wells)].groupby("well_id")["oil_bbl"].median()
    # Most oil wells should sit in the 50 to 400 bbl/d band from the design.
    in_band = median_oil.between(30, 500).mean()
    assert in_band > 0.9


def test_gas_well_rates_are_realistic(true_frame, world):
    frame, _ = true_frame
    gas_wells = world.loc[world["well_type"] == "gas", "well_id"]
    median_gas = frame[frame["well_id"].isin(gas_wells)].groupby("well_id")["gas_mcf"].median()
    assert median_gas.between(300, 5000).mean() > 0.9


def test_every_well_declines_naturally(true_frame):
    frame, _ = true_frame
    f = frame.assign(boe=frame["oil_bbl"] + frame["gas_mcf"] / 6)
    first = f[f["date"] < date(2026, 1, 15)].groupby("well_id")["boe"].mean()
    last = f[f["date"] > date(2026, 6, 15)].groupby("well_id")["boe"].mean()
    # Natural decline: almost every well makes less at the end than at the start.
    assert (last < first).mean() > 0.95


def test_tubing_sits_above_line_pressure(true_frame):
    frame, _ = true_frame
    assert (frame["tubing_psig"] > frame["line_psig"]).mean() > 0.99


def test_routine_stops_are_about_four_percent(true_frame):
    frame, _ = true_frame
    stopped = (frame["uptime_hours"] < 24).mean()
    assert 0.03 < stopped < 0.05


def test_choke_changes_are_recorded_and_applied(true_frame):
    frame, changes = true_frame
    assert len(changes) > 30
    c = changes[0]
    row = frame[(frame["well_id"] == c.well_id) & (frame["date"] == c.date)]
    assert int(row["choke_64ths"].iat[0]) == c.new_choke


def test_same_seed_same_production(world):
    params = draw_well_params(world, SEED)
    a, _ = simulate_true_production(world, params, START, DAYS, SEED)
    b, _ = simulate_true_production(world, params, START, DAYS, SEED)
    pd.testing.assert_frame_equal(a, b)


def test_sensor_problems_blank_a_few_readings(true_frame):
    frame, _ = true_frame
    out = apply_sensor_problems(frame, SEED)
    missing = out["tubing_psig"].isna().mean()
    assert 0.002 < missing < 0.01


def test_allocation_matches_battery_total_at_red_mesa(true_frame, world):
    frame, _ = true_frame
    totals = battery_totals(frame, world, SEED)
    allocated = allocate(frame, world, simple_tests(frame), totals)
    red_mesa = allocated[allocated["facility_id"] == "CTB-06"]
    summed = red_mesa.groupby("date")["oil_bbl"].sum()
    measured = totals[totals["facility_id"] == "CTB-06"].set_index("date")["oil_bbl"]
    np.testing.assert_allclose(summed.to_numpy(), measured.loc[summed.index].to_numpy(), rtol=1e-6)


def test_metered_wells_keep_their_own_volumes(true_frame, world):
    frame, _ = true_frame
    totals = battery_totals(frame, world, SEED)
    allocated = allocate(frame, world, simple_tests(frame), totals)
    w112_true = frame[frame["well_id"] == "W-112"]["oil_bbl"].to_numpy()
    w112_out = allocated[allocated["well_id"] == "W-112"]["oil_bbl"].to_numpy()
    np.testing.assert_allclose(w112_true, w112_out)
    assert not allocated.loc[allocated["well_id"] == "W-112", "is_allocated"].any()
    assert allocated.loc[allocated["well_id"] == "W-140", "is_allocated"].all()


def test_unreported_downtime_makes_neighbours_look_short(true_frame, world):
    """The allocation trap from example 3: W-143 stops but still reports 24 hours."""
    frame, _ = true_frame
    f = frame.copy()
    down = (f["well_id"] == "W-143") & (f["date"] >= date(2026, 4, 2)) & (f["date"] <= date(2026, 4, 5))
    f.loc[down, ["oil_bbl", "gas_mcf", "water_bbl"]] = 0.0   # true volume is zero
    f.loc[down, "uptime_hours"] = 0.0                         # truly stopped...
    # ...but uptime_reported stays at 24, so allocation still credits W-143.
    totals = battery_totals(f, world, SEED)
    allocated = allocate(f, world, simple_tests(frame), totals)
    day = allocated[(allocated["date"] == date(2026, 4, 3)) & (allocated["facility_id"] == "CTB-06")]
    w140 = day.set_index("well_id").loc["W-140", "oil_bbl"]
    w140_true = f[(f["well_id"] == "W-140") & (f["date"] == date(2026, 4, 3))]["oil_bbl"].iat[0]
    w143 = day.set_index("well_id").loc["W-143", "oil_bbl"]
    assert w140 < w140_true          # the healthy well looks short
    assert w143 > 0                  # the down well is still credited with oil


def test_daily_production_has_dictionary_columns(true_frame, world):
    frame, _ = true_frame
    totals = battery_totals(frame, world, SEED)
    table = to_daily_production(allocate(frame, world, simple_tests(frame), totals))
    assert list(table.columns) == [
        "record_id", "well_id", "date", "oil_bbl", "gas_mcf", "water_bbl",
        "tubing_psig", "casing_psig", "line_psig", "choke_64ths", "uptime_hours", "is_allocated"]
    assert table["record_id"].is_unique
    assert table["record_id"].iat[0].startswith("P-")


def test_anchor_wells_match_the_doc_examples(true_frame):
    frame, _ = true_frame
    def week_median(well_id, end):
        rows = frame[(frame["well_id"] == well_id)
                     & (frame["date"] > end - pd.Timedelta(days=7)) & (frame["date"] <= end)]
        return rows["oil_bbl"].median()
    # A week's median sits close to the rates quoted in the docs (single days are noisy).
    assert 185 < week_median("W-112", date(2026, 3, 13)) < 215
    assert 165 < week_median("W-140", date(2026, 4, 1)) < 195
    assert 620 < week_median("W-143", date(2026, 4, 1)) < 690
