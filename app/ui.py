"""The demo screen: five tabs on top of the same investigator the command line uses.

  Morning list         pick a production day (or a demo scenario), see the short wells, pick one
  Investigation        watch the 12 stages run, read the brief, approve, correct or reject it
  Evidence and trace   every cause's score and evidence, contradictions, model calls, the raw trace
  Sources traced       where every piece came from: the well, the forecast, the tables read, the
                       cited records in full; download as PDF or CSV (investigator/sources.py)
  Evaluation           the saved evaluation report: headline numbers, confidence check, every scenario

Run it from the project folder with:  python -m app
"""

from __future__ import annotations

import inspect
import os
import queue
import threading
import uuid
from collections import OrderedDict
from datetime import timedelta
from pathlib import Path

import gradio as gr
import pandas as pd

from app import data, views
from investigator.config import load_config
from investigator import sources
from investigator.graph import STAGE_OF, Investigation

CSS = """
.gradio-container {max-width: 100% !important; width: 100% !important; margin: 0 auto !important; padding: 0 24px !important}
#brief table th:nth-child(-n+3), #brief table td:nth-child(-n+3) {white-space: nowrap}
"""

OFFLINE = os.environ.get("SHORTFALL_OFFLINE") == "1"   # stand-ins instead of the models (tests, no API key)

AUTHOR = "Aakash Shambhual Bhanushali"

RUNS: "OrderedDict[str, Investigation]" = OrderedDict()   # investigations kept in memory, newest last
MAX_RUNS = 20
PACKS: dict[str, dict] = {}                                # sources traced, by run id

EMPTY_TABLE = pd.DataFrame(columns=["Label", "Well", "Name", "Battery", "Forecast boe/d", "Actual boe/d",
                                    "Lost boe/d", "Gap %"])


def _keep(inv: Investigation) -> str:
    rid = uuid.uuid4().hex[:12]
    RUNS[rid] = inv
    while len(RUNS) > MAX_RUNS:
        old, _ = RUNS.popitem(last=False)
        PACKS.pop(old, None)
    return rid


# ---- morning list ------------------------------------------------------------------

def load_list(split_label, day_text, show):
    split = data.SPLITS[split_label]
    try:
        day = data.parse_day(day_text)
    except ValueError as e:
        return EMPTY_TABLE, f"<b>{e}</b>", None
    first, last = data.date_range(split)
    if not first <= day <= last:
        return EMPTY_TABLE, (f"<b>No data for {day:%m/%d/%Y}.</b> Pick a day from {first:%m/%d/%Y} "
                             f"to {last:%m/%d/%Y}."), None
    ml, counts, _ = data.load_morning(split, day)
    return data.table_for(ml, show), views.counts_html(counts, day), {"split": split, "day": day.isoformat()}


def refilter(meta, show):
    if not meta:
        return EMPTY_TABLE
    from datetime import date
    ml, _, _ = data.load_morning(meta["split"], date.fromisoformat(meta["day"]))
    return data.table_for(ml, show)


def pick_row(table: pd.DataFrame, evt: gr.SelectData):
    cols = list(table.columns)
    row = getattr(evt, "row_value", None)
    if row:
        return str(row[cols.index("Well")])
    return str(table.iloc[evt.index[0]]["Well"])


def show_well(meta, well_id):
    if not meta or not well_id:
        return views.well_card(None), gr.update(value="Investigate", interactive=bool(well_id))
    from datetime import date
    ml, _, wells = data.load_morning(meta["split"], date.fromisoformat(meta["day"]))
    d = data.well_details(ml, wells, well_id.strip().upper())
    return views.well_card(d), gr.update(value=f"Investigate {well_id.strip().upper()}", interactive=d is not None)


def scenario_choices(split_label):
    sp = data.SPLITS[split_label]
    sc = data.scenarios(sp)
    return gr.update(choices=[s["label"] for s in sc], value=None), views.range_md(*data.date_range(sp), data.WARMUP_DAYS)


def shift_day(split_label, day_text, step):
    """One day back or forward, kept inside the data range."""
    first, last = data.date_range(data.SPLITS[split_label])
    try:
        day = data.parse_day(day_text) + timedelta(days=step)
    except ValueError:
        day = last
    return f"{min(max(day, first), last):%m/%d/%Y}"


def pick_scenario(split_label, label):
    s = next((x for x in data.scenarios(data.SPLITS[split_label]) if x["label"] == label), None)
    if not s:
        return gr.update(), gr.update()
    return f"{s['production_day']:%m/%d/%Y}", s["well_id"]


# ---- investigation -----------------------------------------------------------------

def saved_files(out: dict) -> list[str]:
    """The saved brief as PDF and Markdown, then the trace: what the download box offers."""
    pdf = Path(out["brief_path"]).with_suffix(".pdf")
    return ([str(pdf)] if pdf.exists() else []) + [str(out["brief_path"]), str(out["trace_path"])]


def _views(rid: str, inv: Investigation, out: dict, saved: bool) -> dict:
    """Everything the Investigation and Evidence tabs show, from one result."""
    st = inv.state
    choices = views.cause_choices(st)
    first = choices[0][1] if choices else None
    files = saved_files(out) if saved else None
    return {
        "header": views.brief_header(st),
        "brief": out["brief"].markdown,
        "footer": views.run_footer(out),
        "files": files,
        "scores": views.scores_table(st),
        "ruled": views.ruled_out_md(st),
        "cause": gr.update(choices=choices, value=first),
        "evidence": views.evidence_table(st, first),
        "contra": views.contradictions_md(st),
        "reality": views.reality_md(st),
        "calls": views.calls_table(out, inv.cfg["llm"].get("prices")),
        "speed": views.speed_table(out),
        "speed_note": views.speed_summary(out),
        "trace": views.jsonable({k: v for k, v in out.items() if k not in ("trace_path", "brief_path")}),
    }


def _sources(rid: str, out: dict) -> dict:
    """The Sources traced tab for one result: build the pack, save its PDF and CSV, fill the tab.
    A failure here never stops the investigation; the tab says what went wrong."""
    try:
        pack = sources.build_pack(*sources.stages_from(out))
        pdf, csv_path = sources.write_pack(pack)
    except Exception as e:
        return {"src_head": views.src_header(None, str(e))}
    PACKS[rid] = pack
    first = views.src_choices(pack)[:1]
    return {"src_head": views.src_header(pack), "src_pdf": str(pdf), "src_csv": str(csv_path),
            "src_well": views.src_well(pack), "src_fc": views.src_forecast(pack), "src_read": views.src_read(pack),
            "src_cited": views.src_cited(pack),
            "src_pick": gr.update(choices=views.src_choices(pack), value=first[0] if first else None),
            "src_detail": views.src_detail(pack, first[0] if first else None)}


def investigation_steps(meta_v, well_v, wider_v, wait_v):
    """Run one investigation and yield screen updates as plain dicts (keys are screen parts).
    Runs the stages in a thread so the stage strip can move while it works."""
    well_v = (well_v or "").strip().upper()
    if not meta_v or not well_v:
        yield {"status": "Load a morning list and pick a well first."}
        return
    from datetime import date
    as_of = date.fromisoformat(meta_v["day"]) + timedelta(days=1)
    yield {"tab": "inv", "strip": views.stage_strip(set(), 1),
           "status": f"**Investigating {well_v}** for the morning of {as_of:%m/%d/%Y} "
                     f"({'held back' if meta_v['split'] == 'heldout' else 'practice'} data)...",
           "header": "", "brief": "", "footer": "", "review_box": False, "review_note": "", "files": None,
           "speed": None, "speed_note": ""}
    try:
        extra = {}
        if OFFLINE:
            from evaluation.run import offline_clients
            extra = offline_clients()
        inv = Investigation(well_v, as_of, meta_v["split"], review=bool(wait_v), wider=bool(wider_v), **extra)
    except Exception as e:                              # missing database, bad settings
        yield {"status": f"**Could not start:** {e}"}
        return
    q: queue.Queue = queue.Queue()

    def work():
        try:
            inv.run(on_step=q.put)
            q.put(("done", None))
        except Exception as e:
            q.put(("error", e))
    threading.Thread(target=work, daemon=True).start()
    done, second = set(), False
    while True:
        item = q.get()
        if isinstance(item, tuple):
            kind, err = item
            break
        if item == "wider_look":
            second, done = True, {1, 2, 3, 4}
        n = STAGE_OF.get(item)
        if n:
            done.add(n)
        note = "Confidence was Low, so it is taking a second, wider look (30 days of records)." if second else ""
        yield {"strip": views.stage_strip(done, max(done) + 1 if done else 1, note)}
    if kind == "error":
        yield {"status": f"**The investigation stopped:** {err}"}
        return
    rid = _keep(inv)
    out = inv.result(save=not inv.paused)
    upd = _views(rid, inv, out, saved=not inv.paused)
    upd.update(_sources(rid, out))
    upd.update({"run_id": rid,
                "strip": views.stage_strip(set(range(1, 13)), None, "All 12 stages done" +
                                           (", including a second look." if inv.state.get("first_pass") else ".")),
                "status": f"**Finished {well_v}** for the morning of {as_of:%m/%d/%Y}. "
                          "The full evidence is on the Evidence and trace tab."})
    if inv.paused:
        upd.update({"review_box": True, "review_note": "Waiting for your review. Nothing is saved until you decide."})
    else:
        upd.update({"review_box": False,
                    "review_note": "Review was off for this run, so the brief was saved straight away."})
    yield upd


def decide(rid, choice, text) -> dict:
    """Apply the engineer's decision to a paused run and save the brief and trace."""
    inv = RUNS.get(rid)
    if inv is None or not inv.paused:
        return {"review_note": "This run is no longer waiting for a review. Run it again."}
    text = (text or "").strip()
    if choice.startswith("Approve with") and not text:
        return {"review_note": "**Please type the correction** before saving."}
    answer = {"decision": "approve" if choice == "Approve" else
              "correct" if choice.startswith("Approve with") else "reject", "comment": text or None}
    inv.resume(answer)
    out = inv.result(save=True)
    label = {"approve": "approved", "correct": "approved with your correction",
             "reject": "rejected (marked do not use)"}[answer["decision"]]
    return {**_sources(rid, out), "brief": out["brief"].markdown, "footer": views.run_footer(out),
            "files": saved_files(out), "review_box": False,
            "review_note": f"Saved: the brief is {label}.",
            "speed": views.speed_table(out), "speed_note": views.speed_summary(out),
            "trace": views.jsonable({k: v for k, v in out.items() if k not in ("trace_path", "brief_path")})}


def build_demo() -> gr.Blocks:
    cfg = load_config()
    first_split = "Practice"
    first_scen = data.scenarios(data.SPLITS[first_split])

    old_style = {"css": CSS} if "css" in inspect.signature(gr.Blocks.__init__).parameters else {}
    if "fill_width" in inspect.signature(gr.Blocks.__init__).parameters:
        old_style["fill_width"] = True
    with gr.Blocks(title="Shortfall Investigator System", **old_style) as demo:
        run_id = gr.State(None)
        meta = gr.State(None)

        gr.HTML('<div style="text-align:center;padding:8px 0 4px">'
                '<div style="font-size:40px;font-weight:700;line-height:1.15">Shortfall Investigator System</div>'
                '<div style="font-size:16px;margin-top:6px;color:#5B616B">Find which wells fell short this morning, and why.</div>'
                f'<div style="font-size:14px;margin-top:4px;color:#5B616B">Created by {AUTHOR}</div>'
                + ('<div style="font-size:14px;margin-top:8px"><b>Offline mode:</b> stand-ins replace the models.</div>'
                   if OFFLINE else "") + "</div>")

        with gr.Tabs() as tabs:
            # ---------------- Morning list ----------------
            with gr.Tab("Morning list", id="morning"):
                with gr.Row(equal_height=False):
                    split = gr.Dropdown(list(data.SPLITS), value=first_split, label="Data set", scale=1)
                    scen = gr.Dropdown([s["label"] for s in first_scen], value=None,
                                       label="Demo scenario (optional: fills the day and the well)", scale=2)
                    day = gr.Textbox(value=f"{first_scen[0]['production_day']:%m/%d/%Y}" if first_scen else "",
                                     label="Production day (MM/DD/YYYY)", scale=1)
                    show = gr.Radio(["Shortfall", "Watch", "Noise", "All"], value="Shortfall", label="Show", scale=2)
                    with gr.Column(scale=1, min_width=170):
                        load_btn = gr.Button("Load the list", variant="secondary")
                        with gr.Row():
                            prev_btn = gr.Button("Previous day", size="sm")
                            next_btn = gr.Button("Next day", size="sm")
                rng = gr.Markdown(views.range_md(*data.date_range(data.SPLITS[first_split]), data.WARMUP_DAYS))
                counts = gr.HTML()
                with gr.Row(equal_height=False):
                    with gr.Column(scale=5):
                        table = gr.Dataframe(EMPTY_TABLE, interactive=False, label="Wells, biggest loss first",
                                             max_height=520, wrap=True)
                        gr.Markdown(views.legend(cfg))
                    with gr.Column(scale=2, min_width=320):
                        well = gr.Textbox(label="Selected well", placeholder="W-112")
                        card = gr.Markdown(views.well_card(None))
                        with gr.Group():
                            wider = gr.Checkbox(True, label="If the answer is unsure, look further back (30 days)")
                            wait = gr.Checkbox(True, label="Let me approve or correct the brief before it is saved")
                        go = gr.Button("Investigate", variant="primary", interactive=False)
                        gr.Markdown("Runs all 12 stages. The models read the notes, check for contradictions and "
                                    "write the brief. Everything else is code. A first run takes about a minute or "
                                    "two; a repeat comes from the cache in seconds.")

            # ---------------- Investigation ----------------
            with gr.Tab("Investigation", id="inv"):
                status = gr.Markdown("Pick a well on the Morning list and press Investigate.")
                strip = gr.HTML(views.stage_strip(set()))
                with gr.Row(equal_height=False):
                    with gr.Column(scale=3):
                        header = gr.HTML()
                        brief = gr.Markdown(elem_id="brief")
                        footer = gr.Markdown()
                    with gr.Column(scale=2):
                        with gr.Group(visible=False) as review_box:
                            gr.Markdown("### Engineer review\nIs this brief right? Your decision is written into "
                                        "the saved brief.")
                            decision = gr.Radio(["Approve", "Approve with a correction", "Reject (do not use)"],
                                                value="Approve", label="Decision")
                            comment = gr.Textbox(lines=4, label="Correction or reason",
                                                 placeholder="Needed for a correction, optional for a reject")
                            save_btn = gr.Button("Save my decision", variant="primary")
                        review_note = gr.Markdown()
                        files = gr.File(label="Download: brief (PDF and Markdown) and trace", file_count="multiple", interactive=False)
                gr.Markdown("### Speed, tokens and cost\nHow long each stage took, and what the model calls used and cost.")
                speed_note = gr.Markdown()
                speed = gr.Dataframe(interactive=False, show_label=False, wrap=True, max_height=800)

            # ---------------- Evidence and trace ----------------
            with gr.Tab("Evidence and trace", id="evidence"):
                gr.Markdown("Every possible cause gets a score: strong evidence is 3 points, moderate 2, weak 1, "
                            "for or against. A cause is kept at 4 points or more.")
                with gr.Row(equal_height=False):
                    with gr.Column(scale=2, min_width=360):
                        scores = gr.Dataframe(interactive=False, label="Causes by score", wrap=True, max_height=720,
                                              column_widths=["52%", "16%", "14%", "18%"])
                        with gr.Accordion("Ruled out before scoring", open=False):
                            ruled = gr.Markdown()
                    with gr.Column(scale=3):
                        cause = gr.Dropdown([], label="Show the evidence for")
                        evidence = gr.Dataframe(interactive=False, label="Evidence", wrap=True,
                                                column_widths=["15%", "12%", "53%", "20%"])
                with gr.Row(equal_height=False):
                    with gr.Column():
                        gr.Markdown("### Contradictions")
                        contra = gr.Markdown()
                    with gr.Column():
                        gr.Markdown("### Reality check")
                        reality = gr.Markdown()
                calls = gr.Dataframe(interactive=False, label="Model calls")
                with gr.Accordion("Raw trace (every stage's output)", open=False):
                    trace = gr.JSON()

            # ---------------- Sources traced ----------------
            with gr.Tab("Sources traced", id="sources"):
                src_head = gr.HTML(views.src_header(None))
                with gr.Row():
                    src_pdf = gr.DownloadButton("Download source records (PDF)", value=None, variant="primary")
                    src_csv = gr.DownloadButton("Download as CSV", value=None, variant="secondary")
                with gr.Row(equal_height=False):
                    src_well = gr.Dataframe(interactive=False, label="1 \u00b7 The well", wrap=True)
                    src_fc = gr.Dataframe(interactive=False, label="2 \u00b7 The forecast it was judged against",
                                          wrap=True)
                src_read = gr.Dataframe(interactive=False, label="3 \u00b7 Everything the investigation read", wrap=True)
                with gr.Row(equal_height=False):
                    with gr.Column(scale=3):
                        src_cited = gr.Dataframe(interactive=False, wrap=True, max_height=720,
                                                 label="4 \u00b7 Records the brief and evidence cite")
                    with gr.Column(scale=2, min_width=320):
                        src_pick = gr.Dropdown([], label="Show the full record")
                        src_detail = gr.Markdown()

            # ---------------- Evaluation ----------------
            with gr.Tab("Evaluation", id="eval"):
                with gr.Row():
                    ev_split = gr.Dropdown(["Held back", "Practice"], value="Held back", label="Data set", scale=1)
                    ev_btn = gr.Button("Load the saved report", scale=1)
                    ev_caption = gr.Markdown(scale=3)
                ev_tiles = gr.HTML()
                with gr.Row(equal_height=False):
                    with gr.Column():
                        gr.Markdown("### Is the confidence honest?\nShare of answers with the right main cause, "
                                    "at each confidence level.")
                        ev_conf = gr.HTML()
                    with gr.Column():
                        gr.Markdown("### Other checks")
                        ev_checks = gr.Dataframe(interactive=False, show_label=False)
                gr.Markdown("### Every scenario\nAnswer key next to what the system found.")
                ev_rows = gr.Dataframe(interactive=False, show_label=False, wrap=True)

        src_comps = [src_head, src_pdf, src_csv, src_well, src_fc, src_read, src_cited, src_pick, src_detail]
        inv_outputs = [tabs, status, strip, header, brief, footer, review_box, review_note, files, run_id,
                       scores, ruled, cause, evidence, contra, reality, calls, trace, speed, speed_note] + src_comps

        # ---- events: morning list ----
        split.change(scenario_choices, split, [scen, rng]).then(
            load_list, [split, day, show], [table, counts, meta])
        for btn, step in ((prev_btn, -1), (next_btn, 1)):
            btn.click(lambda sp, d, st=step: shift_day(sp, d, st), [split, day], day).then(
                load_list, [split, day, show], [table, counts, meta]).then(show_well, [meta, well], [card, go])
        scen.change(pick_scenario, [split, scen], [day, well]).then(
            load_list, [split, day, show], [table, counts, meta]).then(show_well, [meta, well], [card, go])
        load_btn.click(load_list, [split, day, show], [table, counts, meta]).then(
            show_well, [meta, well], [card, go])
        show.change(refilter, [meta, show], table)
        table.select(pick_row, table, well).then(show_well, [meta, well], [card, go])
        well.submit(show_well, [meta, well], [card, go])

        # ---- events: investigation ----
        comps = {"tab": tabs, "status": status, "strip": strip, "header": header, "brief": brief,
                 "footer": footer, "review_box": review_box, "review_note": review_note, "files": files,
                 "run_id": run_id, "scores": scores, "ruled": ruled, "cause": cause, "evidence": evidence,
                 "contra": contra, "reality": reality, "calls": calls, "trace": trace,
                 "speed": speed, "speed_note": speed_note, "src_head": src_head, "src_pdf": src_pdf,
                 "src_csv": src_csv, "src_well": src_well, "src_fc": src_fc, "src_read": src_read,
                 "src_cited": src_cited, "src_pick": src_pick, "src_detail": src_detail}

        def as_components(d: dict) -> dict:
            return {comps[k]: (gr.Tabs(selected=v) if k == "tab" else
                               gr.update(visible=v) if k == "review_box" else v) for k, v in d.items()}

        def run_investigation(meta_v, well_v, wider_v, wait_v):
            for step in investigation_steps(meta_v, well_v, wider_v, wait_v):
                yield as_components(step)

        go.click(run_investigation, [meta, well, wider, wait], inv_outputs)

        def save_decision(rid, choice, text):
            return as_components(decide(rid, choice, text))

        save_btn.click(save_decision, [run_id, decision, comment],
                       [brief, footer, files, review_box, review_note, trace, speed, speed_note] + src_comps)

        def show_evidence(rid, cause_id):
            inv = RUNS.get(rid)
            if inv is None:
                return None
            return views.evidence_table(inv.state, cause_id)

        cause.change(show_evidence, [run_id, cause], evidence)
        src_pick.change(lambda rid, rec: views.src_detail(PACKS.get(rid), rec), [run_id, src_pick], src_detail)

        # ---- events: evaluation ----
        def load_eval(split_label):
            sp = data.SPLITS[split_label]
            ev = data.load_eval(sp)
            if ev is None:
                msg = f"No saved report yet. Run: `python -m evaluation.run --split {sp}`"
                return msg, "", "", None, None
            other = data.load_eval("practice" if sp == "heldout" else "heldout")
            return (views.eval_caption(ev), views.eval_tiles(ev, other), views.eval_confidence(ev, other),
                    views.eval_checks(ev), views.eval_rows(ev))

        ev_out = [ev_caption, ev_tiles, ev_conf, ev_checks, ev_rows]
        ev_btn.click(load_eval, ev_split, ev_out)
        ev_split.change(load_eval, ev_split, ev_out)
        demo.load(load_eval, ev_split, ev_out)
        demo.load(load_list, [split, day, show], [table, counts, meta])
    return demo


def launch_kwargs() -> dict:
    """Gradio 6 takes the CSS in launch(); older versions take it in Blocks()."""
    return {"css": CSS} if "css" in inspect.signature(gr.Blocks.launch).parameters else {}
