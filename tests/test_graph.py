"""The LangGraph graph (drop 12): its three branches, and the command line.

Offline: keyword stand-in for note reading, silent contradiction model, and a brief writer
that returns nothing so the code writes the brief.
"""

import json
import tempfile
from datetime import date

import pytest
from typer.testing import CliRunner

from investigator.cli import app
from investigator.config import ROOT, load_config
from investigator.graph import investigate
from investigator.llm.client import LLMClient
from tests.fakes import keyword_reader

CFG = load_config()
DB = ROOT / CFG["data"]["practice_db"]
TRUTH = ROOT / "ground_truth" / "practice.json"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="run python -m datagen.generate first")


def mk(transport):
    return LLMClient(CFG, transport=transport, cache_dir=tempfile.mkdtemp(), use_cache=False)


def run(s, **kw):
    return investigate(s["target_well_id"], date.fromisoformat(s["investigation_date"]),
                       note_client=mk(keyword_reader()), check_client=mk(lambda **k: {"input": {"contradictions": []}}),
                       brief_client=mk(lambda **k: {"input": None}), save=False, **kw)


def key():
    return json.loads(TRUTH.read_text())


def sc(sid):
    return next(s for s in key() if s["scenario_id"] == sid)


def test_single_route_path_for_w112():
    out = run(sc("SC-P07"))
    assert out["path"] == ["intake", "reality_check", "scoping", "context", "note_reading", "candidates", "evidence",
                           "contradictions", "scoring", "confidence", "brief", "validate"]
    assert out["group_loss"] is None and out["first_pass"] is None


def test_shared_route_adds_the_group_loss():
    s = next(x for x in key() if x["type"] == "shared")
    out = run(s)
    assert "group_loss" in out["path"]
    gl = out["group_loss"]
    assert gl["wells"] >= 3 and gl["lost_boe"] > 0
    assert "GROUP LOSS" in out["findings"]


def test_low_confidence_gets_one_wider_look():
    for s in key():
        out = run(s)
        if "wider_look" in out["path"]:
            assert out["path"].count("wider_look") == 1                # never more than once
            assert out["first_pass"]["confidence"] == "Low"
            assert "SECOND LOOK" in out["findings"]
            i = out["path"].index("wider_look")
            assert out["path"][i + 1:i + 3] == ["evidence", "contradictions"]
            break
    else:
        pytest.skip("no Low-confidence scenario in this build")


def test_wider_look_can_be_switched_off():
    for s in key():
        out = run(s, wider=False)
        assert "wider_look" not in out["path"]
        if out["confidence"].level == "Low":
            break


def test_review_pause_approve_and_correct():
    seen = []

    def approve(brief):
        seen.append(brief.form.headline)
        return "yes"
    out = run(sc("SC-P07"), review=approve)
    assert seen and out["path"][-1] == "review" and out["review"]["approved"]
    assert "## Engineer review\nApproved." in out["brief"].markdown

    out = run(sc("SC-P07"), review=lambda b: "Pump hand found a burnt motor lead, not a pump fault")
    assert out["review"]["decision"] == "correct" and "burnt motor lead" in out["brief"].markdown

    out = run(sc("SC-P07"), review=lambda b: {"decision": "reject", "comment": "wrong well"})
    assert not out["review"]["approved"] and out["brief"].markdown.startswith("> **REJECTED")


def test_review_answers_are_read_sensibly():
    from investigator.graph import read_review
    for word in ("yes", "correct", "Correct.", "looks good", "OK", "1", "yes, correct"):
        assert read_review(word) == ("approve", None), word
    assert read_review("reject not this well") == ("reject", "not this well")
    assert read_review("2 motor lead burnt") == ("correct", "motor lead burnt")
    assert read_review("the outage was 9 hours") == ("correct", "the outage was 9 hours")
    assert read_review({"decision": "approve"}) == ("approve", None)


def test_review_has_no_checkpoint_warnings(caplog, recwarn):
    """LangGraph logs a warning for every model type it was not told about (13 of them
    before the fix). The checkpointer now registers investigator.models."""
    run(sc("SC-P07"), review=lambda b: "yes")
    assert "unregistered type" not in caplog.text
    assert not [w for w in recwarn if "unregistered type" in str(w.message)]


# ---- command line ----------------------------------------------------------------------------

def test_cli_scenarios_and_morning():
    r = CliRunner().invoke(app, ["scenarios"])
    assert r.exit_code == 0 and "SC-P07" in r.output and "W-112" in r.output
    r = CliRunner().invoke(app, ["morning", "--date", "03/14/2026", "--top", "5"])
    assert r.exit_code == 0 and "Morning list for production day 03/14/2026" in r.output and "W-112" in r.output


def test_cli_needs_a_well_or_scenario():
    r = CliRunner().invoke(app, ["investigate"])
    assert r.exit_code != 0
