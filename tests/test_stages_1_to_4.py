"""Stages 1 to 4 on the practice database: the cut-off, the three showcase cases, and
a few other kinds of scenario. Needs the generated data: python -m datagen.generate"""

import json
from datetime import date

import pytest

from investigator.config import ROOT, load_config
from investigator.context import run_context
from investigator.db import DataStore
from investigator.intake import find_loss_start, run_intake
from investigator.reality_check import run_reality_check
from investigator.scoping import run_scoping

CFG = load_config()
DB = ROOT / CFG["data"]["practice_db"]
TRUTH = ROOT / "ground_truth" / "practice.json"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="run python -m datagen.generate first")


def scenario(sid):
    return next(s for s in json.loads(TRUTH.read_text()) if s["scenario_id"] == sid)


def stages(well_id, as_of):
    st = DataStore(DB, as_of=as_of)
    i = run_intake(st, well_id)
    r = run_reality_check(st, i)
    s = run_scoping(st, i, r)
    c = run_context(st, i, s)
    return st, i, r, s, c


# ---- the cut-off -------------------------------------------------------------------

def test_store_never_shows_the_future():
    st = DataStore(DB, as_of=date(2026, 3, 15))
    assert st.production(["W-112"])["date"].max() == date(2026, 3, 14)
    assert (st.forecasts(["W-112"])["created_date"] < date(2026, 3, 15)).all()
    notes = st.notes(["CTB-04"], date(2026, 3, 1))
    assert notes["timestamp"].max().to_pydatetime() < st.morning
    assert (st.well_tests(["W-112"])["test_date"] <= date(2026, 3, 14)).all()


def test_work_orders_show_their_status_that_morning():
    """A job closed after the morning was still open on the morning."""
    st = DataStore(DB, as_of=date(2026, 3, 15))
    wo = st.work_orders(well_ids=["W-112"], facility_ids=["CTB-04"], start=date(2026, 3, 1))
    assert not ((wo["closed_date"].notna()) & (wo["closed_date"].astype(str) >= "2026-03-15")).any()
    assert (wo["opened_date"] <= date(2026, 3, 14)).all()


def test_events_only_started_or_planned_soon():
    st = DataStore(DB, as_of=date(2026, 3, 15))
    ev = st.events(date(2026, 3, 1))
    later = ev[ev["start_time"] >= st.morning]
    assert later["is_planned"].all()


# ---- loss start finder on made-up series ------------------------------------------------

def test_loss_start_finds_a_jump_and_a_slide():
    import pandas as pd
    flat = [0.0, 0.01, -0.01, 0.0, 0.02, -0.02, 0.01, 0.0, -0.01, 0.0]
    s, kind, _ = find_loss_start(pd.Series(flat + [0.9]), 0, 0.02)
    assert s == len(flat) and kind == "step"
    slide = [0.03 * (k + 1) for k in range(8)]
    s, kind, _ = find_loss_start(pd.Series(flat + slide), 0, 0.02)
    assert abs(s - len(flat)) <= 1 and kind == "slide"


def test_loss_start_ignores_an_old_settled_loss():
    """15% short for weeks, then a breakdown today: the current episode starts today."""
    import pandas as pd
    y = [0.0] * 10 + [0.15, 0.16, 0.14, 0.15] * 5 + [0.8]
    s, kind, _ = find_loss_start(pd.Series(y), 0, 0.02)
    assert s == len(y) - 1


# ---- showcase 1: W-112, ESP failure after the F-7 outage --------------------------------

def test_showcase_w112():
    sc = scenario("SC-P07")
    st, i, r, s, c = stages("W-112", date.fromisoformat(sc["investigation_date"]))
    assert i.loss_start == date(2026, 3, 14) and i.shape == "sudden"
    assert i.uptime_lost_hours >= 20
    assert not r.paper_loss_suspected
    # The feeder dropped together, but W-112 is worse: single-well route with the outage noted.
    assert s.shared_group is not None and s.shared_group.group_type == "feeder"
    assert s.shared_group.group_id == "F-7" and "EV-031" in s.shared_group.event_ids
    assert s.worse_than_group and s.scope == "well" and s.route == "single"
    assert "N-2240" in c.record_ids and "P-112-20260314" in c.record_ids


# ---- showcase 2: W-087, scale building, with red herrings ---------------------------------

def test_showcase_w087():
    sc = scenario("SC-P15")
    st, i, r, s, c = stages("W-087", date.fromisoformat(sc["investigation_date"]))
    assert i.shape == "gradual"
    assert abs((i.loss_start - date(2026, 3, 1)).days) <= 3
    assert s.scope == "well" and s.route == "single" and s.shared_group is None
    assert not r.paper_loss_suspected
    # The red herrings are in the pack: the later stages must reason them away.
    assert "EV-034" in c.record_ids and "N-2502" in c.record_ids


# ---- showcase 3: W-140, allocation trap from W-143 ----------------------------------------

def test_showcase_w140():
    sc = scenario("SC-P31")
    st, i, r, s, c = stages("W-140", date.fromisoformat(sc["investigation_date"]))
    assert i.loss_start == date(2026, 4, 2) and not i.is_metered
    down = [f for f in r.findings if f.kind == "unreported_downtime"]
    assert down and down[0].strength == "strong"
    flag_day = date.fromisoformat(sc["flagged_production_day"])
    assert f"P-143-{flag_day:%Y%m%d}" in down[0].record_ids
    assert r.paper_loss_suspected
    assert s.scope == "battery" and s.scope_id == "CTB-06"
    assert "N-2788" in c.record_ids


# ---- other kinds -----------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["stale_forecast", "meter_fault"])
def test_paper_losses_are_flagged(kind):
    sc = next(s for s in json.loads(TRUTH.read_text()) if s["causes"][0]["cause_id"] == kind)
    _, _, r, _, _ = stages(sc["target_well_id"], date.fromisoformat(sc["investigation_date"]))
    assert r.paper_loss_suspected
    assert any(f.kind == kind for f in r.findings)


def test_shared_scopes_match_the_answer_key():
    for sc in json.loads(TRUTH.read_text()):
        if sc["type"] != "shared":
            continue
        _, i, r, s, _ = stages(sc["target_well_id"], date.fromisoformat(sc["investigation_date"]))
        assert s.scope == sc["expected_scope"], sc["scenario_id"]
        assert s.route == "shared"


def test_real_losses_are_not_called_paper():
    for sc in json.loads(TRUTH.read_text()):
        if sc["type"] in ("clean", "shared"):
            _, _, r, _, _ = stages(sc["target_well_id"], date.fromisoformat(sc["investigation_date"]))
            assert not r.paper_loss_suspected, sc["scenario_id"]


def test_every_finding_cites_real_records():
    sc = scenario("SC-P31")
    _, _, r, _, c = stages("W-140", date.fromisoformat(sc["investigation_date"]))
    for f in r.findings:
        for rid in f.record_ids:
            assert rid in c.record_ids, rid
