"""Stage 2: reality check. Is the loss real, or only on paper?

Plain words: before hunting for a broken pump, check whether the numbers themselves
are misleading. Four ways a well can look short without losing a barrel:

  1. Stale forecast   the forecast is old or a generic type curve, and the gap has grown
                      slowly and steadily for months, so the forecast is wrong, not the well.
  2. Allocation       at an allocated battery (Red Mesa), a neighbour that stopped but still
                      reported 24 hours keeps getting a share of the battery's oil, so every
                      other well is pushed down. Signs: a neighbour "running" 24 hours with
                      its tubing pressure sitting on line pressure, and many neighbours short
                      by a similar share on the same days.
  3. Meter fault      a metered well reads zero while it ran all day at normal pressure.
  4. Sensor problems  pressures missing or frozen. Not a loss, but later stages should not
                      trust those pressure readings.

Each finding has a strength and the record IDs behind it. This stage never ends the
investigation: a paper loss can hide a real one (a stale forecast AND scale building),
so every case goes on to the full search. paper_loss_suspected is only a hint.
"""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from investigator.config import load_config
from investigator.db import DataStore
from investigator.detector import BOE_PER_MCF, current_forecast, gap_table
from investigator.models import Finding, ForecastInfo, Intake, RealityCheck

OLD_FORECAST_DAYS = 270        # a budget forecast this old has likely drifted
DRIFT_MIN_DAYS = 30
ON_LINE_PSI = 15               # tubing within this of line pressure = no flow from the well
NORMAL_LIFT_PSI = 40           # a flowing pumped well normally holds this much above line
PAPER_KINDS = {"stale_forecast", "unreported_downtime", "meter_fault", "test_contradicts_reported"}


def _forecast_info(store: DataStore, well_id: str) -> tuple[ForecastInfo | None, pd.DataFrame]:
    fc = store.forecasts([well_id])
    if fc.empty:
        return None, fc
    cur = current_forecast(fc)
    row = cur[cur["date"] == cur["date"].max()].iloc[0]
    return ForecastInfo(version=row["forecast_version"], method=row["method"], created_date=row["created_date"],
                        age_days=(store.as_of - row["created_date"]).days), fc


def check_forecast(store: DataStore, intake: Intake, info: ForecastInfo | None, gaps: pd.DataFrame) -> list[Finding]:
    out: list[Finding] = []
    if info is None:
        return [Finding(kind="no_forecast", strength="strong", says=f"{intake.well_id} has no forecast to compare with.")]
    old = info.age_days > OLD_FORECAST_DAYS
    generic = info.method == "type_curve"

    # Steady drift: the gap has grown in a straight line for a long time, with no break.
    hist = gaps.dropna(subset=["gap"]).tail(120)
    drift = False
    slope = r2 = None
    if len(hist) >= DRIFT_MIN_DAYS:
        x = np.arange(len(hist))
        y = hist["gap"].rolling(7, min_periods=1).median().to_numpy()
        slope, icpt = np.polyfit(x, y, 1)
        resid = y - (slope * x + icpt)
        r2 = 1 - resid.var() / y.var() if y.var() > 0 else 0.0
        drift = slope > 0.0003 and r2 > 0.4
    if old or generic:
        why = (f"made {info.age_days} days ago ({info.version}, {info.created_date:%m/%d/%Y})" if old
               else "a type curve, not fitted to this well's own history")
        strength = "strong" if drift else "moderate"
        says = f"The forecast for {intake.well_id} is {why}."
        if drift:
            says += f" The gap has grown steadily for {len(hist)} days with no sudden break, which is what a forecast that is too high looks like."
        out.append(Finding(kind="stale_forecast", strength=strength, says=says,
                           numbers={"age_days": info.age_days, "method": info.method,
                                    "drift_per_day": None if slope is None else round(float(slope), 4),
                                    "drift_fit": None if r2 is None else round(float(r2), 2)}))
    elif drift and intake.shape == "gradual":
        out.append(Finding(kind="forecast_drift", strength="weak",
                           says=f"The gap has grown steadily for {len(hist)} days although the forecast is recent ({info.version}).",
                           numbers={"drift_per_day": round(float(slope), 4), "drift_fit": round(float(r2), 2)}))
    return out


def check_tests(store: DataStore, intake: Intake, fc: pd.DataFrame, prod: pd.DataFrame, cfg: dict) -> list[Finding]:
    """Compare recent valid well tests with the forecast and with what was reported."""
    out: list[Finding] = []
    tests = store.well_tests([intake.well_id], start=store.as_of - timedelta(days=120))
    tests = tests[tests["is_valid"]]
    if tests.empty:
        return out
    cur = current_forecast(fc).set_index("date")
    p = prod.set_index("date")
    rows = []
    for _, t in tests.iterrows():
        d = t["test_date"]
        if d not in cur.index:
            continue
        f = cur.loc[d]
        test_boe = t["oil_bbl_d"] + t["gas_mcf_d"] * BOE_PER_MCF
        fc_boe = f["forecast_oil_bbl"] + f["forecast_gas_mcf"] * BOE_PER_MCF
        rep_boe = (p.loc[d, "oil_bbl"] + p.loc[d, "gas_mcf"] * BOE_PER_MCF) if d in p.index else np.nan
        rows.append((t["test_id"], d, test_boe, fc_boe, rep_boe))
    if not rows:
        return out

    before = [r for r in rows if r[1] < intake.loss_start]
    during = [r for r in rows if r[1] >= intake.loss_start]

    # Tests taken before the loss already well below the forecast: the forecast runs high.
    if len(before) >= 2:
        short = [1 - r[2] / r[3] for r in before[-3:] if r[3] > 0]
        if short and min(short) > 0.08:
            out.append(Finding(kind="forecast_high_before_loss", strength="moderate",
                               says=f"The last {len(short)} tests before the loss were already {np.mean(short):.0%} below forecast on average.",
                               record_ids=[r[0] for r in before[-3:]], numbers={"avg_short": round(float(np.mean(short)), 3)}))

    # A test during the loss that shows the well producing normally while the reported
    # volume is short: the well is fine, the reported number is wrong.
    max_age = cfg["trust"]["test_max_age_days"]
    for tid, d, test_boe, fc_boe, rep_boe in during:
        if (store.last_day - d).days > max_age or pd.isna(rep_boe):
            continue
        if test_boe >= 0.9 * fc_boe and rep_boe < 0.85 * test_boe:
            rec = prod.loc[prod["date"] == d, "record_id"].tolist()
            up = float(prod.loc[prod["date"] == d, "uptime_hours"].iloc[0]) if rec else 24.0
            if intake.is_metered and up < 23:
                continue        # the well was down part of that day: the test simply caught it running
            # At an allocated battery a recent test beats the allocated number (trust rule).
            # A metered well's own meter disagreeing with a test is less common, so weaker.
            out.append(Finding(kind="test_contradicts_reported", strength="moderate" if intake.is_metered else "strong",
                               says=f"Test {tid} on {d:%m/%d/%Y} measured {test_boe:.0f} boe/d, close to forecast, while {rep_boe:.0f} boe/d was reported that day.",
                               record_ids=[tid] + rec,
                               numbers={"test_boe": round(float(test_boe), 1), "reported_boe": round(float(rep_boe), 1)}))
        elif test_boe < 0.9 * fc_boe:
            out.append(Finding(kind="test_confirms_loss", strength="moderate",
                               says=f"Test {tid} on {d:%m/%d/%Y} also measured the well low: {test_boe:.0f} boe/d against {fc_boe:.0f} forecast.",
                               record_ids=[tid], numbers={"test_boe": round(float(test_boe), 1), "forecast_boe": round(float(fc_boe), 1)}))

    # The newest test before the loss, for context in later stages.
    if before and not during:
        tid, d, test_boe, fc_boe, _ = before[-1]
        out.append(Finding(kind="last_test_before_loss", strength="weak",
                           says=f"The last valid test, {tid} on {d:%m/%d/%Y}, was before the loss started; it measured {test_boe:.0f} boe/d against {fc_boe:.0f} forecast.",
                           record_ids=[tid], numbers={"test_boe": round(float(test_boe), 1), "forecast_boe": round(float(fc_boe), 1)}))
    return out


def check_allocation(store: DataStore, intake: Intake, wells: pd.DataFrame) -> list[Finding]:
    """Only for allocated wells: look for a neighbour stealing allocation, and a battery-wide dip."""
    out: list[Finding] = []
    if intake.is_metered:
        return out
    battery = wells[wells["facility_id"] == intake.facility_id]["well_id"].tolist()
    start = intake.loss_start - timedelta(days=14)
    prod = store.production(battery, start=start)
    fc = store.forecasts(battery, start=start)
    g = gap_table(prod, fc)
    in_win = g["date"] >= intake.loss_start
    before = ~in_win

    # 1. Unreported downtime: "ran 24 hours" but tubing sat on line pressure.
    lift = (g["tubing_psig"] - g["line_psig"])
    base_lift = lift[before].groupby(g.loc[before, "well_id"]).median()
    # "Sat on line pressure": within 15 psi of it, or lost two thirds of its normal lift
    # (a well that stopped mid-morning averages somewhere in between for that day).
    normal = g["well_id"].map(base_lift)
    sus = g[in_win & (g["uptime_hours"] >= 23) & ((lift < ON_LINE_PSI) | (lift < 0.35 * normal))
            & normal.gt(NORMAL_LIFT_PSI) & (g["well_id"] != intake.well_id)]
    if not sus.empty:
        names = sorted(sus["well_id"].unique())
        out.append(Finding(kind="unreported_downtime", strength="strong",
                           says=(f"{', '.join(names)} at {intake.facility_id} reported 24 hours on {len(sus)} well-day(s) "
                                 f"while tubing pressure fell to or near line pressure, which means little or no flow. Allocation would still "
                                 f"give them oil, taking it from {intake.well_id} and the other wells."),
                           record_ids=sus["record_id"].tolist(),
                           numbers={"wells": len(names), "well_days": len(sus)}))

    # 2. Battery-wide dip: many neighbours short by a similar share on the same days.
    others = g[g["well_id"] != intake.well_id]
    drop = (others[in_win.loc[others.index]].groupby("well_id")["gap"].mean()
            - others[before.loc[others.index]].groupby("well_id")["gap"].median()).dropna()
    if len(drop):
        share = float((drop > 0.05).mean())
        if share >= 0.5:
            out.append(Finding(kind="battery_wide_dip", strength="moderate",
                               says=(f"{share:.0%} of the other wells at {intake.facility_id} also dropped more than 5% "
                                     f"in the same days. With allocation, one missing well's volume is spread across all of them."),
                               numbers={"share": round(share, 2), "median_drop": round(float(drop.median()), 3)}))
    return out


def check_meter(intake: Intake, prod: pd.DataFrame) -> list[Finding]:
    """Metered well reads zero while it ran all day at its normal pressure."""
    if not intake.is_metered:
        return []
    before = prod[(prod["date"] < intake.loss_start) & (prod["date"] >= intake.loss_start - timedelta(days=14))]
    win = prod[prod["date"] >= intake.loss_start]
    if before.empty or win.empty:
        return []
    tub = before["tubing_psig"].median()
    vol = win["oil_bbl"] + win["gas_mcf"] * BOE_PER_MCF + win["water_bbl"]
    bad = win[(vol < 0.5) & (win["uptime_hours"] >= 20)
              & ((win["tubing_psig"] - tub).abs() <= 0.15 * tub)]
    if bad.empty:
        return []
    return [Finding(kind="meter_fault", strength="strong",
                    says=(f"{intake.well_id} read zero on {len(bad)} day(s) while it ran {bad['uptime_hours'].mean():.0f} hours "
                          f"at normal tubing pressure (about {tub:.0f} psig). A well that is flowing but measures nothing "
                          f"points to the meter, not the well."),
                    record_ids=bad["record_id"].tolist(), numbers={"days": len(bad), "tubing_psig": float(tub)})]


def check_sensors(intake: Intake, prod: pd.DataFrame) -> list[Finding]:
    look = prod[prod["date"] >= intake.loss_start - timedelta(days=14)]
    out = []
    missing = look[look["tubing_psig"].isna()]
    if len(missing):
        out.append(Finding(kind="pressure_missing", strength="weak",
                           says=f"Tubing pressure is missing on {len(missing)} day(s); pressure evidence there cannot be used.",
                           record_ids=missing["record_id"].tolist()))
    t = look["tubing_psig"]
    same = (t == t.shift()).astype(int)
    run = same.groupby((same == 0).cumsum()).cumsum()
    if run.max() >= 3:
        end = run.idxmax()
        rows = look.loc[end - int(run.max()):end]
        out.append(Finding(kind="pressure_stuck", strength="weak",
                           says=f"Tubing pressure read exactly {t[end]:.0f} psig for {int(run.max()) + 1} days in a row; the gauge may be stuck.",
                           record_ids=rows["record_id"].tolist()))
    return out


def run_reality_check(store: DataStore, intake: Intake, config: dict | None = None) -> RealityCheck:
    cfg = config or load_config()
    wells = store.wells()
    info, fc = _forecast_info(store, intake.well_id)
    prod = store.production([intake.well_id])
    gaps = gap_table(prod, fc) if not fc.empty else pd.DataFrame(columns=["gap"])

    findings = (check_forecast(store, intake, info, gaps)
                + check_tests(store, intake, fc, prod, cfg)
                + check_allocation(store, intake, wells)
                + check_meter(intake, prod)
                + check_sensors(intake, prod))
    # The hint is raised by any strong paper-loss finding, or by an old or generic forecast
    # (those drift slowly, often by only a few percent a quarter, so drift alone is a weak test).
    paper = any(f.kind in PAPER_KINDS and (f.strength == "strong" or f.kind == "stale_forecast")
                for f in findings)

    if paper:
        summary = "Part or all of this loss may be on paper only: " + "; ".join(
            f.kind.replace("_", " ") for f in findings if f.strength != "weak") + ". Investigating fully anyway."
    elif findings:
        summary = "No strong sign the loss is only on paper. Notes: " + "; ".join(f.kind.replace("_", " ") for f in findings) + "."
    else:
        summary = "No sign the loss is only on paper: forecast is current, and nothing points to meters or allocation."
    return RealityCheck(forecast=info, findings=findings, paper_loss_suspected=paper, summary=summary)
