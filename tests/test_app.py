"""Tests for the demo screen (drop 14). Offline: stand-ins replace the models."""

import os
from datetime import date

import pytest

os.environ["SHORTFALL_OFFLINE"] = "1"

from app import data, views  # noqa: E402
from evaluation.run import offline_clients  # noqa: E402
from investigator.graph import Investigation  # noqa: E402

DAY = date(2026, 3, 14)          # production day; W-112 is investigated the next morning


def test_morning_list_and_table():
    ml, counts, wells = data.load_morning("practice", DAY)
    assert counts["Shortfall"] > 0
    t = data.table_for(ml, "Shortfall")
    assert t.iloc[0]["Well"] == "W-112"                 # biggest loss first
    assert "Label" not in t.columns                     # one label shown: no need to repeat it
    assert t["Gap %"].dtype.kind == "f"                 # numbers stay numbers, so sorting is numeric
    assert "Label" in data.table_for(ml, "All").columns
    d = data.well_details(ml, wells, "W-112")
    assert d["lift"].startswith("ESP") and d["feeder"] == "F-7" and d["battery"] == "CTB-04"
    assert "Usual wobble" in views.well_card(d)


def test_scenario_picker_hides_the_answer():
    sc = data.scenarios("practice")
    p07 = next(s for s in sc if s["id"] == "SC-P07")
    assert p07["well_id"] == "W-112" and p07["production_day"] == DAY
    assert "esp" not in p07["label"].lower() and "multi" not in p07["label"].lower()


def test_investigation_pauses_and_resumes():
    seen = []
    inv = Investigation("W-112", date(2026, 3, 15), "practice", review=True, **offline_clients())
    assert inv.run(on_step=seen.append) is True         # stopped for the review
    assert seen[0] == "intake" and "validate" in seen
    assert "Engineer review" not in inv.state["brief"].markdown
    inv.resume({"decision": "reject", "comment": "wrong well"})
    out = inv.result(save=False)
    assert out["review"]["decision"] == "reject"
    assert out["brief"].markdown.startswith("> **REJECTED")


def test_views_from_a_run():
    inv = Investigation("W-112", date(2026, 3, 15), "practice", review=False, **offline_clients())
    assert inv.run() is False
    out = inv.result(save=False)
    st = inv.state
    head = views.brief_header(st)
    assert "Confidence: High" in head and "ESP failure 69%" in head
    s = views.scores_table(st)
    assert s.iloc[0]["Cause"] == "ESP failure" and s.iloc[0]["Kept"] == "Yes" and len(s) == 16
    assert "Rod pump failure" in views.ruled_out_md(st)
    ev = views.evidence_table(st, "esp_failure")
    assert "+3 strong" in set(ev["Points"])
    assert "N-2240" in views.contradictions_md(st)
    assert len(views.calls_table(out)) == len(out["llm_calls"])
    assert "Checked by code" in views.run_footer(out)


def test_app_steps_and_decision(tmp_path, monkeypatch):
    from app import ui
    import investigator.graph as g
    real = g.save_trace
    monkeypatch.setattr(g, "save_trace", lambda st, info, md: real(st, info, md, tmp_path))   # keep real outputs safe
    from investigator import sources
    monkeypatch.setattr(sources, "OUT_DIR", tmp_path / "sources")
    steps = list(ui.investigation_steps({"split": "practice", "day": DAY.isoformat()}, "w-112", True, True))
    last = steps[-1]
    assert last["src_pdf"].endswith("W-112_20260315_sources.pdf") and str(tmp_path) in last["src_csv"]
    assert "Sources traced for W-112" in last["src_head"] and len(last["src_cited"]) > 0
    assert "SELECT * FROM" in ui.views.src_detail(ui.PACKS[last["run_id"]], last["src_cited"].iloc[0]["Record ID"])
    assert last["review_box"] is True and last["files"] is None          # nothing saved before the review
    assert ui.decide(last["run_id"], "Approve with a correction", "")["review_note"].startswith("**Please type")
    d = ui.decide(last["run_id"], "Approve", "")
    assert str(tmp_path) in d["files"][0]
    assert d["brief"].endswith("Approved.") and len(d["files"]) == 3
    assert d["files"][0].endswith(".pdf") and d["files"][1].endswith(".md")      # PDF first, for download
    assert "no longer waiting" in ui.decide(last["run_id"], "Approve", "")["review_note"]


def test_evaluation_views(tmp_path, monkeypatch):
    import json
    s = {"scenarios": 2, "main_cause": [1, 2], "scope": [2, 2], "real_or_paper": [2, 2], "all_causes": [1, 2],
         "split_accuracy": 0.5, "herrings_avoided": [1, 1], "contradictions": [1, 1], "invented_ids": 0,
         "start": [1, 2], "shape": [2, 2], "calls": 8, "tokens": 1000,
         "by_confidence": {"High": [1, 1], "Medium": [0, 1], "Low": [0, 0]}}
    (tmp_path / "heldout_summary.json").write_text(json.dumps(s))
    (tmp_path / "heldout_results.csv").write_text(
        "scenario_id,truth,found,confidence,main_cause\nSC-H01,paraffin 100%,(nothing),Low,False\n")
    monkeypatch.setattr(data, "EVAL_DIR", tmp_path)
    ev = data.load_eval("heldout")
    assert ev["mode"] == "live"
    assert "50%" in views.eval_tiles(ev, None)
    assert "Live run" in views.eval_caption(ev)
    assert views.eval_rows(ev).iloc[0]["Main right"] == "No"
    assert "stricter" not in " ".join(views.eval_checks(ev)["Check"])
    assert data.load_eval("practice") is None


def test_screen_builds():
    pytest.importorskip("gradio")
    from app.ui import build_demo
    assert build_demo() is not None


def test_date_range_and_day_buttons():
    from app import ui
    first, last = data.date_range("practice")
    assert first == date(2026, 1, 1) and last == date(2026, 6, 29)
    assert "01/01/2026 to 06/29/2026" in views.range_md(first, last, data.WARMUP_DAYS)
    assert ui.shift_day("Practice", "03/14/2026", -4) == "03/10/2026"
    assert ui.shift_day("Practice", "06/29/2026", 1) == "06/29/2026"        # stays inside the data
    table, msg, meta = ui.load_list("Practice", "07/10/2026", "Shortfall")
    assert meta is None and "No data for 07/10/2026" in msg


def test_speed_tokens_and_cost_per_stage(tmp_path):
    """Each stage is timed, model calls land on the stage that made them, tokens are priced,
    and a repeat from the cache costs nothing but remembers what a fresh run would cost."""
    from investigator.llm.client import LLMClient
    from tests.fakes import keyword_reader

    def tokens(inner, i, o):
        def send(**kw):
            r = dict(inner(**kw))
            r.update(input_tokens=i, output_tokens=o)
            return r
        return send
    mk = lambda t: LLMClient(transport=t, cache_dir=tmp_path)
    outs = []
    for _ in range(2):
        inv = Investigation("W-112", date(2026, 3, 15), "practice",
                            note_client=mk(tokens(keyword_reader(), 3000, 1500)),
                            check_client=mk(tokens(lambda **k: {"input": {"contradictions": []}}, 5000, 400)),
                            brief_client=mk(tokens(lambda **k: {"input": None}, 2000, 800)))
        inv.run()
        outs.append(inv.result(save=False))
    first, again = outs
    rows = {r["stage"]: r for r in first["speed_and_cost"]["stages"]}
    assert rows["5 Notes (model)"]["calls"] == 2 and rows["1 Intake"]["calls"] == 0
    # Sonnet contradiction check: 5000 in x $2/M + 400 out x $10/M = $0.014
    assert abs(rows["8 Contradictions (model)"]["cost"] - 0.014) < 1e-9
    t1, t2 = first["speed_and_cost"]["total"], again["speed_and_cost"]["total"]
    assert t2["cached"] == 3 and t2["cost"] < t1["cost"]
    assert abs(t2["fresh_cost"] - t1["fresh_cost"]) < 1e-9          # the cache remembers the original cost
    table = views.speed_table(first)
    assert table.iloc[-1]["Stage"] == "Total" and "tokens" in views.speed_summary(first)
