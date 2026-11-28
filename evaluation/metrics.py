"""How one investigation is scored against its answer key.

Plain words: every planted scenario has an answer key written by the generator (which
causes, what share each, scope, real or paper, red herrings, planted contradictions).
After the investigator runs, each check below compares its answer with the key. None of
these numbers feeds back into the investigator: the key is read only here.

  main_cause      the cause with the largest true share is the investigator's leading cause
                  (or, when nothing was kept, its best lead)
  main_kept       the same, but only counting causes actually kept (stricter)
  all_causes      every true cause with at least 10% of the loss was kept
  split_accuracy  1 minus half the summed difference between true and found shares,
                  with "unexplained" counted as its own share (1.0 = perfect split)
  scope           the scope matches (well, battery, feeder, gathering line, area, field)
  real_or_paper   yes / no / partly matches
  herrings_avoided  no red herring cause was kept
  herrings_named  every red herring appears in the brief's "ruled out" list
  contradictions  each planted contradiction was resolved the right way: the false record is
                  doubted (or, at a pad, the true note is believed against a well it names)
  invented_ids    record IDs the model invented that stage 12 had to remove
  start, shape    stage 1: loss start within 2 days, sudden or gradual right
"""

from __future__ import annotations

from datetime import date

MIN_SHARE = 0.10


def score_one(key: dict, out: dict) -> dict:
    truth = {c["cause_id"]: c["share_of_loss"] for c in key["causes"]}
    main = max(truth, key=truth.get)
    scores, conf, brief, val = out["scores"], out["confidence"], out["brief"], out["validation"]
    kept = list(scores.kept)
    lead = kept[0] if kept else scores.best_lead
    got = {s.cause_id: s.share for s in scores.causes if s.cause_id in kept}

    shares_t = dict(truth, unexplained=0.0)
    shares_g = dict(got, unexplained=scores.unexplained_share)
    keys = set(shares_t) | set(shares_g)
    split = 1 - 0.5 * sum(abs(shares_t.get(k, 0) - shares_g.get(k, 0)) for k in keys)

    exp_real = {True: "yes", False: "no", "partly": "partly"}[key["is_real_loss"]]
    herrings = [h["cause_id"] for h in key["red_herrings"]]
    ruled_out_text = " ".join(f"{d.what} {d.why}" for d in brief.form.not_the_cause).lower()
    names = {c.cause_id: c.name.lower() for c in out["candidates"].candidates + out["candidates"].ruled_out}

    verified = [c for c in out["contradictions"].contradictions if c.verified]
    doubted = {c.distrust for c in verified}
    trusted = {c.trust for c in verified}
    planted = [p for p in key["planted_contradictions"]]
    # Caught if the false record is doubted, or (at a pad where one note names several
    # stopped wells) if the true note is believed against any of the wells it names.
    caught = [p for p in planted
              if (p["record_a"] if p["true"] != p["record_a"] else p["record_b"]) in doubted
              or (p["true"].startswith("N-") and p["true"] in trusted)]

    intake = out["intake"]
    invented = sum(1 for f in val.fixed if "unknown record" in f.lower())
    return {
        "scenario_id": key["scenario_id"], "type": key["type"], "well_id": key["target_well_id"],
        "truth": ", ".join(f"{k} {v:.0%}" for k, v in sorted(truth.items(), key=lambda kv: -kv[1])),
        "found": ", ".join(f"{k} {v:.0%}" for k, v in sorted(got.items(), key=lambda kv: -kv[1])) or
                 (f"(lead: {lead})" if lead else "(nothing)"),
        "confidence": conf.level,
        "main_cause": lead == main,
        "main_kept": bool(kept) and kept[0] == main,
        "all_causes": all(c in kept for c, s in truth.items() if s >= MIN_SHARE),
        "split_accuracy": round(split, 3),
        "scope": out["scoping"].scope == key["expected_scope"],
        "real_or_paper": scores.real_loss == exp_real,
        "herrings": len(herrings),
        "herrings_avoided": all(h not in kept for h in herrings),
        "herrings_named": all(names.get(h, h) in ruled_out_text or h.replace("_", " ") in ruled_out_text
                              for h in herrings),
        "contradictions": len(planted),
        "contradictions_caught": len(caught),
        "invented_ids": invented,
        "brief_problems": len(val.problems),
        "start": abs((intake.loss_start - date.fromisoformat(key["window_start"])).days) <= 2,
        "shape": key["expected_shape"] in ("either", intake.shape),
        "second_look": "wider_look" in out["path"],
        "calls": len(out["llm_calls"]),
        "cache_hits": sum(1 for c in out["llm_calls"] if c["from_cache"]),
        "tokens": sum(c["input_tokens"] + c["output_tokens"] for c in out["llm_calls"]),
        "seconds": out["run"]["seconds"],
        "cost": round(out.get("speed_and_cost", {}).get("total", {}).get("cost", 0.0), 5),
    }


def summarise(rows: list[dict]) -> dict:
    n = len(rows)
    if not n:
        return {}

    def rate(key, subset=None):
        rs = [r for r in rows if subset is None or subset(r)]
        return (sum(1 for r in rs if r[key]), len(rs))
    s = {
        "scenarios": n,
        "main_cause": rate("main_cause"),
        "main_kept": rate("main_kept"),
        "all_causes": rate("all_causes"),
        "split_accuracy": round(sum(r["split_accuracy"] for r in rows) / n, 3),
        "scope": rate("scope"),
        "real_or_paper": rate("real_or_paper"),
        "herrings_avoided": rate("herrings_avoided", lambda r: r["herrings"]),
        "herrings_named": rate("herrings_named", lambda r: r["herrings"]),
        "contradictions": (sum(r["contradictions_caught"] for r in rows), sum(r["contradictions"] for r in rows)),
        "invented_ids": sum(r["invented_ids"] for r in rows),
        "brief_problems": sum(r["brief_problems"] for r in rows),
        "start": rate("start"),
        "shape": rate("shape"),
        "second_look": sum(1 for r in rows if r["second_look"]),
        "calls": sum(r["calls"] for r in rows),
        "cache_hits": sum(r["cache_hits"] for r in rows),
        "tokens": sum(r["tokens"] for r in rows),
        "seconds": round(sum(r["seconds"] for r in rows), 1),
        "cost": round(sum(r.get("cost", 0.0) for r in rows), 4),
    }
    s["by_confidence"] = {lvl: rate("main_cause", lambda r, l=lvl: r["confidence"] == l)
                          for lvl in ("High", "Medium", "Low")}
    s["by_type"] = {t: rate("main_cause", lambda r, t=t: r["type"] == t) for t in sorted({r["type"] for r in rows})}
    return s
