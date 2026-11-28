"""Stage 8: contradictions, plus the drop 9 fixes to note reading and the weather rule.

A stand-in plays Sonnet's part, so these run offline. The live test calls the real model
only when RUN_LIVE=1.
"""

import json
import os
import tempfile
from datetime import date

import pytest

from investigator.candidates import run_candidates
from investigator.config import ROOT, load_config
from investigator.context import run_context
from investigator.contradictions import run_contradictions
from investigator.db import DataStore
from investigator.evidence import run_evidence
from investigator.intake import run_intake
from investigator.llm.client import LLMClient
from investigator.llm.prompts import load_prompt
from investigator.models import Evidence
from investigator.note_reading import run_note_reading
from investigator.reality_check import run_reality_check
from investigator.scoping import run_scoping
from tests.fakes import keyword_reader

CFG = load_config()
DB = ROOT / CFG["data"]["practice_db"]
TRUTH = ROOT / "ground_truth" / "practice.json"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="run python -m datagen.generate first")


def scenario(sid):
    return next(s for s in json.loads(TRUTH.read_text()) if s["scenario_id"] == sid)


def checker(proposals):
    """A stand-in for Sonnet that proposes the given contradictions."""
    def send(**kw):
        send.user = kw["messages"][0]["content"]
        return {"input": {"contradictions": proposals}, "input_tokens": 0, "output_tokens": 0}
    return LLMClient(CFG, transport=send, cache_dir=tempfile.mkdtemp(), use_cache=False), send


def stages(sid, proposals=()):
    sc = scenario(sid)
    st = DataStore(DB, as_of=date.fromisoformat(sc["investigation_date"]))
    i = run_intake(st, sc["target_well_id"])
    r = run_reality_check(st, i)
    s = run_scoping(st, i, r)
    c = run_context(st, i, s)
    n = run_note_reading(st, i, c, LLMClient(CFG, transport=keyword_reader(), cache_dir=tempfile.mkdtemp(),
                                             use_cache=False))
    ev = run_evidence(st, i, r, s, c, n, run_candidates(i, s))
    client, send = checker(list(proposals))
    res = run_contradictions(st, i, r, c, n, ev, client)
    st.close()
    return sc, res, ev, n, send


def pair(c):
    return frozenset((c.record_a, c.record_b))


def proposal(a, b, trust, rule=1, well="W-112", day="03/14/2026"):
    return {"record_a": a, "record_b": b, "well_id": well, "production_day": day, "a_says": "x", "b_says": "y",
            "trust": trust, "rule": rule, "reason": "z"}


# ---- the showcases, with a silent model: the code's own checks ------------------------------

def test_w112_hopeful_note_caught_by_code():
    sc, res, *_ = stages("SC-P07")
    c = next(c for c in res.contradictions if pair(c) == frozenset(("N-2240", "P-112-20260314")))
    assert c.trust == "P-112-20260314" and c.rule == 1 and c.verified and c.found_by == "code"


def test_w140_hidden_downtime_caught_and_adds_evidence():
    sc, res, *_ = stages("SC-P31")
    c = next(c for c in res.contradictions if "N-2788" in pair(c))
    assert c.trust == "N-2788" and c.distrust.startswith("P-143-") and c.rule == 5 and c.verified
    added = [e for e in res.added_evidence if e.cause_id == "allocation_error"]
    assert added and added[0].strength == "strong" and added[0].source == "notes"
    assert len({(e.record_ids[1]) for e in added}) == len(added)           # one per hidden-downtime well-day


def test_most_planted_contradictions_caught_without_the_model():
    key = json.loads(TRUTH.read_text())
    planted = caught = 0
    for s in key:
        if not s["planted_contradictions"]:
            continue
        _, res, *_ = stages(s["scenario_id"])
        notes_found = {c.record_a for c in res.contradictions} | {c.record_b for c in res.contradictions}
        for p in s["planted_contradictions"]:
            planted += 1
            note = p["record_a"] if p["record_a"].startswith("N-") else p["record_b"]
            caught += note in notes_found        # a pad note may be caught against any well it names
    assert caught >= planted - 1, (caught, planted)


# ---- the model's proposals, checked by code ---------------------------------------------------------

def test_model_finding_merged_and_wrong_trust_corrected():
    _, res, *_ = stages("SC-P07", [proposal("N-2240", "P-112-20260314", trust="N-2240", rule=4)])
    c = next(c for c in res.contradictions if pair(c) == frozenset(("N-2240", "P-112-20260314")))
    assert c.found_by == "both" and c.trust == "P-112-20260314"
    assert any("code trusts P-112-20260314" in x for x in c.notes)


def test_invented_and_mismatched_records_rejected():
    _, res, *_ = stages("SC-P07", [proposal("N-9999", "P-112-20260314", trust="P-112-20260314"),
                                   proposal("N-2231", "N-2231", trust="N-2231"),
                                   proposal("N-2240", "P-112-20260313", trust="P-112-20260313")])
    text = " | ".join(res.rejected)
    assert "N-9999 not in the case file" in text
    assert "cannot contradict itself" in text
    assert "different production days" in text


def test_untestable_claim_kept_but_unconfirmed():
    _, res, *_ = stages("SC-P07", [proposal("N-2231", "EV-031", trust="EV-031", rule=4)])
    c = next(c for c in res.contradictions if pair(c) == frozenset(("N-2231", "EV-031")))
    assert c.found_by == "model" and not c.verified
    assert any("could not test" in x for x in c.notes)


def test_case_file_has_ids_and_production_days():
    _, _, _, _, send = stages("SC-P07")
    assert "P-112-20260314" in send.user and "N-2240" in send.user and "day 03/14/2026" in send.user
    assert "EV-031" in send.user


def test_note_evidence_resting_on_a_distrusted_note_is_set_aside():
    sc, res, ev, n, _ = stages("SC-P07")
    fake = Evidence(cause_id="esp_failure", supports=False, strength="moderate", source="notes",
                    says="The crew says it is back on", record_ids=["N-2240"])
    ev.items.append(fake)
    # Re-run stage 8 with the extra item in place.
    st = DataStore(DB, as_of=date.fromisoformat(sc["investigation_date"]))
    i = run_intake(st, "W-112")
    r = run_reality_check(st, i)
    c = run_context(st, i, run_scoping(st, i, r))
    client, _ = checker([])
    res2 = run_contradictions(st, i, r, c, n, ev, client)
    st.close()
    assert fake.set_aside and "N-2240" in fake.set_aside
    assert res2.discounted


def test_prompt_has_the_trust_rules():
    p = load_prompt("contradiction_checker")
    for words in ("A measured value beats a crew note", "allocated", "30 days", "later note", "pressure agrees"):
        assert words in p.system


# ---- the drop 9 fixes --------------------------------------------------------------------------

def test_rounds_done_is_not_a_road_closure():
    _, _, ev, _, _ = stages("SC-P15")
    weather = [e for e in ev.items if e.cause_id == "weather_access" and e.supports and e.source == "notes"]
    assert not any("rouds" in e.says.lower() or "roads done" in e.says.lower() for e in weather)


def test_missed_well_mentions_are_reported(tmp_path):
    sc = scenario("SC-P07")
    st = DataStore(DB, as_of=date.fromisoformat(sc["investigation_date"]))
    i = run_intake(st, "W-112")
    r = run_reality_check(st, i)
    c = run_context(st, i, run_scoping(st, i, r))

    def lazy(**kw):           # a reader that ignores every well remark
        return {"input": {"facts": []}}
    n = run_note_reading(st, i, c, LLMClient(CFG, transport=lazy, cache_dir=tmp_path))
    st.close()
    assert any("W-112" in m and "N-2231" in m for m in n.missed_mentions)


def test_note_reader_prompt_is_version_1_2():
    p = load_prompt("note_reader")
    assert p.version == "1.2" and "Every well a note names" in p.system and "hi level" in p.system


# ---- live (only when asked) ---------------------------------------------------------------------

@pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="set RUN_LIVE=1 to call the real models")
def test_live_contradictions_w112():
    sc = scenario("SC-P07")
    st = DataStore(DB, as_of=date.fromisoformat(sc["investigation_date"]))
    i = run_intake(st, "W-112")
    r = run_reality_check(st, i)
    s = run_scoping(st, i, r)
    c = run_context(st, i, s)
    n = run_note_reading(st, i, c, LLMClient(CFG))
    ev = run_evidence(st, i, r, s, c, n, run_candidates(i, s))
    res = run_contradictions(st, i, r, c, n, ev, LLMClient(CFG))
    st.close()
    c = next(c for c in res.contradictions if pair(c) == frozenset(("N-2240", "P-112-20260314")))
    assert c.trust == "P-112-20260314"
    assert not [x for x in res.rejected if "not in the case file" in x]
