"""The evaluation harness (drop 13): scoring against the answer key, baselines, report.
Runs offline with the stand-ins."""

import json
from datetime import date
from types import SimpleNamespace

import pytest

from evaluation import run as ev
from evaluation.baselines import most_common, rule_of_thumb
from evaluation.metrics import score_one, summarise
from investigator.config import ROOT, load_config
from investigator.db import DataStore
from investigator.graph import investigate

CFG = load_config()
DB = ROOT / CFG["data"]["practice_db"]
TRUTH = ROOT / "ground_truth" / "practice.json"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="run python -m datagen.generate first")


def key(sid):
    return next(k for k in json.loads(TRUTH.read_text()) if k["scenario_id"] == sid)


def offline(k):
    return investigate(k["target_well_id"], date.fromisoformat(k["investigation_date"]), save=False,
                       **ev.offline_clients())


def test_w112_scores_well():
    k = key("SC-P07")
    r = score_one(k, offline(k))
    assert r["main_cause"] and r["main_kept"] and r["all_causes"] and r["scope"] and r["real_or_paper"]
    assert r["split_accuracy"] >= 0.9
    assert r["contradictions"] == 1 and r["contradictions_caught"] == 1


def test_w140_paper_loss_and_pad_contradiction():
    k = key("SC-P31")
    r = score_one(k, offline(k))
    assert r["real_or_paper"] and r["main_cause"] and r["contradictions_caught"] == r["contradictions"]


def test_split_accuracy_counts_unexplained_as_wrong():
    k = {"scenario_id": "X", "type": "clean", "target_well_id": "W-1", "causes": [{"cause_id": "scale", "share_of_loss": 1.0}],
         "is_real_loss": True, "red_herrings": [], "planted_contradictions": [], "expected_scope": "well",
         "window_start": "2026-03-01", "expected_shape": "gradual"}
    scores = SimpleNamespace(kept=[], best_lead="scale", unexplained_share=1.0, causes=[], real_loss="yes")
    out = {"scores": scores, "confidence": SimpleNamespace(level="Low"),
           "brief": SimpleNamespace(form=SimpleNamespace(not_the_cause=[])),
           "validation": SimpleNamespace(fixed=[], problems=[]),
           "candidates": SimpleNamespace(candidates=[], ruled_out=[]),
           "contradictions": SimpleNamespace(contradictions=[]),
           "intake": SimpleNamespace(loss_start=date(2026, 3, 1), shape="gradual"),
           "scoping": SimpleNamespace(scope="well"), "path": [], "llm_calls": [], "run": {"seconds": 0}}
    r = score_one(k, out)
    assert r["main_cause"] and not r["main_kept"] and r["split_accuracy"] == 0.0


def test_baselines():
    st = DataStore(DB, as_of=date(2026, 7, 1))
    assert most_common(st) in ("esp_failure", "rod_pump_failure")
    st.close()
    i = SimpleNamespace(well_type="oil", lift_type="esp", shape="sudden")
    assert rule_of_thumb(i) == "esp_failure"
    assert rule_of_thumb(SimpleNamespace(well_type="gas", lift_type="natural_flow", shape="gradual")) == "liquid_loading"


def test_report_files(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "OUT", tmp_path)
    s = ev.run("practice", offline=True, only=["SC-P07", "SC-P31"])
    assert s["scenarios"] == 2 and not s["errors"]
    md = (tmp_path / "practice_offline_report.md").read_text()
    assert "| Main cause right |" in md and "Nearest past case" in md and "Is the confidence honest?" in md
    assert (tmp_path / "practice_offline_results.csv").exists()
    assert (tmp_path / "practice" / "traces" / "W-112_20260315.json").exists()


def test_summary_rates():
    rows = [{"main_cause": True, "main_kept": True, "all_causes": True, "split_accuracy": 1.0, "scope": True,
             "real_or_paper": True, "herrings": 0, "herrings_avoided": True, "herrings_named": True,
             "contradictions": 1, "contradictions_caught": 1, "invented_ids": 0, "brief_problems": 0, "start": True,
             "shape": True, "second_look": False, "calls": 4, "cache_hits": 3, "tokens": 10, "seconds": 1.0,
             "confidence": "High", "type": "clean"}]
    s = summarise(rows)
    assert s["main_cause"] == (1, 1) and s["by_confidence"]["High"] == (1, 1) and s["contradictions"] == (1, 1)
