"""Run the investigator on every scenario and write the evaluation report.

    python -m evaluation.run --split practice
    python -m evaluation.run --split heldout
    python -m evaluation.run --split practice --only SC-P07 --only SC-P31
    python -m evaluation.run --split practice --offline        (stand-ins, no API key, for checking the harness)

Plain words: for each planted scenario this runs the full investigation (the same graph
as `python -m investigator investigate`), scores the answer against the answer key with
evaluation/metrics.py, scores the three baselines, and writes:

    outputs/eval/<split>_report.md      the report to read and to quote in the presentation
    outputs/eval/<split>_results.csv    one row per scenario, every check
    outputs/eval/<split>_summary.json   the totals
    outputs/eval/<split>/traces/        the full trace and brief for every scenario

The first live run calls Haiku and Sonnet about four times per scenario. Every answer is
cached, so running it again is quick and free and gives exactly the same results.
The practice set is for tuning. The held-back set is only ever run to report.
"""

from __future__ import annotations

import argparse
import csv
import json
import tempfile
import time
import traceback
from datetime import date
from pathlib import Path

from evaluation.baselines import most_common, score_baselines
from evaluation.metrics import score_one, summarise
from investigator.config import ROOT, load_config
from investigator.db import DataStore
from investigator.graph import investigate
from investigator.validate import save_trace

OUT = ROOT / "outputs" / "eval"


def offline_clients():
    """Stand-ins for checking the harness without an API key (tests/fakes.py)."""
    from investigator.llm.client import LLMClient
    from tests.fakes import keyword_reader
    mk = lambda t: LLMClient(transport=t, cache_dir=tempfile.mkdtemp(), use_cache=False)
    return dict(note_client=mk(keyword_reader()), check_client=mk(lambda **k: {"input": {"contradictions": []}}),
                brief_client=mk(lambda **k: {"input": None}))


def pct(pair):
    k, n = pair
    return f"{k}/{n} ({k / n:.0%})" if n else "n/a"


def run(split: str, offline: bool = False, only: list[str] | None = None) -> dict:
    cfg = load_config()
    key = json.loads((ROOT / "ground_truth" / f"{split}.json").read_text())
    if only:
        key = [k for k in key if k["scenario_id"] in only]
    rows, base_rows, errors = [], [], []
    store = DataStore(ROOT / cfg["data"][f"{split}_db"], as_of=date(2026, 7, 1))
    common = most_common(store)
    trace_dir = OUT / split
    t0 = time.time()
    for n, k in enumerate(key, 1):
        sid = k["scenario_id"]
        try:
            out = investigate(k["target_well_id"], date.fromisoformat(k["investigation_date"]), split, save=False,
                              config=cfg, **(offline_clients() if offline else {}))
            stages = {x: out.get(x) for x in out if x not in ("run", "trace_path", "brief_path")}
            save_trace(stages, dict(out["run"]), out["brief"].markdown, trace_dir)
            r = score_one(k, out)
            st = DataStore(ROOT / cfg["data"][f"{split}_db"], as_of=date.fromisoformat(k["investigation_date"]))
            b = score_baselines(k, out, st, common)
            st.close()
            rows.append(r)
            base_rows.append(b)
            mark = "right" if r["main_cause"] else "MISS "
            print(f"[{n:2}/{len(key)}] {sid:7} {mark} {r['confidence']:6}  truth: {r['truth']:38}  found: {r['found']}")
        except Exception as e:                       # one bad scenario must not stop the run
            errors.append({"scenario_id": sid, "error": f"{type(e).__name__}: {e}",
                           "trace": traceback.format_exc(limit=3)})
            print(f"[{n:2}/{len(key)}] {sid:7} ERROR {type(e).__name__}: {e}")
    store.close()

    summary = summarise(rows)
    for name in ("most_common", "rule_of_thumb", "nearest_case"):
        summary[f"baseline_{name}"] = {m: (sum(b[name][m] for b in base_rows), len(base_rows))
                                       for m in ("main_cause", "real_or_paper", "scope")}
    summary.update({"split": split, "mode": "offline stand-ins" if offline else "live models",
                    "errors": errors, "wall_seconds": round(time.time() - t0, 1)})

    OUT.mkdir(parents=True, exist_ok=True)
    stem = f"{split}{'_offline' if offline else ''}"
    with open(OUT / f"{stem}_results.csv", "w", newline="", encoding="utf-8") as fh:
        if rows:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    (OUT / f"{stem}_summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    (OUT / f"{stem}_report.md").write_text(report(summary, rows), encoding="utf-8")
    print(f"\nReport: {OUT / f'{stem}_report.md'}")
    return summary


def report(s: dict, rows: list[dict]) -> str:
    if not rows:
        return "# Evaluation\n\nNo scenario ran.\n"
    title = "Practice set (used for tuning)" if s["split"] == "practice" else "Held-back set (never tuned on)"
    L = [f"# Evaluation: {title}", "",
         f"{s['scenarios']} scenarios, {s['mode']}. {s['calls']} model calls ({s['cache_hits']} from the cache), "
         f"{s['tokens']:,} tokens, about ${s.get('cost', 0):.2f} in model costs (calls from the cache cost nothing), "
         f"{s['wall_seconds']:.0f} seconds.", ""]
    if s["errors"]:
        L += [f"**{len(s['errors'])} scenario(s) failed to run:** " + ", ".join(e["scenario_id"] for e in s["errors"]), ""]
    L += ["## Headline", "", "| Check | Investigator | Most common cause | Rule of thumb | Nearest past case |",
          "|---|---|---|---|---|"]
    b = {n: s[f"baseline_{n}"] for n in ("most_common", "rule_of_thumb", "nearest_case")}
    L.append(f"| Main cause right | {pct(s['main_cause'])} | " + " | ".join(pct(b[n]['main_cause']) for n in b) + " |")
    L.append(f"| Real or paper loss right | {pct(s['real_or_paper'])} | " + " | ".join(pct(b[n]['real_or_paper']) for n in b) + " |")
    L.append(f"| Scope right | {pct(s['scope'])} | " + " | ".join(pct(b[n]['scope']) for n in b) + " |")
    L += ["", "## Everything the investigator is checked on", "", "| Check | Result |", "|---|---|",
          f"| Main cause right (kept, or as the lead when nothing is kept) | {pct(s['main_cause'])} |",
          f"| Main cause kept (stricter) | {pct(s['main_kept'])} |",
          f"| Every cause with 10% or more of the loss kept | {pct(s['all_causes'])} |",
          f"| Loss split accuracy (1.0 = perfect) | {s['split_accuracy']:.2f} |",
          f"| Scope right | {pct(s['scope'])} |",
          f"| Real or paper loss right | {pct(s['real_or_paper'])} |",
          f"| Red herrings not kept as a cause | {pct(s['herrings_avoided'])} |",
          f"| Red herrings named in \"ruled out\" | {pct(s['herrings_named'])} |",
          f"| Planted contradictions caught | {pct(s['contradictions'])} |",
          f"| Record IDs the model invented (all removed by stage 12) | {s['invented_ids']} |",
          f"| Briefs with an unresolved flag | {s['brief_problems']} |",
          f"| Loss start within 2 days | {pct(s['start'])} |",
          f"| Sudden or gradual right | {pct(s['shape'])} |",
          f"| Second look taken | {s['second_look']} of {s['scenarios']} |", "",
          "## Is the confidence honest?", "",
          "If the confidence level means anything, High answers should almost always be right and Low answers often wrong.", "",
          "| Confidence | Scenarios | Main cause right |", "|---|---|---|"]
    for lvl, (k, n) in s["by_confidence"].items():
        L.append(f"| {lvl} | {n} | {pct((k, n))} |")
    L += ["", "## By kind of scenario", "", "| Kind | Main cause right |", "|---|---|"]
    for t, pair in s["by_type"].items():
        L.append(f"| {t.replace('_', ' ')} | {pct(pair)} |")
    L += ["", "## Every scenario", "", "| Scenario | Kind | Truth | Found | Confidence | Main | Split | Scope | Real/paper |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['scenario_id']} | {r['type'].replace('_', ' ')} | {r['truth']} | {r['found']} | {r['confidence']} | "
                 f"{'yes' if r['main_cause'] else 'no'} | {r['split_accuracy']:.2f} | {'yes' if r['scope'] else 'no'} | "
                 f"{'yes' if r['real_or_paper'] else 'no'} |")
    misses = [r for r in rows if not r["main_cause"]]
    if misses:
        L += ["", "## The misses", ""]
        L += [f"- **{r['scenario_id']}** ({r['type'].replace('_', ' ')}): truth {r['truth']}; found {r['found']}; "
              f"confidence {r['confidence']}." for r in misses]
        low = sum(1 for r in misses if r["confidence"] == "Low")
        L += ["", f"{low} of the {len(misses)} misses came with Low confidence, so the brief already told the engineer "
                  f"not to rely on them."]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", default="practice", choices=["practice", "heldout"])
    ap.add_argument("--offline", action="store_true", help="use stand-ins instead of the models (no API key)")
    ap.add_argument("--only", action="append", help="run only this scenario (can repeat)")
    a = ap.parse_args()
    run(a.split, a.offline, a.only)


if __name__ == "__main__":
    main()
