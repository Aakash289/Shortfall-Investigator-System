"""Tests for the forecasts table."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from datagen.forecasts import build_forecasts, current_forecast
from datagen.production import draw_well_params, simulate_true_production
from datagen.world import build_world

START, DAYS, SEED = date(2026, 1, 1), 180, 42


@pytest.fixture(scope="module")
def setup():
    wells = build_world(7)
    params = draw_well_params(wells, SEED)
    frame, _ = simulate_true_production(wells, params, START, DAYS, SEED)
    forecasts, kinds = build_forecasts(wells, params, START, DAYS, SEED)
    current = current_forecast(forecasts)
    joined = frame.merge(current, on=["well_id", "date"])
    joined["boe"] = joined["oil_bbl"] + joined["gas_mcf"] / 6
    joined["fboe"] = joined["forecast_oil_bbl"] + joined["forecast_gas_mcf"] / 6
    joined["gap"] = (joined["fboe"] - joined["boe"]) / joined["fboe"]
    joined["kind"] = joined["well_id"].map(kinds)
    return forecasts, kinds, joined


def gap_by_kind(joined, kind, month):
    rows = joined[(joined["kind"] == kind) & (pd.to_datetime(joined["date"]).dt.month == month)]
    return rows.groupby("well_id")["gap"].mean()


def test_counts_of_each_forecast_kind(setup):
    _, kinds, _ = setup
    counts = kinds.value_counts()
    assert counts["stale"] == 25
    assert counts["type_curve"] == 5
    assert counts["reforecast"] == 5
    assert counts["good"] == 265


def test_good_forecasts_track_actual(setup):
    _, _, joined = setup
    gaps = gap_by_kind(joined, "good", 3)
    # Good forecasts stay within a few percent of actual on average.
    assert gaps.abs().median() < 0.04


def test_stale_gap_grows_over_time(setup):
    _, _, joined = setup
    jan = gap_by_kind(joined, "stale", 1)
    jun = gap_by_kind(joined, "stale", 6)
    assert (jun > jan).mean() > 0.9
    assert jun.median() > 0.05


def test_type_curve_is_too_high_from_the_start(setup):
    _, _, joined = setup
    jan = gap_by_kind(joined, "type_curve", 1)
    assert (jan > 0.10).all()


def test_reforecast_closes_the_gap_in_april(setup):
    _, _, joined = setup
    march = gap_by_kind(joined, "reforecast", 3)
    may = gap_by_kind(joined, "reforecast", 5)
    assert march.median() > may.median() + 0.03


def test_one_current_forecast_per_well_per_day(setup):
    forecasts, _, _ = setup
    current = current_forecast(forecasts)
    assert len(current) == 300 * 180
    assert not current.duplicated(["well_id", "date"]).any()


def test_doc_example_wells(setup):
    forecasts, kinds, _ = setup
    assert kinds["W-233"] == "stale"
    for well in ["W-112", "W-087", "W-140", "W-143"]:
        assert kinds[well] == "good"
    w112 = forecasts[(forecasts["well_id"] == "W-112") & (forecasts["date"] == date(2026, 3, 14))]
    assert 185 < w112["forecast_oil_bbl"].iat[0] < 215
    stale_created = forecasts.loc[forecasts["well_id"] == "W-233", "created_date"].iat[0]
    assert stale_created == date(2025, 2, 10)
