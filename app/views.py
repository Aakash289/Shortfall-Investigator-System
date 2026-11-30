"""HTML and Markdown pieces for the app screens. Plain functions that take the
investigation's results and return text, so they can be tested without Gradio.
"""

from __future__ import annotations

import html
import json

import pandas as pd

from app.data import rate

TEAL, AMBER, RED, GREEN, INK, MUTED = "#0E6B66", "#B35C00", "#A0281C", "#1F5F2E", "#1B1F24", "#5B616B"

STAGES = ["Intake", "Reality check", "Scoping", "Context", "Notes (model)", "Candidates", "Evidence",
          "Contradictions (model)", "Scoring", "Confidence", "Brief (model)", "Validation"]


def esc(x) -> str:
    return html.escape(str(x))


def pill(text: str, fg: str, bg: str) -> str:
    return (f'<span style="display:inline-block;padding:5px 10px;border-radius:999px;background:{bg};color:{fg};'
            f'font-size:13px;font-weight:600;margin:0 6px 6px 0">{esc(text)}</span>')


# ---- morning list ------------------------------------------------------------------

def range_md(first, last, warmup: int) -> str:
    from datetime import timedelta
    days = (last - first).days + 1
    return (f"Data available: **{first:%m/%d/%Y} to {last:%m/%d/%Y}** ({days} production days). "
            f"Before {first + timedelta(days=warmup):%m/%d/%Y} there is little history, so the wobble and the "
            f"Watch label are less reliable.")


def counts_html(counts: dict, day) -> str:
    return (f'<div style="font-size:14px;margin-bottom:6px">Production day <b>{day:%m/%d/%Y}</b></div>'
            + pill(f"{counts.get('Shortfall', 0)} Shortfall", RED, "#FDECEA")
            + pill(f"{counts.get('Watch', 0)} Watch", "#8A4300", "#FDF1E2")
            + pill(f"{counts.get('Noise', 0)} Noise", "#4F5560", "#EEEEE9"))


LEGEND = """**How to read this table**

- **Battery:** the tank battery (CTB) where a group of wells sends its oil and gas to be separated and measured.
- **Forecast and Actual:** boe per day for the production day. boe means barrels of oil equivalent: oil barrels + gas Mcf ÷ 6 (water is not counted).
- **Lost boe/d:** Forecast − Actual.
- **Gap %:** (Forecast − Actual) ÷ Forecast × 100
- **Shortfall:** gap over {gap}%, over {mult:g} times the well's normal daily wobble, and over {boe} boe per day lost.
- **Watch:** a smaller gap, but below forecast {days} days in a row or drifting down over the last {window} days.
- **Noise:** below forecast, but within the well's normal day to day wobble.
- **Wobble:** how much this well's output normally moves around its forecast from one day to the next. Every well bounces a little (meter readings, pump cycles, short stops), so wobble says how big a normal bounce is for *this* well.
- **How wobble is worked out:** take the gap for each of the previous 30 days, look at how much it changed from one day to the next, take the middle value (the median) of those changes and multiply by 1.25. The day being judged is left out, so a big drop cannot raise its own bar. With fewer than 10 days of history, 5% is used.

Click a column header to sort. Click a row to select the well."""


def legend(cfg: dict) -> str:
    d = cfg["detector"]
    return LEGEND.format(gap=round(d["gap_pct"] * 100), mult=d["wobble_multiple"], boe=d["min_boe_d"],
                         days=d["watch_consecutive_days"], window=d["watch_window_days"])


def well_card(d: dict | None) -> str:
    if not d:
        return "Pick a well from the table, or type its ID."
    lines = [f"### {esc(d['well_id'])} {esc(d['name'])}", "",
             "| | |", "|---|---|",
             f"| Lift | {d['lift']} |",
             f"| Battery | {d['battery']} |",
             f"| Power feeder | {d['feeder']} |",
             f"| Gathering line | {d['line']} |",
             f"| Field | {d['field']} |"]
    if d.get("forecast") is not None:
        lines.append(f"| That day | {d['actual']:.1f} of {d['forecast']:.1f} boe/d ({d['label']}) |")
    if d.get("wobble") is not None:
        lines.append(f"| Usual wobble | about {d['wobble']:.0%} |")
    return "\n".join(lines)


# ---- investigation -----------------------------------------------------------------

def stage_strip(done: set[int], current: int | None = None, note: str = "") -> str:
    cells = []
    for i, name in enumerate(STAGES, 1):
        if i in done:
            st = f"background:#E8F3F2;color:#094B47"
        elif i == current:
            st = f"background:#FFF4E5;color:#7A3B00;font-weight:600"
        else:
            st = "background:#F1F1EC;color:#6B717B"
        cells.append(f'<div style="{st};border-radius:6px;padding:7px 8px;font-size:12px">{i} {esc(name)}</div>')
    head = f'<div style="font-size:13px;margin-bottom:8px;color:{MUTED}">{esc(note)}</div>' if note else ""
    return (head + '<div style="display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:6px">'
            + "".join(cells) + "</div>")


def brief_header(state: dict) -> str:
    """The badges and the loss split bar above the brief."""
    i, sc, c = state["intake"], state["scores"], state["confidence"]
    colour = {"High": (GREEN, "#E3F1E6"), "Medium": ("#7A3B00", "#FDF1E2"), "Low": (RED, "#FDECEA")}[c.level]
    out = pill(f"Confidence: {c.level}", *colour)
    out += pill("Real loss" if sc.real_loss else "Paper loss, not real", "#4F5560", "#EEEEE9")
    out += pill(f"{i.shape.capitalize()}, {i.days} day{'s' if i.days != 1 else ''}", "#4F5560", "#EEEEE9")
    if state.get("first_pass"):
        out += pill(f"Second look taken (first pass {state['first_pass']['confidence']})", "#4F5560", "#EEEEE9")
    kept = [x for x in sc.causes if x.kept and x.share > 0]
    palette = [TEAL, AMBER, "#5A6ACF", "#7A4E9C"]
    parts = [(x.name, x.share, palette[n % 4]) for n, x in enumerate(kept)]
    if sc.unexplained_share and sc.unexplained_share > 0.005:
        parts.append(("Unexplained", sc.unexplained_share, "#B8BAB3"))
    if parts:
        # The bar shows the shares; the names sit in a key underneath, so a thin slice
        # (a 2% unexplained part, say) never has its label cut off.
        segs = "".join(f'<div title="{esc(name)} {share:.0%}" style="width:{share * 100:.2f}%;background:{colour}"></div>'
                       for name, share, colour in parts)
        key = "".join(f'<span style="display:inline-flex;align-items:center;gap:6px;margin:0 16px 0 0">'
                      f'<span style="width:12px;height:12px;border-radius:3px;background:{colour};display:inline-block">'
                      f'</span>{esc(name)} {share:.0%}</span>' for name, share, colour in parts)
        out += ('<div style="display:flex;height:16px;border-radius:6px;overflow:hidden;margin-top:6px">'
                + segs + '</div>'
                + f'<div style="display:flex;flex-wrap:wrap;font-size:13px;font-weight:600;color:{INK};'
                  f'margin-top:8px">' + key + '</div>')
    elif sc.best_lead:
        out += f'<div style="font-size:14px;margin-top:6px">No cause was kept. Best lead: <b>{esc(sc.best_lead)}</b></div>'
    return out


def run_footer(out: dict) -> str:
    v, calls = out["validation"], out.get("llm_calls", [])
    cached = sum(1 for x in calls if x["from_cache"])
    sc = out.get("speed_and_cost")
    took = sc["total"]["seconds"] if sc else out["run"]["seconds"]
    text = (f"Checked by code: {v.checked_ids} record IDs and {v.checked_numbers} numbers"
            f"{', no problems found' if v.passed else ', problems found: ' + '; '.join(v.problems)}. "
            f"Model calls: {len(calls)} ({cached} from the cache). Took {took:.1f} s.")
    return text


def money(x: float) -> str:
    return f"${x:.4f}" if 0 < x < 0.01 else f"${x:.2f}"


def speed_table(out: dict) -> pd.DataFrame:
    """Speed, tokens and cost for each stage, with a total row."""
    cols = ["Stage", "Seconds", "Model calls", "From cache", "Input tokens", "Output tokens", "Cost (USD)"]
    sc = out.get("speed_and_cost")
    if not sc:
        return pd.DataFrame(columns=cols)
    rows = [{"Stage": r["stage"], "Seconds": r["seconds"], "Model calls": r["calls"], "From cache": r["cached"],
             "Input tokens": r["input_tokens"], "Output tokens": r["output_tokens"],
             "Cost (USD)": money(r["cost"]) if r["calls"] else ""} for r in sc["stages"]]
    t = sc["total"]
    rows.append({"Stage": "Total", "Seconds": t["seconds"], "Model calls": t["calls"], "From cache": t["cached"],
                 "Input tokens": t["input_tokens"], "Output tokens": t["output_tokens"], "Cost (USD)": money(t["cost"])})
    return pd.DataFrame(rows, columns=cols)


def speed_summary(out: dict) -> str:
    sc = out.get("speed_and_cost")
    if not sc:
        return ""
    t, rows = sc["total"], sc["stages"]
    model_secs = sum(r["seconds"] for r in rows if r["calls"])
    text = (f"**{t['seconds']:.1f} s** in total, of which {model_secs:.1f} s in the three model stages. "
            f"**{t['input_tokens'] + t['output_tokens']:,} tokens**, **{money(t['cost'])}** for this run.")
    if t["cached"]:
        if t["fresh_known"]:
            text += f" {t['cached']} call(s) came from the cache at no cost; a fresh run would cost about {money(t['fresh_cost'])}."
        else:
            text += (f" {t['cached']} call(s) came from the cache at no cost (this cache entry is older than the "
                     f"cost tracking, so the original cost is not recorded).")
    text += " The engineer's review time is not counted. Prices are set in config.yaml (llm.prices)."
    return text


# ---- evidence and trace ------------------------------------------------------------

def scores_table(state: dict) -> pd.DataFrame:
    rows = sorted(state["scores"].causes, key=lambda x: -x.score)
    return pd.DataFrame([{"Cause": x.name, "Score": x.score, "Kept": "Yes" if x.kept else "No",
                          "Share %": round(x.share * 100, 1)} for x in rows])


def ruled_out_md(state: dict) -> str:
    ro = state["candidates"].ruled_out
    if not ro:
        return "No cause was ruled out before scoring."
    lines = [f"Stage 6 removed **{len(ro)}** cause(s) that cannot happen to this well, before any scoring:", "",
             "| Cause | Why |", "|---|---|"]
    lines += [f"| {x.name} | {x.why.removeprefix('Not possible: ')} |" for x in ro]
    return "\n".join(lines)


POINTS = {"strong": 3, "moderate": 2, "weak": 1}


def cause_choices(state: dict) -> list[tuple[str, str]]:
    return [(f"{x.name} ({x.score})", x.cause_id) for x in sorted(state["scores"].causes, key=lambda x: -x.score)]


def evidence_table(state: dict, cause_id: str | None) -> pd.DataFrame:
    items = [e for e in state["evidence"].items if e.cause_id == cause_id]
    rows = []
    for e in items:
        pts = POINTS.get(e.strength, 0)
        says = e.says + (f" (set aside: {e.set_aside})" if e.set_aside else "")
        rows.append({"Points": f"{'+' if e.supports else '-'}{pts} {e.strength}", "Source": e.source,
                     "What it shows": says, "Records": ", ".join(e.record_ids)})
    return pd.DataFrame(rows, columns=["Points", "Source", "What it shows", "Records"])


def contradictions_md(state: dict) -> str:
    cr = state["contradictions"]
    if not cr.contradictions:
        return "No contradictions were found between the records."
    out = []
    for x in cr.contradictions:
        out.append(f"- **{x.record_a}** says {x.a_says}. **{x.record_b}** shows {x.b_says}.  \n"
                   f"  Trusted: **{x.trust}** (rule {x.rule}: {x.reason}) Found by {x.found_by}.")
    return "\n".join(out)


def reality_md(state: dict) -> str:
    r = state["reality"]
    lines = [r.summary or ""]
    lines += [f"- ({f.strength}) {f.says}" for f in r.findings]
    return "\n".join(x for x in lines if x) or "Nothing unusual about the forecast, tests or meter."


def calls_table(out: dict, prices: dict | None = None) -> pd.DataFrame:
    from investigator.costs import call_cost
    prices = prices or {}
    return pd.DataFrame([{"Model": c["model"], "Prompt": f"{c['prompt_id']} v{c['prompt_version']}",
                          "From cache": "Yes" if c["from_cache"] else "No",
                          "Input tokens": c["input_tokens"], "Output tokens": c["output_tokens"],
                          "Seconds": c["seconds"], "Cost (USD)": money(call_cost(c, prices)["cost"])}
                         for c in out.get("llm_calls", [])],
                        columns=["Model", "Prompt", "From cache", "Input tokens", "Output tokens", "Seconds",
                                 "Cost (USD)"])


def jsonable(stages: dict) -> dict:
    def dump(v):
        if hasattr(v, "model_dump"):
            return v.model_dump(mode="json")
        if isinstance(v, list):
            return [dump(x) for x in v]
        return v
    return json.loads(json.dumps({k: dump(v) for k, v in stages.items()}, default=str))


# ---- evaluation --------------------------------------------------------------------

def _tile(title: str, pair, note: str, other: str = "") -> str:
    k, n, p = rate(pair)
    sub = f"{k} of {n}" + (f" · {other}" if other else "")
    return (f'<div style="background:#fff;border:1px solid #DDDDD6;border-top:4px solid {TEAL};border-radius:12px;'
            f'padding:16px;display:flex;flex-direction:column;gap:6px">'
            f'<span style="font-size:14px;font-weight:600">{esc(title)}</span>'
            f'<span style="font-size:34px;font-weight:700;line-height:1.1">{p:.0%}</span>'
            f'<span style="font-size:13px;color:#4F5560;font-family:monospace">{esc(sub)}</span>'
            f'<span style="margin-top:8px;padding-top:10px;border-top:1px solid #EDEDE8;font-size:13px;'
            f'color:#4F5560;line-height:1.45">{esc(note)}</span></div>')


def eval_tiles(ev: dict, other: dict | None) -> str:
    s = ev["summary"]
    o = other["summary"] if other else None
    name = "practice" if ev["split"] == "heldout" else "held back"

    def cmp(key):
        return f"{name} {rate(o[key])[2]:.0%}" if o and key in o else ""
    high, ohigh = s["by_confidence"]["High"], (o["by_confidence"]["High"] if o else None)
    tiles = [
        _tile("Main cause right", s["main_cause"], "Named the same biggest cause as the answer key.", cmp("main_cause")),
        _tile("Scope right", s["scope"], "Correctly said whether only this well was hit, or a whole group "
                                         "(feeder, battery, line).", cmp("scope")),
        _tile("Real or paper loss right", s["real_or_paper"], "Correctly said whether oil was really lost, or only "
              "looked lost (bad meter, stale forecast, wrong split).", cmp("real_or_paper")),
        _tile("High confidence right", high, "Of the answers marked High confidence, how many named the right "
              "main cause.", f"{name} {ohigh[0]} of {ohigh[1]}" if ohigh else ""),
    ]
    return '<div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px">' + "".join(tiles) + "</div>"


def eval_confidence(ev: dict, other: dict | None) -> str:
    s = ev["summary"]["by_confidence"]
    colours = {"High": TEAL, "Medium": "#4F9A95", "Low": AMBER}
    bars = []
    for lvl in ("High", "Medium", "Low"):
        k, n, p = rate(s[lvl])
        bars.append(f'<div style="display:grid;grid-template-columns:80px 1fr 120px;gap:12px;align-items:center;'
                    f'font-size:14px;margin:10px 0"><b>{lvl}</b><div style="height:22px;background:#EFEFEA;'
                    f'border-radius:6px;overflow:hidden"><div style="width:{p * 100:.0f}%;height:100%;'
                    f'background:{colours[lvl]}"></div></div><span style="font-family:monospace;font-size:13px">'
                    f'<b>{p:.0%}</b> · {k}/{n}</span></div>')
    note = "Accuracy should fall as confidence falls: High can be acted on, Low means check in the field first."
    if other:
        both = {lvl: (s[lvl][0] + other["summary"]["by_confidence"][lvl][0],
                      s[lvl][1] + other["summary"]["by_confidence"][lvl][1]) for lvl in s}
        n_all = sum(v[1] for v in both.values())
        parts = [f"{lvl} {rate(both[lvl])[2]:.0%}" for lvl in ("High", "Medium", "Low") if both[lvl][1]]
        note += f" Across both sets ({n_all} scenarios): " + ", ".join(parts) + "."
    return ("".join(bars) + f'<div style="margin-top:10px;padding:10px 12px;background:#F3F8F7;border-radius:8px;'
            f'font-size:13px;color:#1F4744">{esc(note)}</div>')


def eval_checks(ev: dict) -> pd.DataFrame:
    s = ev["summary"]

    def f(pair):
        k, n, p = rate(pair)
        return f"{k}/{n} ({p:.0%})"
    rows = [("Every cause with 10% or more kept", f(s["all_causes"])),
            ("Loss split accuracy (1.0 is perfect)", f"{s['split_accuracy']:.2f}"),
            ("Red herrings not kept", f"{s['herrings_avoided'][0]}/{s['herrings_avoided'][1]}"),
            ("Planted contradictions caught", f"{s['contradictions'][0]}/{s['contradictions'][1]}"),
            ("Record IDs the model invented", str(s["invented_ids"])),
            ("Loss start within 2 days", f(s["start"])),
            ("Sudden or gradual right", f(s["shape"]))]
    return pd.DataFrame(rows, columns=["Check", "Result"])


def eval_rows(ev: dict) -> pd.DataFrame:
    def nice(t):
        return t.replace("_", " ")
    return pd.DataFrame([{"Scenario": r["scenario_id"], "Answer key": nice(r["truth"]), "Found": nice(r["found"]),
                          "Confidence": r["confidence"],
                          "Main right": "Yes" if str(r["main_cause"]) == "True" else "No"} for r in ev["rows"]],
                        columns=["Scenario", "Answer key", "Found", "Confidence", "Main right"])


def eval_caption(ev: dict) -> str:
    s = ev["summary"]
    kind = "Live run" if ev["mode"] == "live" else "Offline run with stand-ins for the models"
    return (f"{kind}, saved {ev['saved']:%d %b %Y %H:%M}. {s['scenarios']} scenarios, {s['calls']} model calls, "
            f"{s['tokens']:,} tokens.")


# ---- sources traced ----------------------------------------------------------------

def src_header(pack: dict | None, error: str = "") -> str:
    if error:
        return f'<div style="padding:8px 0"><b>Could not trace the sources:</b> {esc(error)}</div>'
    if not pack:
        return ('<div style="padding:8px 0;color:#4B5563">Run an investigation on the Morning list. '
                'This tab then shows where every piece of it came from.</div>')
    return (f'<div style="padding:4px 0 8px">'
            f'<div style="font-size:20px;font-weight:700">Sources traced for {esc(pack["well_id"])} · '
            f'{esc(pack["well_name"])} · morning of {esc(pack["as_of"])}</div>'
            '<div style="font-size:14px;margin-top:6px;color:#4B5563">For the investigation open on the Investigation '
            'tab: where every piece of it came from, the well, the forecast, every table that was read, and every '
            'record the brief and evidence cite, exactly as stored.</div>'
            '<div style="font-size:13px;margin-top:8px"><b>Same run, same pack.</b> Built only from the '
            'investigation’s results and the database, with no AI step, in a fixed order (table, then record ID). '
            f'Pack fingerprint <code>{esc(pack["pack_hash"])}</code></div></div>')


def src_well(pack: dict) -> pd.DataFrame:
    row = pack["well"]["row"] or {}
    return pd.DataFrame([{"Column": k, "Value": v} for k, v in row.items()])


def src_forecast(pack: dict) -> pd.DataFrame:
    f = pack["forecast"]
    rows = [{"Column": k, "Value": v} for k, v in (f["row"] or {}).items()]
    a = f.get("actual")
    if a:
        rows += [{"Column": f"actual oil ({f['actual_id']})", "Value": a["oil_bbl"]},
                 {"Column": f"actual gas ({f['actual_id']})", "Value": a["gas_mcf"]}]
    return pd.DataFrame(rows)


def src_read(pack: dict) -> pd.DataFrame:
    return pd.DataFrame([{"Table or file": r["table"], "What was read": r["what"], "Rows read": str(r["rows"]),
                          "Cited": str(r["cited"])} for r in pack["read"]])


def src_cited(pack: dict) -> pd.DataFrame:
    return pd.DataFrame([{"Record ID": c["record_id"], "Table": c["table"], "When": c["when"],
                          "Used as": "; ".join(c["used_as"]), "What it says": c["says"]} for c in pack["cited"]])


def src_choices(pack: dict) -> list[str]:
    return [c["record_id"] for c in pack["cited"]]


def src_detail(pack: dict | None, record_id: str | None) -> str:
    if not pack or not record_id:
        return ""
    c = next((x for x in pack["cited"] if x["record_id"] == record_id), None)
    if c is None:
        return ""
    lines = [f"### {c['record_id']}", "", "| Column | Value |", "|---|---|"]
    lines += [f"| {k} | {str(v).replace('|', '/')} |" for k, v in c["row"].items()] or ["| (not found) | |"]
    lines += ["", f"**Where it lives:** `{pack['database']}` → table `{c['table']}`",
              "", "**Used as:** " + "; ".join(c["used_as"])]
    if c["cited_in"]:
        lines += ["", "**Cited in the brief:** " + " · ".join(c["cited_in"])]
    if c["query"]:
        lines += ["", "**Check it yourself:**", "", f"```sql\n{c['query']}\n```"]
    return "\n".join(lines)
