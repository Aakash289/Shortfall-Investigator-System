"""Stages 11 and 12 (brief, validation, trace) and the similar past cases.

Offline: the keyword stand-in reads notes, the contradiction model is silent, and the brief
writer is a stand-in that returns either nothing (so the code writes the brief) or a form
with planted mistakes (so stage 12 has something to catch). The live test uses real Sonnet.
"""

import json
import os
import tempfile
from datetime import date

import pytest

from investigator.config import ROOT, load_config
from investigator.llm.client import LLMClient
from investigator.llm.prompts import load_prompt
from investigator.pipeline import investigate
from investigator.validate import save_trace
from tests.fakes import keyword_reader

CFG = load_config()
DB = ROOT / CFG["data"]["practice_db"]
TRUTH = ROOT / "ground_truth" / "practice.json"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="run python -m datagen.generate first")


def scenario(sid):
    return next(s for s in json.loads(TRUTH.read_text()) if s["scenario_id"] == sid)


def mk(transport):
    return LLMClient(CFG, transport=transport, cache_dir=tempfile.mkdtemp(), use_cache=False)


def run(sid, brief_answer=None):
    s = scenario(sid)
    return investigate(s["target_well_id"], date.fromisoformat(s["investigation_date"]),
                       note_client=mk(keyword_reader()),
                       check_client=mk(lambda **k: {"input": {"contradictions": []}}),
                       brief_client=mk(lambda **k: {"input": brief_answer}), save=False)


# ---- the code-written brief ------------------------------------------------------------------

def test_template_brief_for_w112():
    out = run("SC-P07")
    b, v = out["brief"], out["validation"]
    assert b.source == "template" and v.passed
    assert [c.cause_id for c in b.form.causes] == ["esp_failure", "power_outage"]
    md = b.markdown
    assert md.startswith("# W-112") and "## Causes" in md and "N-2240" in md
    assert "Confidence: High" in md and "## Similar past cases" in md
    assert "model unavailable" in md


def test_w087_brief_names_the_red_herrings_and_the_clue():
    out = run("SC-P15")
    md = out["brief"].markdown
    assert "Looked guilty, but ruled out" in md and "EV-034" in md
    assert "SCALE INHIBITOR" in md
    assert "Confidence: Medium" in md or "Confidence: High" in md


def test_w140_brief_says_paper_only():
    out = run("SC-P31")
    assert "paper" in out["brief"].form.headline.lower()
    assert out["validation"].passed


# ---- stage 12 catches the model's mistakes -----------------------------------------------------

def bad_form():
    return {
        "headline": "W-112 is down from a failed ESP, about 42% worse than usual [N-9999].",
        "what_happened": "The pump stopped on 03/14 [P-112-20260314] after trips [N-2231] [WT-0000].",
        "causes": [
            {"cause_id": "esp_failure", "share_pct": 90, "lost_boe": 280.0, "why": "Would not restart [N-2231].",
             "record_ids": ["N-2231", "N-0000"]},
            {"cause_id": "scale", "share_pct": 10, "lost_boe": 30.0, "why": "Maybe scale.", "record_ids": []},
        ],
        "not_the_cause": [],
        "records_to_doubt": [{"record_id": "N-2240", "why": "Says back on but ran 0 hours."},
                             {"record_id": "N-7777", "why": "Invented."}],
        "confidence_note": "Pretty sure.",
        "next_steps": ["Send the pump hand to pull the ESP."],
    }


def test_validation_fixes_and_flags_model_mistakes():
    out = run("SC-P07", brief_answer=bad_form())
    b, v = out["brief"], out["validation"]
    assert b.source == "model"
    causes = {c.cause_id: c for c in b.form.causes}
    assert set(causes) == {"esp_failure", "power_outage"}                    # scale removed, outage added
    assert causes["esp_failure"].share_pct == 69 and "N-0000" not in causes["esp_failure"].record_ids
    assert "[N-9999]" not in b.form.headline and "[WT-0000]" not in b.form.what_happened
    assert [d.record_id for d in b.form.records_to_doubt] == ["N-2240"]
    assert b.form.confidence_note.startswith("High")
    joined = " ".join(v.fixed)
    for words in ("Removed scale", "Added power_outage", "set to stage 9", "N-9999", "N-7777", "Confidence note"):
        assert words in joined, words
    assert any("42" in p for p in v.problems) and not v.passed
    assert "Check before use" in b.markdown


def test_paper_loss_headline_must_say_so():
    form = bad_form()
    form["causes"] = [{"cause_id": "allocation_error", "share_pct": 100, "lost_boe": 1.0, "why": "x", "record_ids": []}]
    form["headline"] = "W-140 is short."
    form["what_happened"] = "Allocation."
    out = run("SC-P31", brief_answer=form)
    assert any("paper only" in p for p in out["validation"].problems)


# ---- similar past cases ---------------------------------------------------------------------------

def test_similar_past_cases_for_w112_are_esp_failures():
    out = run("SC-P07")
    sim = out["brief"].similar_cases
    assert sim and sim[0].cause_id == "esp_failure" and sim[0].similarity >= 0.6
    # Past cases are a reminder only: nothing in the evidence comes from them.
    assert not any("PC-" in r for e in out["evidence"].items for r in e.record_ids)


# ---- the trace -------------------------------------------------------------------------------------

def test_trace_and_brief_files(tmp_path):
    out = run("SC-P07")
    stages = {k: out[k] for k in ("intake", "scores", "confidence", "brief", "validation", "llm_calls")}
    tpath, bpath = save_trace(stages, dict(out["run"]), out["brief"].markdown, tmp_path)
    body = json.loads(tpath.read_text())
    assert tpath.name == "W-112_20260315.json" and bpath.name == "W-112_20260315.md"
    assert body["run"]["well_id"] == "W-112" and body["run"]["trace_hash"]
    assert body["stages"]["scores"]["kept"] == ["esp_failure", "power_outage"]
    assert any(c["prompt_id"] == "note_reader" for c in body["stages"]["llm_calls"])
    assert bpath.read_text().startswith("# W-112")


def test_brief_prompt_has_the_rules():
    p = load_prompt("brief_writer")
    assert "production engineer" in p.system and "Copy every" in p.system and "Never invent an ID" in p.system


# ---- live (only when asked) ---------------------------------------------------------------------------

@pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="set RUN_LIVE=1 to call the real models")
def test_live_brief_w112():
    s = scenario("SC-P07")
    out = investigate("W-112", date.fromisoformat(s["investigation_date"]), save=True)
    assert out["brief"].source == "model"
    assert [c.cause_id for c in out["brief"].form.causes] == ["esp_failure", "power_outage"]
    assert "N-2231" in out["brief"].markdown and "N-2240" in out["brief"].markdown
    assert not out["validation"].problems, out["validation"].problems
