"""Stages 6 and 7: candidate causes and the evidence for and against each.

Note reading here is done by the keyword stand-in (tests/fakes.py), so these run offline.
That reader is cruder than Haiku, so results with the real model should be at least as good.
"""

import json
import tempfile
from datetime import date

import pytest

from tests.fakes import keyword_reader
from investigator.candidates import run_candidates
from investigator.config import ROOT, load_config
from investigator.context import run_context
from investigator.db import DataStore
from investigator.evidence import run_evidence
from investigator.intake import run_intake
from investigator.llm.client import LLMClient
from investigator.note_reading import run_note_reading
from investigator.reality_check import run_reality_check
from investigator.scoping import run_scoping

CFG = load_config()
DB = ROOT / CFG["data"]["practice_db"]
TRUTH = ROOT / "ground_truth" / "practice.json"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="run python -m datagen.generate first")
PTS = {"strong": 3, "moderate": 2, "weak": 1}


def scenario(sid):
    return next(s for s in json.loads(TRUTH.read_text()) if s["scenario_id"] == sid)


def run(sid):
    sc = scenario(sid)
    st = DataStore(DB, as_of=date.fromisoformat(sc["investigation_date"]))
    i = run_intake(st, sc["target_well_id"])
    r = run_reality_check(st, i)
    s = run_scoping(st, i, r)
    c = run_context(st, i, s)
    n = run_note_reading(st, i, c, LLMClient(CFG, transport=keyword_reader(), cache_dir=tempfile.mkdtemp(),
                                             use_cache=False))
    cand = run_candidates(i, s)
    ev = run_evidence(st, i, r, s, c, n, cand)
    st.close()
    return sc, cand, ev, c, n


def net(ev):
    out = {}
    for e in ev.items:
        out[e.cause_id] = out.get(e.cause_id, 0) + (PTS[e.strength] if e.supports else -PTS[e.strength])
    return out


def items(ev, cause, supports=None):
    return [e for e in ev.items if e.cause_id == cause and (supports is None or e.supports == supports)]


# ---- stage 6 ----------------------------------------------------------------------------

def test_candidates_remove_only_the_impossible():
    _, cand, _, _, _ = run("SC-P07")                  # W-112: metered ESP oil well
    out = {x.cause_id for x in cand.ruled_out}
    assert out == {"rod_pump_failure", "gas_lift_problem", "liquid_loading", "hydrates_freeze", "allocation_error"}
    keep = {x.cause_id for x in cand.candidates}
    assert {"esp_failure", "power_outage", "meter_fault", "stale_forecast"} <= keep
    assert all(x.why.startswith("Not possible") for x in cand.ruled_out)


def test_allocated_well_cannot_have_a_meter_fault():
    _, cand, _, _, _ = run("SC-P31")                  # W-140: allocated rod pump well
    out = {x.cause_id: x.why for x in cand.ruled_out}
    assert "meter_fault" in out and "allocated" in out["meter_fault"]
    assert "esp_failure" in out


# ---- stage 7: the three showcases ---------------------------------------------------------

def test_w112_esp_failure_and_outage_both_supported():
    _, _, ev, _, _ = run("SC-P07")
    score = net(ev)
    top2 = sorted(score, key=score.get, reverse=True)[:2]
    assert set(top2) == {"esp_failure", "power_outage"}
    assert any(e.strength == "strong" and e.source == "notes" for e in items(ev, "esp_failure", True))
    assert any("EV-031" in e.record_ids for e in items(ev, "power_outage", True))


def test_w087_scale_beats_the_red_herrings():
    _, cand, ev, _, _ = run("SC-P15")
    score = net(ev)
    assert max(score, key=score.get) == "scale"
    # The freeze warning cannot apply to an oil well at all.
    assert "hydrates_freeze" in {x.cause_id for x in cand.ruled_out}
    # The real clue: the scale inhibitor pump was down before the slide.
    assert any(e.source == "work_orders" for e in items(ev, "scale", True))


def test_w140_allocation_error_found():
    _, _, ev, _, _ = run("SC-P31")
    score = net(ev)
    assert max(score, key=score.get) == "allocation_error"
    strong = [e for e in items(ev, "allocation_error", True) if e.strength == "strong"]
    assert strong and any(r.startswith("P-143-") for r in strong[0].record_ids)


# ---- stage 7: red herrings get evidence against ------------------------------------------------

def test_postponed_shutdown_is_argued_against():
    key = json.loads(TRUTH.read_text())
    sid = next(s["scenario_id"] for s in key
               if any(h["cause_id"] == "planned_shutdown" for h in s["red_herrings"]))
    _, _, ev, _, _ = run(sid)
    against = items(ev, "planned_shutdown", False)
    assert any(e.strength == "strong" for e in against)


def test_short_feeder_blip_is_argued_against():
    key = json.loads(TRUTH.read_text())
    sids = [s["scenario_id"] for s in key if any(h["cause_id"] == "power_outage" for h in s["red_herrings"])]
    if not sids:
        pytest.skip("no feeder blip red herring in this build")
    _, _, ev, _, _ = run(sids[0])
    assert net(ev).get("power_outage", 0) < 4


# ---- stage 7: every citation is real ----------------------------------------------------------

@pytest.mark.parametrize("sid", ["SC-P07", "SC-P15", "SC-P31"])
def test_evidence_cites_only_records_in_the_pack(sid):
    _, _, ev, ctx, notes = run(sid)
    known = set(ctx.record_ids) | {f.note_id for f in notes.facts}
    for e in ev.items:
        for rid in e.record_ids:
            assert rid in known, (e.cause_id, rid)


# ---- stage 7: overall, as a guard against regressions ---------------------------------------------

def test_true_cause_leads_on_most_practice_scenarios():
    """Main true cause in the top 2 by net points. A preview only: stage 9 does the real scoring."""
    hits = 0
    key = json.loads(TRUTH.read_text())
    for s in key:
        _, _, ev, _, _ = run(s["scenario_id"])
        score = net(ev)
        main = max(s["causes"], key=lambda c: c["share_of_loss"])["cause_id"]
        hits += main in sorted(score, key=score.get, reverse=True)[:2]
    assert hits >= 34, hits
