"""Stage 1: intake. How big is the loss, when did it start, and what shape is it?

Plain words:
  1. Take the flagged well's actual vs forecast history up to the last visible day.
  2. Find when the loss started. We try every possible start day in the last 45 days
     and fit two simple pictures to the gap: flat before the start, then either a jump
     or a steady slide after it. The start day whose picture fits best wins. This catches
     both a pump that stopped overnight (a jump) and scale building for two weeks
     (a slide).
  3. Shape: if the loss was already at 60% of today's size in its first two days, it
     is sudden. If it started small and grew, it is gradual.
  4. Then describe the loss window: lost volume per phase, water cut, pressures, hours
     lost and choke changes, each compared with the 14 days before the loss.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from investigator.config import load_config
from investigator.db import DataStore
from investigator.detector import BOE_PER_MCF, label_wells
from investigator.models import ChokeChange, Intake, PhaseLoss, Trend

SEARCH_DAYS = 45          # how far back the loss start may be
SUDDEN_SHARE = 0.6        # day one or two already at this share of today's loss means sudden


def _fits(y: np.ndarray, earliest: int):
    """Every (start, kind, excess on the last day, squared error) for a gap series.

    Two simple pictures are tried for every start day s:
      step:  gap = base before s, base + jump from s onwards      (something broke)
      slide: gap = base before s, base + slope*(t - s + 1) after  (something is building up)
    Each has the same number of moving parts, so their fits compare fairly. The "+1"
    makes the start the first day with any loss, not the last normal day.
    """
    n = len(y)
    t = np.arange(n)
    out = []
    for s in range(max(earliest, 3), n):
        after = (t >= s).astype(float)
        for kind, col in (("step", after), ("slide", after * (t - s + 1))):
            X = np.column_stack([np.ones(n), col])
            coef, *_ = np.linalg.lstsq(X, y, rcond=None)
            out.append((s, kind, float(coef[1] * col[-1]), float(((X @ coef - y) ** 2).sum())))
    return out


def recent_jump(y: np.ndarray, wobble: float) -> int | None:
    """A clear jump in the last 1 to 3 days, above a steady recent level.

    The common case of a pump or a line failing overnight: the last day (or days) sit far
    above the 10 days before, which were steady. Checked first, because an older, settled
    offset in the history can otherwise pull a long fit back to weeks ago.
    """
    n = len(y)
    best = None
    for k in (1, 2, 3):
        if n < k + 10:
            break
        prior = y[n - k - 10:n - k]
        base = float(np.median(prior))
        spread = float(np.median(np.abs(prior - base)))
        need = max(0.08, 3 * wobble, 4 * spread)
        # A level that was already climbing before the "jump" is a slide with a bad last
        # day, not something that broke overnight: leave that to the fit below.
        climbing = np.polyfit(np.arange(len(prior)), prior, 1)[0] > max(0.006, wobble / 8)
        if np.min(y[n - k:]) - base >= need and y[n - k - 1] - base < need / 2 and not climbing:
            best = n - k                    # keep the earliest day of the jump
    return best


def find_loss_start(gap: pd.Series, earliest: int, wobble: float) -> tuple[int, str, float]:
    """The start of the CURRENT loss episode: (index, step or slide, excess on the last day).

    First, a clear jump in the last 1 to 3 days above a steady level wins outright (see
    recent_jump). Otherwise, two things make this harder than a single best fit:
      * old one-day blips (a feeder trip that recovered next day) pull the fit around,
        so isolated spikes before the last three days are smoothed out first;
      * a well can carry an older, settled loss and then break down today, and we want
        the most recent episode. So after the best fit we look again inside the episode
        it found: a later clear change (more than 8% and three times the well's wobble)
        means the current episode started there.
    """
    y = gap.to_numpy(dtype=float).copy()
    jump = recent_jump(y, wobble)
    if jump is not None:
        return jump, "step", float(y[-1])
    if len(y) > 6:
        body = pd.Series(y[:-3]).rolling(3, center=True, min_periods=1).median().to_numpy()
        y[:-3] = body
    s, kind, excess, _ = min(_fits(y, earliest), key=lambda f: f[3])
    for _ in range(3):
        if len(y) - s < 5:
            break
        seg = y[s:]
        inner = _fits(seg, 3)
        s2, k2, e2, sse2 = min(inner, key=lambda f: f[3])
        # A straight line through the episode is "nothing new happened inside it" (a flat
        # settled loss, or one steady slide). Only a change that fits far better counts.
        x = np.arange(len(seg))
        line = np.polyval(np.polyfit(x, seg, 1), x)
        if e2 < max(0.08, 3 * wobble) or sse2 > 0.5 * float(((seg - line) ** 2).sum()):
            break
        s, kind, excess = s + s2, k2, e2
    return s, kind, excess


def loss_shape(gap: np.ndarray, s: int) -> str:
    """Sudden or gradual, from the raw gaps.

    Compare the first two days of the episode with the last two, both measured above the
    normal level before it. If the loss was already at 60% of today's size on day one or
    two, it arrived suddenly. If it started small and grew, it is gradual. A loss only
    one or two days old is sudden: there has not been time for anything to build up.
    """
    if len(gap) - s <= 2:
        return "sudden"
    base = float(np.median(gap[max(0, s - 14):s])) if s > 0 else 0.0
    early = float(np.mean(gap[s:s + 2])) - base
    late = float(np.mean(gap[-2:])) - base
    return "sudden" if late <= 0 or early >= SUDDEN_SHARE * late else "gradual"


def _trend(series: pd.Series, before_mask, during_mask) -> Trend:
    b = series[before_mask].mean() if before_mask.any() else np.nan
    d = series[during_mask].mean() if during_mask.any() else np.nan
    r = lambda x: None if pd.isna(x) else round(float(x), 3)
    return Trend(before=r(b), during=r(d), change=r(d - b) if not (pd.isna(b) or pd.isna(d)) else None)


def run_intake(store: DataStore, well_id: str, config: dict | None = None) -> Intake:
    cfg = config or load_config()
    wells = store.wells().set_index("well_id")
    w = wells.loc[well_id]
    last = store.last_day

    prod = store.production([well_id])
    fc = store.forecasts([well_id])
    t = label_wells(prod, fc, cfg)
    t = t[t["date"] <= last].reset_index(drop=True)
    if t.empty or t["date"].iloc[-1] != last:
        raise ValueError(f"{well_id} has no production on {last:%m/%d/%Y}")

    # ---- loss start and shape ----
    hist = t[t["date"] > last - timedelta(days=SEARCH_DAYS + 30)].reset_index(drop=True)
    earliest = max(0, len(hist) - SEARCH_DAYS)
    wobble = float(t["wobble"].iloc[-1])
    s, kind, _ = find_loss_start(hist["gap"], earliest, wobble)
    loss_start = hist.loc[s, "date"]
    shape = loss_shape(hist["gap"].to_numpy(dtype=float), s)

    win = t["date"] >= loss_start
    before = (t["date"] < loss_start) & (t["date"] >= loss_start - timedelta(days=14))
    w_rows = t[win]

    # ---- volumes per phase ----
    phases = {}
    for ph, fcol in (("oil", "forecast_oil_bbl"), ("gas", "forecast_gas_mcf"), ("water", "forecast_water_bbl")):
        f, a = float(w_rows[fcol].sum()), float(w_rows[f"{ph}_bbl" if ph != "gas" else "gas_mcf"].sum())
        phases[ph] = PhaseLoss(forecast=round(f, 1), actual=round(a, 1), lost=round(f - a, 1),
                               lost_pct=round((f - a) / f, 3) if f > 0 else None)

    liquid = t["oil_bbl"] + t["water_bbl"]
    water_cut = (t["water_bbl"] / liquid.where(liquid > 0))

    # ---- choke changes: any day the choke differs from the day before ----
    look = t[t["date"] >= loss_start - timedelta(days=14)]
    chokes = []
    prev = None
    for _, r in look.iterrows():
        if prev is not None and pd.notna(r["choke_64ths"]) and pd.notna(prev) and int(r["choke_64ths"]) != int(prev):
            chokes.append(ChokeChange(date=r["date"], from_64ths=int(prev), to_64ths=int(r["choke_64ths"]),
                                      record_id=r["record_id"]))
        prev = r["choke_64ths"] if pd.notna(r["choke_64ths"]) else prev

    fb, ab = float(w_rows["forecast_boe"].sum()), float(w_rows["actual_boe"].sum())
    return Intake(
        well_id=well_id, well_name=w["well_name"], api_number=w["api_number"], facility_id=w["facility_id"],
        power_feeder_id=w["power_feeder_id"], gathering_line_id=w["gathering_line_id"], field_id=w["field_id"],
        area=w["area"], well_type=w["well_type"], lift_type=w["lift_type"], is_metered=bool(w["is_metered"]),
        as_of=store.as_of, last_day=last, flag_label=str(t["label"].iloc[-1]),
        loss_start=loss_start, loss_end=last, days=int(win.sum()), shape=shape,
        forecast_boe=round(fb, 1), actual_boe=round(ab, 1), lost_boe=round(fb - ab, 1),
        gap_pct=round((fb - ab) / fb, 3) if fb > 0 else 0.0,
        flag_day_gap=round(float(t["gap"].iloc[-1]), 3), wobble=round(wobble, 3),
        phases=phases,
        water_cut=_trend(water_cut, before, win),
        tubing_psig=_trend(t["tubing_psig"], before, win),
        casing_psig=_trend(t["casing_psig"], before, win),
        line_psig=_trend(t["line_psig"], before, win),
        uptime_lost_hours=round(float((24 - w_rows["uptime_hours"].fillna(24)).sum()), 1),
        choke_changes=chokes,
        record_ids=list(w_rows["record_id"]),
    )


def boe(df: pd.DataFrame) -> pd.Series:
    return df["oil_bbl"] + df["gas_mcf"] * BOE_PER_MCF
