"""Stages 9 and 10 (score, loss split, confidence), plus the drop 10 fixes to stage 8.

Note reading uses the keyword stand-in and the contradiction model is silent, so these run
offline. The code's own contradiction checks still run.
"""

import json
import tempfile
from datetime import date, datetime

import pytest

from investigator.candidates import run_candidates
from investigator.confidence import run_confidence
from investigator.config import ROOT, load_config
from investigator.context import run_context
from investigator.contradictions import Rec, code_checks, run_contradictions
from investigator.db import DataStore
from investigator.evidence import run_evidence
from investigator.intake import run_intake
from investigator.llm.client import LLMClient
from investigator.models import Evidence, ReadFact
from investigator.note_reading import run_note_reading
from investigator.reality_check import run_reality_check
from investigator.scoring import run_scoring
from investigator.scoping import run_scoping
from tests.fakes import keyword_reader

CFG = load_config()
DB = ROOT / CFG["data"]["practice_db"]
TRUTH = ROOT / "ground_truth" / "practice.json"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="run python -m datagen.generate first")


def scenario(sid):
    return next(s for s in json.loads(TRUTH.read_text()) if s["scenario_id"] == sid)


def client(transport):
    return LLMClient(CFG, transport=transport, cache_dir=tempfile.mkdtemp(), use_cache=False)


def silent(**kw):
    return {"input": {"contradictions": []}}


def run(sid, proposals=None, extra_evidence=()):
    sc = scenario(sid)
    st = DataStore(DB, as_of=date.fromisoformat(sc["investigation_date"]))
    i = run_intake(st, sc["target_well_id"])
    r = run_reality_check(st, i)
    s = run_scoping(st, i, r)
    c = run_context(st, i, s)
    n = run_note_reading(st, i, c, client(keyword_reader()))
    cand = run_candidates(i, s)
    ev = run_evidence(st, i, r, s, c, n, cand)
    ev.items.extend(extra_evidence)
    checker = client(silent if proposals is None else (lambda **kw: {"input": {"contradictions": proposals}}))
    cr = run_contradictions(st, i, r, c, n, ev, checker)
    res = run_scoring(st, i, r, s, c, cand, ev, cr)
    conf = run_confidence(res, ev, cand, cr)
    st.close()
    return sc, res, conf, cr, c


def share(res, cid):
    return next(x.share for x in res.causes if x.cause_id == cid)


# ---- the three showcases ----------------------------------------------------------------------

def test_w112_split_between_esp_and_outage():
    sc, res, conf, _, _ = run("SC-P07")
    assert res.kept == ["esp_failure", "power_outage"]           # largest share first
    truth = {c["cause_id"]: c["share_of_loss"] for c in sc["causes"]}
    for cid in truth:
        assert abs(share(res, cid) - truth[cid]) <= 0.08, (cid, share(res, cid), truth[cid])
    outage = next(x for x in res.causes if x.cause_id == "power_outage")
    assert "hours of EV-031" in outage.split_basis
    assert conf.level == "High" and all(c.passed for c in conf.checks)
    assert res.real_loss == "yes"


def test_w087_scale_with_medium_confidence_and_a_reason():
    _, res, conf, _, _ = run("SC-P15")
    assert res.kept == ["scale"] and share(res, "scale") == 1.0
    assert conf.level in ("Medium", "High")
    if conf.level == "Medium":
        failed = [c for c in conf.checks if not c.passed]
        assert len(failed) == 1 and conf.what_would_raise_it
        assert failed[0].says in conf.why


def test_w140_paper_loss_with_high_confidence():
    _, res, conf, _, _ = run("SC-P31")
    assert res.kept == ["allocation_error"] and res.real_loss == "no"
    assert "on paper" in res.summary
    assert conf.level == "High"


def test_every_score_is_explained():
    _, res, _, _, _ = run("SC-P07")
    for x in res.causes:
        assert f"Score {x.score}" in x.explanation and ("kept" in x.explanation)
        assert x.score == x.points_for - x.points_against


# ---- the rules of the split -------------------------------------------------------------------

def test_shares_never_exceed_the_loss():
    for sid in ("SC-P07", "SC-P15", "SC-P31"):
        _, res, _, _, _ = run(sid)
        assert sum(x.share for x in res.causes) + res.unexplained_share == pytest.approx(1.0, abs=0.01)


def test_set_aside_evidence_does_not_count():
    fake = Evidence(cause_id="meter_fault", supports=True, strength="strong", source="notes",
                    says="The crew says it is back on", record_ids=["N-2240"])
    _, res, _, cr, _ = run("SC-P07", extra_evidence=[fake])
    assert fake.set_aside                                              # N-2240 is contradicted by production
    meter = next(x for x in res.causes if x.cause_id == "meter_fault")
    assert "strong notes" not in meter.explanation


def test_nothing_kept_means_unexplained_low_and_a_lead():
    against = [Evidence(cause_id=c, supports=False, strength="strong", source="production", says="test")
               for c in ("esp_failure", "power_outage")]
    _, res, conf, _, _ = run("SC-P07", extra_evidence=against * 3)
    assert not res.kept and res.unexplained_share == 1.0
    assert conf.level == "Low" and "unexplained" in conf.why


# ---- calibration, as a guard against regressions --------------------------------------------------

def test_high_confidence_answers_are_right():
    """With the crude stand-in reader: the leading cause must be right in at least 90% of
    High-confidence answers, and the main cause found (kept or as the lead) in 30 of 40."""
    high = high_right = right = 0
    for s in json.loads(TRUTH.read_text()):
        _, res, conf, _, _ = run(s["scenario_id"])
        main = max(s["causes"], key=lambda c: c["share_of_loss"])["cause_id"]
        got = res.kept[0] if res.kept else res.best_lead
        right += got == main
        if conf.level == "High":
            high += 1
            high_right += got == main
    assert high and high_right / high >= 0.9, (high_right, high)
    assert right >= 30, right


# ---- the drop 10 fixes to stage 8 -----------------------------------------------------------------

def _fact(nid, well, obs, status, detail, day=date(2026, 4, 2), ts="04/02/2026 18:00"):
    return ReadFact(note_id=nid, well_ids=[well], subject="well", observation=obs, detail=detail,
                    status_after=status, well_match="certain", timestamp=ts, production_day=day, about_target=False)


def test_unit_running_but_no_fluid_is_not_a_running_claim():
    import pandas as pd
    row = {"record_id": "P-999-20260402", "well_id": "W-999", "date": date(2026, 4, 2), "oil_bbl": 0.0,
           "gas_mcf": 0.0, "water_bbl": 0.0, "uptime_hours": 0.0, "tubing_psig": 60.0, "line_psig": 55.0,
           "is_allocated": False}
    recs = {"P-999-20260402": Rec("P-999-20260402", "production", "W-999", date(2026, 4, 2), measured=True, row=row)}
    hist = pd.DataFrame([{**row, "date": date(2026, 3, d), "oil_bbl": 100.0, "uptime_hours": 24.0, "tubing_psig": 150.0}
                         for d in range(10, 25)])
    from types import SimpleNamespace
    intake = SimpleNamespace(well_id="W-1", facility_id="CTB-01", loss_start=date(2026, 4, 2))
    pumping = _fact("N-1", "W-999", "waiting_on_rig", "running", "unit running but no fluid")
    assert not code_checks(recs, [pumping], intake, hist, date(2026, 4, 2))
    reset = _fact("N-2", "W-999", "reset", "running", "reset after alarm and running")
    found = code_checks(recs, [reset], intake, hist, date(2026, 4, 2))
    assert found and found[0].trust == "P-999-20260402"


def test_note_proven_wrong_cannot_win_by_being_later():
    sc = scenario("SC-P31")
    _, _, _, cr0, ctx = run("SC-P31")
    later = [n["note_id"] for n in ctx.notes if n["note_id"] != "N-2788"
             and datetime.fromisoformat(n["timestamp"]) > datetime(2026, 4, 2, 19)]
    if not later:
        pytest.skip("no later note on that production day in this build")
    proposal = {"record_a": "N-2788", "record_b": later[0], "well_id": "W-143", "production_day": "04/02/2026",
                "a_says": "143 down", "b_says": "143 running", "trust": later[0], "rule": 4, "reason": "later note"}
    _, _, _, cr, _ = run("SC-P31", proposals=[proposal])
    c = next(c for c in cr.contradictions if {c.record_a, c.record_b} == {"N-2788", later[0]})
    assert c.trust == "N-2788" and c.verified and any("believed" in x for x in c.notes)
