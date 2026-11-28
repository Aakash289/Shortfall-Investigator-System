"""The investigation as a LangGraph graph: the same twelve stages, with three branches.

Plain words: LangGraph runs the stages as nodes in a graph and keeps one shared "state"
(everything found so far). Each node reads the state, does its stage, and adds its result.
Code, not the LLM, decides every branch:

  1. Route after scoping.
       shared  the whole group dropped: the group_loss node adds up what every affected
               well lost, so the brief can say "the battery lost 4,200 boe", not just this well.
       single  this well's own problem: straight on.

  2. Second look when confidence is Low (once only).
       The wider_look node gathers 30 days of context instead of 14, looks three times
       further back for notes and work orders, and runs note reading, evidence,
       contradictions, scoring and confidence again. Both results are kept in the trace.

  3. Engineer review (optional, --review).
       After the brief is checked, the graph pauses (a LangGraph interrupt). The engineer
       approves it or adds a correction; the answer goes into the trace and the brief.

          intake -> reality_check -> scoping --shared--> group_loss --+
                                             --single-----------------+--> context -> note_reading
          -> candidates -> evidence -> contradictions -> scoring -> confidence --Low, first time--> wider_look
                                                                    (else) --> brief -> validate --review?--> review --> save
"""

from __future__ import annotations

import copy
import hashlib
import json
import time
import uuid
from datetime import date, timedelta
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from investigator.brief import build_findings, dismissed_causes, render, template_form, write_brief
from investigator.candidates import run_candidates
from investigator.config import ROOT, load_config
from investigator.confidence import run_confidence
from investigator.context import run_context
from investigator.contradictions import run_contradictions
from investigator.db import DataStore
from investigator.detector import gap_table
from investigator.evidence import run_evidence
from investigator.intake import run_intake
from investigator.llm.client import LLMClient
from investigator.models import Brief
from investigator.note_reading import run_note_reading
from investigator.past_cases import find_similar
from investigator.reality_check import run_reality_check
from investigator.scoping import run_scoping
from investigator.scoring import run_scoring
from investigator.validate import save_trace, validate_brief

WIDER_LOOKBACK_DAYS = 30
WIDER_LEAD_SCALE = 3


class State(TypedDict, total=False):
    well_id: str
    as_of: date
    intake: Any
    reality: Any
    scoping: Any
    group_loss: dict | None
    context: Any
    notes: Any
    candidates: Any
    evidence: Any
    contradictions: Any
    scores: Any
    confidence: Any
    first_pass: dict | None          # the result before the second look, kept for the trace
    wider_done: bool
    similar: Any
    findings: str
    brief: Any
    validation: Any
    review: dict | None
    path: list[str]                  # the nodes visited, in order


def build_graph(store: DataStore, cfg: dict, note_client: LLMClient, check_client: LLMClient,
                brief_client: LLMClient, review: bool = False, wider: bool = True):
    """The graph for one investigation. The database and model clients are closed over,
    not put in the state, so the state stays plain data that can be checkpointed."""

    def step(name):
        def deco(fn):
            def node(state: State) -> dict:
                out = fn(state)
                out["path"] = state.get("path", []) + [name]
                return out
            node.__name__ = name
            return node
        return deco

    @step("intake")
    def intake(s):
        return {"intake": run_intake(store, s["well_id"], cfg)}

    @step("reality_check")
    def reality(s):
        return {"reality": run_reality_check(store, s["intake"], cfg)}

    @step("scoping")
    def scoping(s):
        return {"scoping": run_scoping(store, s["intake"], s["reality"], cfg)}

    @step("group_loss")
    def group_loss(s):
        sc, i = s["scoping"], s["intake"]
        wells = sc.affected_well_ids
        g = gap_table(store.production(wells, start=i.loss_start), store.forecasts(wells, start=i.loss_start))
        lost = float(g["lost_boe"].clip(lower=0).sum())
        return {"group_loss": {"group": f"{sc.scope.replace('_', ' ')} {sc.scope_id}", "wells": len(wells),
                               "lost_boe": round(lost, 1), "from": i.loss_start.isoformat(),
                               "to": store.last_day.isoformat()}}

    @step("context")
    def context(s):
        return {"context": run_context(store, s["intake"], s["scoping"], cfg)}

    @step("note_reading")
    def note_reading(s):
        return {"notes": run_note_reading(store, s["intake"], s["context"], note_client, cfg)}

    @step("candidates")
    def candidates(s):
        return {"candidates": run_candidates(s["intake"], s["scoping"])}

    @step("evidence")
    def evidence(s):
        scale = WIDER_LEAD_SCALE if s.get("wider_done") else 1
        return {"evidence": run_evidence(store, s["intake"], s["reality"], s["scoping"], s["context"], s["notes"],
                                         s["candidates"], lead_scale=scale)}

    @step("contradictions")
    def contradictions(s):
        return {"contradictions": run_contradictions(store, s["intake"], s["reality"], s["context"], s["notes"],
                                                     s["evidence"], check_client, cfg)}

    @step("scoring")
    def scoring(s):
        return {"scores": run_scoring(store, s["intake"], s["reality"], s["scoping"], s["context"], s["candidates"],
                                      s["evidence"], s["contradictions"], cfg)}

    @step("confidence")
    def confidence(s):
        return {"confidence": run_confidence(s["scores"], s["evidence"], s["candidates"], s["contradictions"], cfg)}

    @step("wider_look")
    def wider_look(s):
        """Low confidence: look further back once, then score again."""
        wide_cfg = copy.deepcopy(cfg)
        wide_cfg["context"]["lookback_days"] = WIDER_LOOKBACK_DAYS
        first = {"confidence": s["confidence"].level, "kept": list(s["scores"].kept),
                 "best_lead": s["scores"].best_lead, "why": s["confidence"].why}
        ctx = run_context(store, s["intake"], s["scoping"], wide_cfg)
        return {"first_pass": first, "wider_done": True, "context": ctx,
                "notes": run_note_reading(store, s["intake"], ctx, note_client, cfg)}

    @step("brief")
    def brief(s):
        similar = find_similar(store, s["intake"], s["scoping"], s["evidence"], s["notes"], cfg)
        findings = build_findings(s["intake"], s["reality"], s["scoping"], s["context"], s["candidates"],
                                  s["evidence"], s["contradictions"], s["scores"], s["confidence"], s["as_of"])
        if s.get("group_loss"):
            gl = s["group_loss"]
            findings += (f"\nGROUP LOSS: the {gl['group']} ({gl['wells']} wells) lost {gl['lost_boe']:,.1f} boe "
                         f"in total over the same days.")
        if s.get("first_pass"):
            fp = s["first_pass"]
            findings += (f"\nSECOND LOOK: the first pass gave {fp['confidence']} confidence, so the investigation looked "
                         f"{WIDER_LOOKBACK_DAYS} days back instead of {cfg['context']['lookback_days']}. "
                         f"Result now: {s['confidence'].level}.")
        form, source = write_brief(findings, brief_client, cfg)
        if form is None:
            form = template_form(s["intake"], s["scores"], s["confidence"], s["contradictions"], s["evidence"],
                                 s["candidates"], s["context"])
        return {"similar": similar, "findings": findings,
                "brief": Brief(form=form, markdown="", source=source, similar_cases=similar)}

    @step("validate")
    def validate(s):
        from investigator.pipeline import known_ids
        ids = known_ids(s["intake"], s["context"], s["notes"], s["contradictions"], s["evidence"], store)
        form, v = validate_brief(s["brief"].form, s["findings"], ids, s["scores"], s["confidence"],
                                 dismissed_causes(s["evidence"], s["scores"], s["candidates"], s["context"], s["intake"]))
        md = render(form, s["intake"], s["scores"], s["confidence"], s["similar"], v, s["brief"].source, s["as_of"])
        return {"validation": v, "brief": Brief(form=form, markdown=md, source=s["brief"].source,
                                                similar_cases=s["similar"])}

    @step("review")
    def review_node(s):
        from langgraph.types import interrupt
        answer = interrupt({"well_id": s["well_id"], "headline": s["brief"].form.headline,
                            "question": "1 approve, 2 add a correction, 3 reject"})
        decision, comment = read_review(answer)
        b = s["brief"]
        md = apply_review(b.markdown, decision, comment)
        return {"review": {"decision": decision, "approved": decision != "reject", "comment": comment},
                "brief": Brief(form=b.form, markdown=md, source=b.source, similar_cases=b.similar_cases)}

    g = StateGraph(State)
    for fn in (intake, reality, scoping, group_loss, context, note_reading, candidates, evidence, contradictions,
               scoring, confidence, wider_look, brief, validate, review_node):
        g.add_node(fn.__name__, fn)
    g.add_edge(START, "intake")
    g.add_edge("intake", "reality_check")
    g.add_edge("reality_check", "scoping")
    g.add_conditional_edges("scoping", lambda s: "group_loss" if s["scoping"].route == "shared" else "context",
                            ["group_loss", "context"])
    g.add_edge("group_loss", "context")
    for a, b in (("context", "note_reading"), ("note_reading", "candidates"), ("candidates", "evidence"),
                 ("evidence", "contradictions"), ("contradictions", "scoring"), ("scoring", "confidence")):
        g.add_edge(a, b)
    g.add_conditional_edges("confidence",
                            lambda s: "wider_look" if (wider and s["confidence"].level == "Low"
                                                       and not s.get("wider_done")) else "brief",
                            ["wider_look", "brief"])
    g.add_edge("wider_look", "evidence")
    g.add_edge("brief", "validate")
    g.add_conditional_edges("validate", lambda s: "review" if review else END, ["review", END])
    g.add_edge("review", END)
    if review:
        return g.compile(checkpointer=checkpointer())
    return g.compile()


def apply_review(markdown: str, decision: str, comment: str | None) -> str:
    """Write the engineer's decision into the brief: a section at the end, and for a
    rejection a warning at the very top as well."""
    if decision == "approve":
        return markdown + "\n\n## Engineer review\nApproved."
    if decision == "correct":
        return markdown + f"\n\n## Engineer review\nApproved with a correction from the engineer: {comment}"
    return (f"> **REJECTED by the engineer: do not use this brief.** {comment or ''}\n\n" + markdown +
            f"\n\n## Engineer review\nRejected. {comment or ''}")


APPROVE_WORDS = {"y", "yes", "ok", "okay", "approve", "approved", "correct", "good", "looks good", "fine",
                 "agree", "agreed", "confirmed", "lgtm", "1"}


def read_review(answer) -> tuple[str, str | None]:
    """The engineer's answer as (approve | correct | reject, comment).

    The command line sends {"decision": ..., "comment": ...}. A plain string is read
    leniently: "yes", "correct", "looks good", "1" approve; "reject ..." or "3 ..." rejects;
    anything else is a correction."""
    if isinstance(answer, dict):
        d = str(answer.get("decision", "approve")).lower()
        return (d if d in ("approve", "correct", "reject") else "approve"), answer.get("comment") or None
    text = str(answer).strip()
    low = text.lower().strip(" .!").removeprefix("yes, ").removeprefix("yes ")
    if low in APPROVE_WORDS or text.lower().strip(" .!") in APPROVE_WORDS:
        return "approve", None
    if low.startswith(("reject", "3")):
        rest = text.split(maxsplit=1)[1] if len(text.split(maxsplit=1)) > 1 else None
        return "reject", rest
    if low.startswith("2 "):
        return "correct", text[2:].strip()
    return "correct", text


def checkpointer():
    """An in-memory checkpoint store that is allowed to rebuild our own Pydantic models.
    LangGraph only rebuilds types it has been told about; without this it warns on every
    model in the state, and a future version will refuse."""
    import inspect
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from pydantic import BaseModel
    import investigator.models as m
    ours = [("investigator.models", name) for name, obj in vars(m).items()
            if inspect.isclass(obj) and issubclass(obj, BaseModel) and obj.__module__ == m.__name__]
    return InMemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=ours))


def _finish(state: dict, cfg: dict, split: str, t0: float, clients, save: bool, timeline=None) -> dict:
    calls = []
    for c in {id(x): x for x in clients}.values():
        calls += [x.__dict__ for x in c.calls]
    stages = {k: state.get(k) for k in ("intake", "reality", "scoping", "group_loss", "context", "notes", "candidates",
                                        "evidence", "contradictions", "scores", "confidence", "first_pass", "findings",
                                        "brief", "validation", "review")}
    stages = {("reality_check" if k == "reality" else "note_reading" if k == "notes" else k): v for k, v in stages.items()}
    stages["llm_calls"] = calls
    if timeline is not None:
        from investigator.costs import stage_table, totals
        rows = stage_table(timeline, cfg["llm"].get("prices", {}))
        stages["speed_and_cost"] = {"stages": rows, "total": totals(rows)}
    stages["path"] = state.get("path", [])
    run_info = {"well_id": state["well_id"], "as_of": state["as_of"].isoformat(), "split": split,
                "database": cfg["data"][f"{split}_db"], "seconds": round(time.time() - t0, 1),
                "config_hash": hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:12]}
    out = {**stages, "run": run_info}
    if save:
        out["trace_path"], out["brief_path"] = save_trace(stages, dict(run_info), state["brief"].markdown)
    return out


STAGE_OF = {"intake": 1, "reality_check": 2, "scoping": 3, "group_loss": 3, "context": 4, "note_reading": 5,
            "candidates": 6, "evidence": 7, "contradictions": 8, "scoring": 9, "confidence": 10, "wider_look": 10,
            "brief": 11, "validate": 12}


class Investigation:
    """One investigation that can pause for the engineer's review and resume later.

    Plain words: run() goes through the stages and calls on_step(node) after each one,
    so a screen can show progress. With review on, it stops at the review node and keeps
    its place in memory; resume(answer) finishes it. result() collects the trace and,
    with save=True, writes the brief and trace files. The command line, the evaluation and
    the app all use this one class."""

    def __init__(self, well_id: str, as_of: date, split: str = "practice", note_client=None, check_client=None,
                 brief_client=None, review: bool = False, wider: bool = True, config: dict | None = None):
        self.cfg = config or load_config()
        self.well_id, self.as_of, self.split, self.review = well_id, as_of, split, review
        self.t0 = time.time()
        self.store = DataStore(ROOT / self.cfg["data"][f"{split}_db"], as_of=as_of)
        shared = LLMClient(self.cfg)
        self.clients = (note_client or shared, check_client or shared, brief_client or shared)
        self.graph = build_graph(self.store, self.cfg, *self.clients, review=review, wider=wider)
        self.thread = {"configurable": {"thread_id": str(uuid.uuid4())}}
        self.state: dict = {}
        self.paused = False
        self.timeline: list[dict] = []        # one entry per stage run: seconds and its model calls

    def _stream(self, start, on_step):
        last = None
        clients = list({id(c): c for c in self.clients}.values())
        done = {id(c): len(c.calls) for c in clients}
        t_last = time.time()
        for mode, data in self.graph.stream(start, self.thread if self.review else None,
                                            stream_mode=["updates", "values"]):
            if mode == "values":
                last = data
                continue
            for node in data:
                if node.startswith("__"):
                    continue
                now = time.time()
                new = []
                for c in clients:
                    new += [dict(x.__dict__) for x in c.calls[done[id(c)]:]]
                    done[id(c)] = len(c.calls)
                self.timeline.append({"node": node, "seconds": round(now - t_last, 3), "calls": new})
                t_last = now
                if on_step:
                    on_step(node)
        if self.review:
            snap = self.graph.get_state(self.thread)
            self.state, self.paused = dict(snap.values), bool(snap.next)
        else:
            self.state, self.paused = dict(last), False

    def run(self, on_step=None) -> bool:
        """Run the stages. Returns True when it has stopped to wait for the review."""
        try:
            self._stream({"well_id": self.well_id, "as_of": self.as_of, "path": []}, on_step)
        finally:
            self.store.close()                # nothing after this point reads the database
        return self.paused

    def resume(self, answer, on_step=None) -> None:
        """Give the engineer's answer and finish the review node."""
        from langgraph.types import Command
        if not self.paused:
            raise RuntimeError("This investigation is not waiting for a review")
        self._stream(Command(resume=answer), on_step)

    def result(self, save: bool = True) -> dict:
        return _finish(self.state, self.cfg, self.split, self.t0, self.clients, save, self.timeline)


def investigate(well_id: str, as_of: date, split: str = "practice", note_client=None, check_client=None,
                brief_client=None, save: bool = True, review=None, wider: bool = True,
                config: dict | None = None) -> dict:
    """Run the graph for one well. `review` is None (no pause) or a function that is shown
    the brief and returns the engineer's answer ("yes" or a correction)."""
    inv = Investigation(well_id, as_of, split, note_client, check_client, brief_client,
                        review=review is not None, wider=wider, config=config)
    if inv.run():                                               # paused at the review
        inv.resume(review(inv.state["brief"]))
    return inv.result(save)
