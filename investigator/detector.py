"""Stage 0: the morning detector.

Plain words: every morning at 7:00 AM this compares each well's production for the
day that just closed with its forecast, and gives every well below forecast a label:

  Shortfall  gap over 10%, over twice the well's normal daily wobble, and over 20 boe/d
  Watch      a smaller gap, but below forecast 5 days in a row, or drifting down
             against forecast over the last 14 days
  Noise      a gap within the well's normal daily wobble

Gas is converted to barrels of oil equivalent (6 Mcf = 1 boe) so oil and gas wells
compare fairly. The detector does not judge whether a loss is real and does not
group wells. Those are stages 2 and 3.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from investigator.config import load_config

BOE_PER_MCF = 1 / 6


def current_forecast(forecasts: pd.DataFrame) -> pd.DataFrame:
    """One forecast per well per day: the latest version created on or before that day."""
    f = forecasts[pd.to_datetime(forecasts["created_date"]) <= pd.to_datetime(forecasts["date"])]
    f = f.sort_values("created_date")
    return f.groupby(["well_id", "date"], as_index=False).last()


def gap_table(production: pd.DataFrame, forecasts: pd.DataFrame) -> pd.DataFrame:
    """Actual vs forecast in boe/d for every well and day, with the gap as a share of forecast."""
    fc = current_forecast(forecasts)
    t = production.merge(fc, on=["well_id", "date"], how="inner")
    t["actual_boe"] = t["oil_bbl"] + t["gas_mcf"] * BOE_PER_MCF
    t["forecast_boe"] = t["forecast_oil_bbl"] + t["forecast_gas_mcf"] * BOE_PER_MCF
    t["lost_boe"] = t["forecast_boe"] - t["actual_boe"]
    t["gap"] = t["lost_boe"] / t["forecast_boe"].where(t["forecast_boe"] > 0)
    return t.sort_values(["well_id", "date"]).reset_index(drop=True)


def label_wells(production: pd.DataFrame, forecasts: pd.DataFrame,
                config: dict | None = None) -> pd.DataFrame:
    """Label every well on every day. Returns the gap table with a 'label' column.

    Wobble is each well's normal day-to-day scatter of actual vs forecast, measured
    over the previous 30 days, so a planted problem does not raise its own bar.
    """
    cfg = (config or load_config())["detector"]
    t = gap_table(production, forecasts)
    g = t.groupby("well_id")["gap"]
    # Typical scatter, judged on the median absolute change, so one bad day does not inflate it.
    t["wobble"] = g.transform(lambda s: s.diff().abs().shift(1).rolling(30, min_periods=10).median() * 1.25)
    t["wobble"] = t["wobble"].fillna(0.05)

    shortfall = ((t["gap"] > cfg["gap_pct"])
                 & (t["gap"] > cfg["wobble_multiple"] * t["wobble"])
                 & (t["lost_boe"] > cfg["min_boe_d"]))

    # Watch, rule 1: clearly below forecast (beyond the well's own wobble) several days running.
    clearly_below = (t["gap"] > np.maximum(0.04, t["wobble"])).astype(int)
    run = clearly_below.groupby(t["well_id"]).transform(
        lambda s: s.groupby((s != s.shift()).cumsum()).cumsum())
    # Watch, rule 2: over the last 14 days the average gap is over 5% and still widening.
    window = cfg["watch_window_days"]
    drift = g.transform(lambda s: s.rolling(window, min_periods=window).mean())
    slope = g.transform(lambda s: s.rolling(window, min_periods=window)
                        .apply(lambda x: np.polyfit(np.arange(len(x)), x, 1)[0], raw=True))
    watch = ((run >= cfg["watch_consecutive_days"])
             | ((drift > 0.05) & (slope > 0.003)))

    t["label"] = np.where(shortfall, "Shortfall",
                          np.where(watch & (t["gap"] > 0.03), "Watch",
                                   np.where(t["gap"] > 0, "Noise", "OK")))
    return t


def morning_list(labels: pd.DataFrame, production_day, wells: pd.DataFrame) -> pd.DataFrame:
    """The list an engineer sees for one production day: Shortfall and Watch wells, worst first."""
    day = labels[(labels["date"] == production_day) & labels["label"].isin(["Shortfall", "Watch", "Noise"])]
    day = day.merge(wells[["well_id", "well_name", "api_number", "facility_id", "power_feeder_id"]],
                    on="well_id")
    order = {"Shortfall": 0, "Watch": 1, "Noise": 2}
    day = day.assign(rank=day["label"].map(order)).sort_values(["rank", "lost_boe"], ascending=[True, False])
    cols = ["label", "well_id", "well_name", "api_number", "facility_id", "power_feeder_id",
            "forecast_boe", "actual_boe", "lost_boe", "gap"]
    return day[cols].reset_index(drop=True)
