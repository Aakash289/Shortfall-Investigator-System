"""Speed, tokens and cost for one investigation, stage by stage.

Plain words: every stage is timed as it runs (Investigation in graph.py writes a
timeline), and every model call records its tokens (llm/client.py). This file joins the
two and prices the tokens with the rates in config.yaml (llm.prices).

A call answered from the local cache costs nothing and takes no model time. Where the
cache file recorded what the original call used, that is shown too, so a repeat run can
still say what a fresh run would cost.
"""

from __future__ import annotations

STAGE_NAMES = {"intake": "1 Intake", "reality_check": "2 Reality check", "scoping": "3 Scoping",
               "group_loss": "3 Group loss (shared route)", "context": "4 Context",
               "note_reading": "5 Notes (model)", "candidates": "6 Candidates", "evidence": "7 Evidence",
               "contradictions": "8 Contradictions (model)", "scoring": "9 Scoring",
               "confidence": "10 Confidence", "wider_look": "Second look (30 days)",
               "brief": "11 Brief (model)", "validate": "12 Validation", "review": "Engineer review"}


def price(model: str, input_tokens: int, output_tokens: int, prices: dict) -> float:
    p = prices.get(model)
    if not p:
        return 0.0
    return input_tokens / 1e6 * p["input"] + output_tokens / 1e6 * p["output"]


def call_cost(call: dict, prices: dict) -> dict:
    """This run's tokens and cost for one call, and what a fresh call would cost."""
    if call["from_cache"]:
        fresh = price(call["model"], call.get("saved_input_tokens", 0), call.get("saved_output_tokens", 0), prices)
        return {"input": 0, "output": 0, "cost": 0.0, "fresh_cost": fresh,
                "fresh_known": bool(call.get("saved_input_tokens"))}
    c = price(call["model"], call["input_tokens"], call["output_tokens"], prices)
    return {"input": call["input_tokens"], "output": call["output_tokens"], "cost": c, "fresh_cost": c,
            "fresh_known": True}


def stage_table(timeline: list[dict], prices: dict) -> list[dict]:
    """One row per stage run, in order. Each timeline entry carries the model calls made
    while that stage ran, so a stage that ran twice (the second look) gets two rows."""
    rows, seen = [], {}
    for t in timeline:
        node = t["node"]
        seen[node] = seen.get(node, 0) + 1
        mine = t.get("calls", [])
        costs = [call_cost(c, prices) for c in mine]
        label = STAGE_NAMES.get(node, node) + (" (again, second look)" if seen[node] > 1 else "")
        rows.append({"stage": label, "seconds": round(t["seconds"], 2), "calls": len(mine),
                     "cached": sum(1 for c in mine if c["from_cache"]),
                     "input_tokens": sum(x["input"] for x in costs),
                     "output_tokens": sum(x["output"] for x in costs),
                     "cost": sum(x["cost"] for x in costs),
                     "fresh_cost": sum(x["fresh_cost"] for x in costs),
                     "fresh_known": all(x["fresh_known"] for x in costs)})
    return rows


def totals(rows: list[dict]) -> dict:
    return {"seconds": round(sum(r["seconds"] for r in rows), 2), "calls": sum(r["calls"] for r in rows),
            "cached": sum(r["cached"] for r in rows),
            "input_tokens": sum(r["input_tokens"] for r in rows),
            "output_tokens": sum(r["output_tokens"] for r in rows),
            "cost": sum(r["cost"] for r in rows), "fresh_cost": sum(r["fresh_cost"] for r in rows),
            "fresh_known": all(r["fresh_known"] for r in rows if r["calls"])}
