"""Write the forecasts table: expected volume per well per day.

Plain words: this module plays the reservoir engineers. For most wells it writes
a good forecast, fitted to the well's own decline with a small fitting error.
For a few wells it deliberately writes a bad one, because bad forecasts are a
real and common source of "shortfalls" that are not real losses:

  good         about 265 wells. Annual budget forecast made 12/15/2025.
  stale        about 25 older wells. Made in early 2025 with a decline that is
               too gentle and never updated, so the gap to actual grows slowly.
  type_curve   about 5 young wells. A generic area curve 15% to 30% too high.
  reforecast   about 5 wells. The budget forecast was 5% to 10% high, and a
               corrected version was issued on 04/01/2026.

The forecast never sees the daily noise, routine stops or planted problems.
It only knows each well's smooth decline, which is all a real forecast knows.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from datagen.production import hyperbolic_rate

BUDGET_VERSION, BUDGET_CREATED = "v2025-12", date(2025, 12, 15)
STALE_VERSION, STALE_CREATED = "v2025-02", date(2025, 2, 10)
TYPE_CURVE_VERSION = "v2025-07"
REFORECAST_VERSION, REFORECAST_CREATED = "v2026-04", date(2026, 4, 1)

# Wells used in the docs and demo. W-233 is the stale example in the Phase 3 doc;
# the example scenario wells must have good forecasts so their stories stay clean.
FORCED_STALE = ("W-233",)
PROTECTED = ("W-112", "W-087", "W-140", "W-143", "W-221")

# Planning assumes a little routine downtime, so forecasts sit about 1% under a full day.
FORECAST_UPTIME = 0.99


def choose_forecast_kinds(wells: pd.DataFrame, seed: int,
                          n_stale: int = 25, n_type_curve: int = 5, n_reforecast: int = 5
                          ) -> pd.Series:
    """Decide which wells get which kind of forecast. Returns a Series indexed by well_id."""
    rng = np.random.default_rng(seed + 10)
    first = pd.to_datetime(wells.set_index("well_id")["first_production_date"])
    kinds = pd.Series("good", index=first.index)

    old = [w for w in first.index[first < "2025-01-01"] if w not in PROTECTED]
    young = [w for w in first.index[first > "2025-06-01"] if w not in PROTECTED]

    stale = list(FORCED_STALE) + [w for w in rng.permutation(old) if w not in FORCED_STALE]
    stale = stale[:n_stale]
    kinds[stale] = "stale"

    type_curve = [w for w in rng.permutation(young)][:n_type_curve]
    kinds[type_curve] = "type_curve"

    remaining = [w for w in rng.permutation(kinds.index[kinds == "good"]) if w not in PROTECTED]
    kinds[remaining[:n_reforecast]] = "reforecast"
    return kinds


def _phase_columns(w: pd.DataFrame, rate: np.ndarray) -> dict[str, np.ndarray]:
    """Turn a main-phase rate into expected oil, gas and water, the way planners do."""
    is_oil = (w["well_type"] == "oil").to_numpy()[:, None]
    gor = w["gor_start"].to_numpy()[:, None]
    wc = w["wc_start"].to_numpy()[:, None]
    cond = w["cond_per_mmcf"].to_numpy()[:, None]
    wat = w["water_per_mmcf"].to_numpy()[:, None]
    return {
        "forecast_oil_bbl": np.where(is_oil, rate, rate / 1000 * cond),
        "forecast_gas_mcf": np.where(is_oil, rate * gor, rate),
        "forecast_water_bbl": np.where(is_oil, rate * wc / (1 - wc), rate / 1000 * wat),
    }


def _frame(w: pd.DataFrame, dates: pd.DatetimeIndex, cols: dict[str, np.ndarray],
           version: str, created: list[date] | date, method: str) -> pd.DataFrame:
    n_days = len(dates)
    created_col = (np.repeat(created, n_days) if isinstance(created, list)
                   else np.full(len(w) * n_days, created, dtype=object))
    out = pd.DataFrame({
        "well_id": np.repeat(w["well_id"].to_numpy(), n_days),
        "date": np.tile(dates.date, len(w)),
        **{k: v.ravel() for k, v in cols.items()},
        "forecast_version": version,
        "created_date": created_col,
        "method": method,
    })
    return out


def build_forecasts(wells: pd.DataFrame, params: pd.DataFrame, start: date, days: int,
                    seed: int) -> tuple[pd.DataFrame, pd.Series]:
    """Return the forecasts table and the hidden kind of forecast each well got."""
    rng = np.random.default_rng(seed + 11)
    dates = pd.date_range(start, periods=days, freq="D")
    w = wells.merge(params, on="well_id").reset_index(drop=True)
    kinds = choose_forecast_kinds(wells, seed).reindex(w["well_id"]).to_numpy()

    first_prod = pd.to_datetime(w["first_production_date"]).to_numpy()
    t_years = np.clip(((dates.to_numpy()[None, :] - first_prod[:, None])
                       / np.timedelta64(1, "D")) / 365.25, 0, None)
    qi, di, b = (w[c].to_numpy()[:, None] for c in ("qi", "di", "b"))
    true_shape = hyperbolic_rate(qi, di, b, t_years)

    # Good fit: small error in level (about 1%) and decline speed (about 1.5%),
    # which keeps a good forecast within a few percent of the well over the window.
    fit_qi = qi * rng.normal(1.0, 0.01, (len(w), 1))
    fit_di = di * rng.normal(1.0, 0.015, (len(w), 1))
    good = hyperbolic_rate(fit_qi, fit_di, b, t_years) * FORECAST_UPTIME

    # Stale: decline flattened, so the forecast falls more slowly than the well does.
    # rate = rate_at_start * (true_ratio ** (1 - k)); a larger k means a staler forecast.
    k = rng.uniform(0.35, 0.8, (len(w), 1))
    ratio = true_shape / true_shape[:, :1]
    stale = true_shape[:, :1] * np.power(ratio, 1 - k) * FORECAST_UPTIME

    # Type curve: a generic curve 15% to 30% above what young wells actually do.
    type_curve = true_shape * rng.uniform(1.15, 1.30, (len(w), 1)) * FORECAST_UPTIME

    # Re-forecast: budget version 5% to 10% high, corrected version from 04/01/2026.
    budget_high = good * rng.uniform(1.05, 1.10, (len(w), 1))

    pieces = []
    for kind, rate, version, method in [
        ("good", good, BUDGET_VERSION, "hyperbolic"),
        ("stale", stale, STALE_VERSION, "hyperbolic"),
        ("type_curve", type_curve, TYPE_CURVE_VERSION, "type_curve"),
        ("reforecast", budget_high, BUDGET_VERSION, "hyperbolic"),
    ]:
        mask = kinds == kind
        if not mask.any():
            continue
        sub = w[mask].reset_index(drop=True)
        cols = _phase_columns(sub, rate[mask])
        if kind == "type_curve":
            created = list(pd.to_datetime(sub["first_production_date"]).dt.date)
        elif kind == "stale":
            created = STALE_CREATED
        else:
            created = BUDGET_CREATED
        pieces.append(_frame(sub, dates, cols, version, created, method))

    # The corrected version for re-forecast wells, valid from its creation date.
    mask = kinds == "reforecast"
    if mask.any():
        sub = w[mask].reset_index(drop=True)
        fixed = _frame(sub, dates, _phase_columns(sub, good[mask]),
                       REFORECAST_VERSION, REFORECAST_CREATED, "hyperbolic")
        pieces.append(fixed[fixed["date"] >= REFORECAST_CREATED])

    out = pd.concat(pieces, ignore_index=True)
    for col in ("forecast_oil_bbl", "forecast_gas_mcf", "forecast_water_bbl"):
        out[col] = out[col].round(1)
    out = out.sort_values(["well_id", "date", "created_date"]).reset_index(drop=True)
    return out, pd.Series(kinds, index=w["well_id"].to_numpy(), name="forecast_kind")


def current_forecast(forecasts: pd.DataFrame) -> pd.DataFrame:
    """One forecast per well per day: the latest version created on or before that day.

    This is the rule the investigator uses, kept here so tests can check it.
    """
    f = forecasts[forecasts["created_date"] <= forecasts["date"]]
    f = f.sort_values("created_date")
    return f.groupby(["well_id", "date"], as_index=False).last()
