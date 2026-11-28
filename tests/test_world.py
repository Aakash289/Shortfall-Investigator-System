"""Tests for the world generator. They check the layout matches the Phase 3 design."""

import pandas as pd
import pytest

from datagen.world import ANCHORS, build_facilities, build_world


@pytest.fixture(scope="module")
def wells() -> pd.DataFrame:
    return build_world(seed=7)


def test_300_unique_wells(wells):
    assert len(wells) == 300
    assert wells["well_id"].is_unique
    assert wells["well_name"].is_unique
    assert wells["api_number"].is_unique


def test_oil_and_gas_split(wells):
    counts = wells["well_type"].value_counts()
    assert counts["oil"] == 180
    assert counts["gas"] == 120


def test_lift_mix_matches_design(wells):
    mix = wells.groupby(["well_type", "lift_type"]).size().to_dict()
    assert mix == {
        ("oil", "esp"): 70, ("oil", "rod_pump"): 75, ("oil", "gas_lift"): 35,
        ("gas", "natural_flow"): 100, ("gas", "gas_lift"): 20,
    }


def test_each_battery_has_25_wells_and_spans_two_feeders(wells):
    per_battery = wells.groupby("facility_id")
    assert (per_battery.size() == 25).all()
    assert (per_battery["power_feeder_id"].nunique() == 2).all()


def test_only_red_mesa_is_allocated(wells):
    allocated = wells.loc[~wells["is_metered"], "field_id"].unique().tolist()
    assert allocated == ["Red Mesa"]
    assert (~wells["is_metered"]).sum() == 100


def test_anchor_wells_are_pinned(wells):
    by_id = wells.set_index("well_id")
    for a in ANCHORS:
        row = by_id.loc[a.well_id]
        assert row["well_name"] == a.well_name
        assert row["api_number"] == a.api_number
        assert row["facility_id"] == a.battery
        assert row["well_type"] == a.well_type
        assert row["lift_type"] == a.lift_type
        if a.feeder:
            assert row["power_feeder_id"] == a.feeder


def test_api_numbers_use_texas_format(wells):
    assert wells["api_number"].str.match(r"^42-(301|389|475)-\d{5}$").all()


def test_same_seed_gives_same_world():
    assert build_world(seed=7).equals(build_world(seed=7))


def test_facilities_table():
    facilities = build_facilities()
    assert len(facilities) == 12
    assert set(facilities.loc[~facilities["is_metered"], "facility_id"]) == {
        "CTB-05", "CTB-06", "CTB-07", "CTB-08"}
