"""Simulate daily production for every well, then measure and allocate it.

Plain words: this module plays the part of the oilfield itself. For each well it
draws hidden settings (how strong it started, how fast it declines, how noisy it
is), then produces 180 days of oil, gas, water, pressures, choke and uptime that
behave the way real wells do. Planted scenarios later change these TRUE numbers.

After scenarios are planted, two more steps turn true numbers into what an
operator actually sees:
  1. measurement problems (missing or stuck pressure sensors), and
  2. allocation at Red Mesa, where only the battery is metered and each well's
     volume is estimated from its last well test and reported hours on.

Nothing here knows about causes or scenarios. It only builds a healthy field.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Hidden per-well settings (never written to the database)
# ---------------------------------------------------------------------------

CASING_BASE = {"rod_pump": (20, 60), "esp": (150, 400), "gas_lift": (900, 1100)}
CHOKE_SIZES = np.array([16, 20, 24, 28, 32, 36, 40, 48])


def draw_well_params(wells: pd.DataFrame, seed: int) -> pd.DataFrame:
    """Draw the hidden settings that shape each well's production."""
    rng = np.random.default_rng(seed)
    n = len(wells)
    is_oil = (wells["well_type"] == "oil").to_numpy()

    p = pd.DataFrame({"well_id": wells["well_id"].to_numpy()})
    # Hyperbolic decline: starting rate qi, initial decline di (per year), curvature b.
    p["qi"] = np.where(is_oil, rng.uniform(300, 1200, n), rng.uniform(2000, 12000, n))
    p["di"] = rng.uniform(1.5, 3.0, n)
    p["b"] = rng.uniform(0.9, 1.3, n)
    p["noise_sd"] = rng.uniform(0.025, 0.05, n)
    # Oil wells: gas oil ratio (Mcf per bbl) and water cut, both drifting slowly up.
    p["gor_start"] = rng.uniform(1.5, 3.5, n)
    p["gor_drift"] = rng.uniform(0.0, 0.10, n)          # +0% to +10% over the period
    p["wc_start"] = rng.uniform(0.30, 0.75, n)
    p["wc_drift"] = rng.uniform(0.0, 0.04, n)           # +0 to +4 points over the period
    # Gas wells: condensate and water per million cubic feet of gas.
    p["cond_per_mmcf"] = rng.uniform(5, 25, n)
    p["water_per_mmcf"] = rng.uniform(10, 60, n)
    p["choke"] = rng.choice(CHOKE_SIZES, n)
    # Casing pressure base depends on lift type. Natural flow gas wells ride above tubing.
    lows = np.array([CASING_BASE.get(lt, (0, 0))[0] for lt in wells["lift_type"]])
    highs = np.array([CASING_BASE.get(lt, (0, 0))[1] for lt in wells["lift_type"]])
    p["casing_base"] = rng.uniform(lows, np.maximum(highs, lows + 1))
    p["casing_over_tubing"] = rng.uniform(30, 80, n)    # used for natural flow gas wells
    return _pin_anchor_rates(wells, p)


# Anchor wells used in the docs and demo produce the rates those examples quote,
# measured on the date given. Only the starting rate qi is scaled; the decline
# shape stays random, so these wells still behave like any other.
ANCHOR_RATES = {
    "W-112": ("2026-03-14", 200.0),   # oil bbl/d
    "W-087": ("2026-03-01", 175.0),   # oil bbl/d, before the planted scale slide starts
    "W-140": ("2026-04-01", 180.0),   # oil bbl/d
    "W-143": ("2026-04-01", 650.0),   # oil bbl/d, the battery's biggest well, so its unreported downtime shows
}


def _pin_anchor_rates(wells: pd.DataFrame, p: pd.DataFrame) -> pd.DataFrame:
    first_prod = wells.set_index("well_id")["first_production_date"]
    for well_id, (on_date, target) in ANCHOR_RATES.items():
        i = p.index[p["well_id"] == well_id]
        if len(i) == 0:
            continue
        i = i[0]
        t_years = (pd.Timestamp(on_date) - pd.Timestamp(first_prod[well_id])).days / 365.25
        rate_now = hyperbolic_rate(p.at[i, "qi"], p.at[i, "di"], p.at[i, "b"], t_years)
        p.at[i, "qi"] = p.at[i, "qi"] * target / rate_now
    return p


def draw_line_pressures(gathering_lines: list[str], dates: pd.DatetimeIndex,
                        seed: int) -> pd.DataFrame:
    """Line pressure per gathering line per day: 60 to 120 psig with slow drift."""
    rng = np.random.default_rng(seed + 1)
    t = np.arange(len(dates))
    rows = []
    for line in gathering_lines:
        base = rng.uniform(60, 120)
        phase = rng.uniform(0, 2 * np.pi)
        drift = 5 * np.sin(2 * np.pi * t / 90 + phase)
        values = base + drift + rng.normal(0, 2, len(t))
        rows.append(pd.DataFrame({"gathering_line_id": line, "date": dates, "line_psig": values}))
    return pd.concat(rows, ignore_index=True)


# ---------------------------------------------------------------------------
# True daily production
# ---------------------------------------------------------------------------

@dataclass
class ChokeChange:
    """A routine, explained choke change. Notes about it are written later."""
    well_id: str
    date: date
    old_choke: int
    new_choke: int


def hyperbolic_rate(qi: np.ndarray, di: np.ndarray, b: np.ndarray, t_years: np.ndarray) -> np.ndarray:
    """Arps hyperbolic decline: rate at time t (years since first production)."""
    return qi / np.power(1.0 + b * di * t_years, 1.0 / b)


def simulate_true_production(wells: pd.DataFrame, params: pd.DataFrame,
                             start: date, days: int, seed: int
                             ) -> tuple[pd.DataFrame, list[ChokeChange]]:
    """Build the true daily history for every well.

    Returns one row per well per day with true volumes, pressures, choke and uptime,
    plus the list of routine choke changes (so notes can explain them later).
    """
    rng = np.random.default_rng(seed + 2)
    dates = pd.date_range(start, periods=days, freq="D")
    w = wells.merge(params, on="well_id")
    n_wells, n_days = len(w), len(dates)

    # Grid of (well, day): each array below is shaped (wells, days).
    first_prod = pd.to_datetime(w["first_production_date"]).to_numpy()
    t_years = ((dates.to_numpy()[None, :] - first_prod[:, None])
               / np.timedelta64(1, "D")) / 365.25
    t_years = np.clip(t_years, 0, None)
    day_frac = np.arange(n_days)[None, :] / max(n_days - 1, 1)

    base_rate = hyperbolic_rate(w["qi"].to_numpy()[:, None], w["di"].to_numpy()[:, None],
                                w["b"].to_numpy()[:, None], t_years)

    # Daily noise: one shared wobble per well-day, so oil, gas and water move together.
    noise = np.exp(rng.normal(0, w["noise_sd"].to_numpy()[:, None], (n_wells, n_days)))

    # Routine short stops: about 4% of days lose 1 to 4 hours.
    uptime = np.full((n_wells, n_days), 24.0)
    stops = rng.random((n_wells, n_days)) < 0.04
    uptime[stops] -= rng.uniform(1, 4, stops.sum())

    # Choke: fixed per well, with a few routine changes each month across the field.
    choke = np.repeat(w["choke"].to_numpy()[:, None], n_days, axis=1).astype(float)
    choke_changes: list[ChokeChange] = []
    n_changes = int(10 * days / 30)
    for _ in range(n_changes):
        i = int(rng.integers(0, n_wells))
        d = int(rng.integers(10, n_days - 5))
        old = int(choke[i, d])
        step = int(rng.choice([-8, -4, 4]))
        new = int(np.clip(old + step, 12, 56))
        if new == old:
            continue
        choke[i, d:] = new
        choke_changes.append(ChokeChange(w["well_id"].iat[i], dates[d].date(), old, new))
    # A bigger choke lets a little more through; a smaller one holds the well back.
    choke_effect = np.sqrt(choke / w["choke"].to_numpy()[:, None])

    is_oil = (w["well_type"] == "oil").to_numpy()[:, None]
    rate = base_rate * noise * choke_effect * (uptime / 24.0)

    # Oil wells: oil is the main rate; gas from GOR, water from water cut.
    gor = w["gor_start"].to_numpy()[:, None] * (1 + w["gor_drift"].to_numpy()[:, None] * day_frac)
    wc = w["wc_start"].to_numpy()[:, None] + w["wc_drift"].to_numpy()[:, None] * day_frac
    oil_from_oil_well = rate
    gas_from_oil_well = rate * gor
    water_from_oil_well = rate * wc / (1 - wc)
    # Gas wells: gas is the main rate; condensate and water per MMcf.
    gas_from_gas_well = rate
    cond_from_gas_well = rate / 1000 * w["cond_per_mmcf"].to_numpy()[:, None]
    water_from_gas_well = rate / 1000 * w["water_per_mmcf"].to_numpy()[:, None]

    oil = np.where(is_oil, oil_from_oil_well, cond_from_gas_well)
    gas = np.where(is_oil, gas_from_oil_well, gas_from_gas_well)
    water = np.where(is_oil, water_from_oil_well, water_from_gas_well)

    # Pressures. Line pressure comes from the well's gathering line.
    lines = draw_line_pressures(sorted(w["gathering_line_id"].unique()), dates, seed)
    line_grid = (lines.pivot(index="gathering_line_id", columns="date", values="line_psig")
                 .loc[w["gathering_line_id"]].to_numpy())
    # Tubing sits above line pressure by an amount that grows with flow and a smaller choke.
    flow_term = np.where(is_oil, 4.95 * np.sqrt(oil + gas / 6.0), 6.7 * np.sqrt(gas))
    tubing = line_grid + flow_term * (32.0 / choke) + rng.normal(0, 2, (n_wells, n_days))
    natural_gas = (w["lift_type"] == "natural_flow").to_numpy()[:, None]
    casing = np.where(natural_gas,
                      tubing + w["casing_over_tubing"].to_numpy()[:, None],
                      w["casing_base"].to_numpy()[:, None]
                      * np.exp(rng.normal(0, 0.02, (n_wells, n_days))))

    frame = pd.DataFrame({
        "well_id": np.repeat(w["well_id"].to_numpy(), n_days),
        "date": np.tile(dates.date, n_wells),
        "oil_bbl": oil.ravel(),
        "gas_mcf": gas.ravel(),
        "water_bbl": water.ravel(),
        "tubing_psig": tubing.ravel(),
        "casing_psig": casing.ravel(),
        "line_psig": line_grid.ravel(),
        "choke_64ths": choke.ravel().astype(int),
        "uptime_hours": uptime.ravel(),
    })
    # Reported hours start equal to true hours. Scenarios such as unreported
    # downtime change only the reported value, which is what allocation uses.
    frame["uptime_reported"] = frame["uptime_hours"]
    return frame, choke_changes


# ---------------------------------------------------------------------------
# Measurement: sensor problems
# ---------------------------------------------------------------------------

def apply_sensor_problems(frame: pd.DataFrame, seed: int,
                          missing_rate: float = 0.005, stuck_rate: float = 0.002) -> pd.DataFrame:
    """Blank out some pressure readings and freeze others for 2 to 5 days."""
    rng = np.random.default_rng(seed + 3)
    out = frame.sort_values(["well_id", "date"]).reset_index(drop=True).copy()
    n = len(out)

    missing = rng.random(n) < missing_rate
    out.loc[missing, "tubing_psig"] = np.nan

    stuck_starts = np.flatnonzero(rng.random(n) < stuck_rate)
    for start in stuck_starts:
        length = int(rng.integers(2, 6))
        stop = min(start + length, n)
        same_well = out.loc[start:stop - 1, "well_id"] == out.at[start, "well_id"]
        rows = same_well[same_well].index
        out.loc[rows, "tubing_psig"] = out.at[start, "tubing_psig"]
    return out


# ---------------------------------------------------------------------------
# Measurement: battery totals and allocation
# ---------------------------------------------------------------------------

def battery_totals(frame: pd.DataFrame, wells: pd.DataFrame, seed: int) -> pd.DataFrame:
    """Measured totals per battery per day: sum of true volumes times a meter factor near 1."""
    rng = np.random.default_rng(seed + 4)
    merged = frame.merge(wells[["well_id", "facility_id"]], on="well_id")
    totals = (merged.groupby(["facility_id", "date"], as_index=False)
              [["oil_bbl", "gas_mcf", "water_bbl", "line_psig"]]
              .agg({"oil_bbl": "sum", "gas_mcf": "sum", "water_bbl": "sum", "line_psig": "mean"}))
    factors = {f: rng.normal(1.0, 0.01) for f in totals["facility_id"].unique()}
    meter = totals["facility_id"].map(factors)
    for col in ["oil_bbl", "gas_mcf", "water_bbl"]:
        totals[col] = totals[col] * meter
    totals = totals.rename(columns={"line_psig": "inlet_psig"})
    totals["compressor_status"] = "running"
    totals["record_id"] = ("F-" + totals["facility_id"].str.replace("-", "") + "-"
                           + pd.to_datetime(totals["date"]).dt.strftime("%Y%m%d"))
    return totals


def latest_valid_test(tests: pd.DataFrame, well_ids: pd.Series, dates: pd.Series) -> pd.DataFrame:
    """For each (well, date), the most recent valid well test on or before that date."""
    valid = tests[tests["is_valid"]].sort_values("test_date")
    query = pd.DataFrame({"well_id": well_ids.to_numpy(), "date": pd.to_datetime(dates.to_numpy())})
    query = query.sort_values("date")
    valid = valid.assign(test_date=pd.to_datetime(valid["test_date"]))
    matched = pd.merge_asof(query, valid, left_on="date", right_on="test_date",
                            by="well_id", direction="backward")
    return matched


def allocate(frame: pd.DataFrame, wells: pd.DataFrame, tests: pd.DataFrame,
             totals: pd.DataFrame) -> pd.DataFrame:
    """Replace true volumes with allocated volumes for wells without their own meter.

    For each battery and day:
      theoretical = last valid test rate x reported hours / 24
      allocated   = theoretical x (battery measured total / sum of theoretical)
    Metered wells keep their measured (true) volumes.
    """
    out = frame.merge(wells[["well_id", "facility_id", "is_metered"]], on="well_id")
    out["is_allocated"] = ~out["is_metered"]
    alloc = out[out["is_allocated"]].copy()
    if alloc.empty:
        return out.drop(columns=["is_metered"])

    test = latest_valid_test(tests, alloc["well_id"], alloc["date"])
    test = test.set_index(["well_id", "date"])
    keys = pd.MultiIndex.from_arrays([alloc["well_id"], pd.to_datetime(alloc["date"])])
    hours = alloc["uptime_reported"].to_numpy() / 24.0
    for phase, test_col in [("oil_bbl", "oil_bbl_d"), ("gas_mcf", "gas_mcf_d"), ("water_bbl", "water_bbl_d")]:
        rate = test[test_col].reindex(keys).to_numpy()
        # Before a well's first test, fall back to its own true volume as the estimate.
        rate = np.where(np.isnan(rate), alloc[phase].to_numpy() / np.maximum(hours, 1e-6), rate)
        alloc[f"theory_{phase}"] = rate * hours

    tot = totals.set_index(["facility_id", "date"])
    for phase in ["oil_bbl", "gas_mcf", "water_bbl"]:
        theory_sum = alloc.groupby(["facility_id", "date"])[f"theory_{phase}"].transform("sum")
        measured = tot[phase].reindex(pd.MultiIndex.from_arrays([alloc["facility_id"], alloc["date"]])).to_numpy()
        share = np.where(theory_sum > 0, alloc[f"theory_{phase}"] / theory_sum, 0.0)
        alloc[phase] = share * measured

    out.loc[alloc.index, ["oil_bbl", "gas_mcf", "water_bbl"]] = alloc[["oil_bbl", "gas_mcf", "water_bbl"]]
    return out.drop(columns=["is_metered"])


def to_daily_production(frame: pd.DataFrame) -> pd.DataFrame:
    """Shape the final daily_production table exactly as the data dictionary describes."""
    out = frame.copy()
    out["record_id"] = ("P-" + out["well_id"].str.replace("W-", "") + "-"
                        + pd.to_datetime(out["date"]).dt.strftime("%Y%m%d"))
    out["uptime_hours"] = out["uptime_reported"]          # stored value is the reported one
    for col in ["oil_bbl", "gas_mcf", "water_bbl"]:
        out[col] = out[col].clip(lower=0).round(1)
    for col in ["tubing_psig", "casing_psig", "line_psig"]:
        out[col] = out[col].clip(lower=0).round(0)
    out["uptime_hours"] = out["uptime_hours"].round(1)
    cols = ["record_id", "well_id", "date", "oil_bbl", "gas_mcf", "water_bbl",
            "tubing_psig", "casing_psig", "line_psig", "choke_64ths",
            "uptime_hours", "is_allocated"]
    return out[cols].sort_values(["well_id", "date"]).reset_index(drop=True)


def date_range(start: date, days: int) -> list[date]:
    return [start + timedelta(days=i) for i in range(days)]
