"""Tests for stage 0, the morning detector, on small hand-made data."""

from datetime import date, timedelta

import pandas as pd

from investigator.detector import current_forecast, label_wells, morning_list

CFG = {"detector": {"gap_pct": 0.10, "wobble_multiple": 2.0, "min_boe_d": 20,
                    "watch_consecutive_days": 5, "watch_window_days": 14}}


def make(well_id, oil, forecast_oil, start=date(2026, 1, 1)):
    days = [start + timedelta(days=i) for i in range(len(oil))]
    prod = pd.DataFrame({"well_id": well_id, "date": days, "oil_bbl": oil, "gas_mcf": 0.0,
                         "water_bbl": 0.0, "uptime_hours": 24.0})
    fc = pd.DataFrame({"well_id": well_id, "date": days, "forecast_oil_bbl": forecast_oil,
                       "forecast_gas_mcf": 0.0, "forecast_water_bbl": 0.0,
                       "forecast_version": "v1", "created_date": date(2025, 12, 15), "method": "hyperbolic"})
    return prod, fc


def test_sudden_drop_is_a_shortfall():
    oil = [200 + (i % 3) for i in range(40)] + [60]
    prod, fc = make("W-1", oil, [200.0] * 41)
    labels = label_wells(prod, fc, CFG)
    assert labels.iloc[-1]["label"] == "Shortfall"


def test_small_wells_need_20_boe_lost():
    oil = [100 + (i % 3) for i in range(40)] + [85]          # 15% short but only 15 bbl
    prod, fc = make("W-2", oil, [100.0] * 41)
    labels = label_wells(prod, fc, CFG)
    assert labels.iloc[-1]["label"] != "Shortfall"


def test_slow_slide_becomes_watch_before_shortfall():
    oil = [200.0] * 30 + [200 * (1 - 0.006 * (i + 1)) for i in range(25)]
    prod, fc = make("W-3", oil, [200.0] * 55)
    labels = label_wells(prod, fc, CFG)["label"].tolist()
    first_watch = labels.index("Watch")
    first_short = labels.index("Shortfall") if "Shortfall" in labels else len(labels)
    assert first_watch < first_short


def test_latest_forecast_version_wins():
    prod, fc = make("W-4", [100.0] * 3, [150.0] * 3)
    newer = fc.copy()
    newer["forecast_oil_bbl"] = 100.0
    newer["forecast_version"] = "v2"
    newer["created_date"] = date(2026, 1, 2)
    current = current_forecast(pd.concat([fc, newer]))
    by_day = current.set_index("date")["forecast_oil_bbl"]
    assert by_day[date(2026, 1, 1)] == 150.0     # v2 did not exist yet
    assert by_day[date(2026, 1, 3)] == 100.0     # v2 applies from its creation date


def test_morning_list_orders_shortfalls_first():
    oil = [200 + (i % 3) for i in range(40)] + [60]
    prod, fc = make("W-1", oil, [200.0] * 41)
    labels = label_wells(prod, fc, CFG)
    wells = pd.DataFrame({"well_id": ["W-1"], "well_name": ["Test 1-1H"], "api_number": ["42-301-30001"],
                          "facility_id": ["CTB-01"], "power_feeder_id": ["F-6"]})
    listing = morning_list(labels, date(2026, 2, 10), wells)
    assert listing.iloc[0]["label"] == "Shortfall"
