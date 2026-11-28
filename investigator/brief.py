"""Stage 11: the brief (LLM, Sonnet). Write up the findings for the morning call.

Plain words: by now everything has been worked out and checked by code: the loss, the
causes and their shares, the evidence, the records not to believe, the confidence. The
brief only has to say it clearly. So:

  1. The code gathers the findings into one plain text block (build_findings). Every
     number and record ID the brief may use is in it.
  2. Sonnet, as a production engineer writing for the foreman (prompts/brief_writer.md),
     fills in a brief form: headline, what happened, causes, what looked guilty but is
     not, records to doubt, a confidence note, next steps.
  3. Stage 12 checks the form against the findings before anyone sees it.
  4. The code lays the form out as Markdown (render). The confidence checklist and the
     similar past cases are added by the code, not written by the model.

If the model cannot be reached, a plain brief is written by the code from the same
findings (template_form), and the brief says so.
"""

from __future__ import annotations

import pandas as pd

from catalog import load_catalog
from investigator.config import load_config
from investigator.llm.client import LLMClient, LLMError
from investigator.llm.prompts import load_prompt
from investigator.models import (BriefCause, BriefDismissed, BriefDoubt, BriefForm, Candidates, Confidence,
                                 ContextPack, ContradictionResult, EvidenceSet, Intake, RealityCheck,
                                 ScoreResult, Scoping, SimilarCase, Validation)

ORDER = {"strong": 0, "moderate": 1, "weak": 2}
EVENT_CAUSE = {"weather": ("hydrates_freeze", "weather_access"), "planned_shutdown": ("planned_shutdown",),
               "power_outage": ("power_outage",), "curtailment": ("curtailment",)}


def _evidence_lines(items, n=5):
    out = []
    for e in sorted(items, key=lambda e: ORDER[e.strength])[:n]:
        ids = f" [{', '.join(e.record_ids[:4])}]" if e.record_ids else ""
        out.append(f"    - {'for' if e.supports else 'against'}, {e.strength}, {e.source}: {e.says}{ids}")
    return out


def dismissed_causes(evidence: EvidenceSet, scores: ScoreResult, candidates: Candidates,
                     context: ContextPack, intake: Intake) -> list[tuple[str, str, list]]:
    """Things that looked guilty but were ruled out: (what, why, record IDs).

    A cause counts if something pointed at it (an event or a note) but it was not kept, or
    if it was impossible for this well while the calendar has an event that suggests it."""
    catalog = load_catalog()
    out = []
    kept = set(scores.kept)
    for s in scores.causes:
        if s.cause_id in kept:
            continue
        mine = [e for e in evidence.items if e.cause_id == s.cause_id and not e.set_aside]
        pointed = [e for e in mine if e.supports and e.source in ("events", "notes")]
        against = [e for e in mine if not e.supports and e.strength in ("strong", "moderate")]
        if pointed and (against or s.score < 4):
            why = against[0].says if against else f"Only {s.score} points, below the keep threshold."
            ids = sorted({r for e in pointed + against for r in e.record_ids})
            out.append((s.name, why, ids))
    events = pd.DataFrame(context.events)
    if len(events):
        # Only events around the loss count as "looking guilty".
        s_, e_ = pd.to_datetime(events["start_time"]), pd.to_datetime(events["end_time"])
        near = (e_ >= pd.Timestamp(context.window_end) - pd.Timedelta(days=2)) & \
               (s_ <= pd.Timestamp(context.window_end) + pd.Timedelta(days=2))
        mine = events["scope_id"].isin([intake.area, intake.field_id, intake.facility_id, intake.power_feeder_id,
                                         intake.gathering_line_id])
        events = events[near & mine]            # only events aimed at this well's own groups
    for c in candidates.ruled_out:
        for etype, causes in EVENT_CAUSE.items():
            if c.cause_id in causes and len(events) and (events["event_type"] == etype).any():
                ev = events[events["event_type"] == etype]
                out.append((f"{catalog[c.cause_id].name} ({', '.join(ev['event_id'][:2])} on the calendar)",
                            c.why, list(ev["event_id"][:2])))
    return out


def build_findings(intake: Intake, reality: RealityCheck, scoping: Scoping, context: ContextPack,
                   candidates: Candidates, evidence: EvidenceSet, contradictions: ContradictionResult,
                   scores: ScoreResult, confidence: Confidence, as_of) -> str:
    catalog = load_catalog()
    ph = intake.phases
    L = [f"WELL: {intake.well_id} ({intake.well_name}), {intake.lift_type.replace('_', ' ')} {intake.well_type} well at "
         f"{intake.facility_id}, {'metered' if intake.is_metered else 'allocated'}. Investigated the morning of {as_of:%m/%d/%Y}.",
         f"LOSS: from {intake.loss_start:%m/%d/%Y} to {intake.loss_end:%m/%d/%Y} ({intake.days} day(s)), {intake.shape}. "
         f"{scores.lost_boe:,.1f} boe lost, {intake.gap_pct:.0%} of forecast. Last day {intake.flag_day_gap:.0%} short. "
         f"Oil {ph['oil'].lost:,.1f} bbl, gas {ph['gas'].lost:,.1f} Mcf, water {ph['water'].lost:,.1f} bbl below forecast. "
         f"Hours lost {intake.uptime_lost_hours:.0f}.",
         f"REAL OR PAPER: {scores.real_loss}. {scores.summary}",
         f"SCOPE: {scoping.summary}",
         "CAUSES:"]
    for cid in scores.kept:
        s = next(x for x in scores.causes if x.cause_id == cid)
        L.append(f"  - {cid} ({catalog[cid].name}): {round(s.share * 100)}% of the loss, {s.lost_boe:,.1f} boe. "
                 f"Share basis: {s.split_basis}. {s.explanation}")
        L += _evidence_lines([e for e in evidence.items + contradictions.added_evidence
                              if e.cause_id == cid and e.supports and not e.set_aside])
    if not scores.kept:
        L.append("  - none kept." + (f" Best lead to check: {scores.best_lead}." if scores.best_lead else ""))
    if scores.unexplained_share >= 0.05:
        L.append(f"UNEXPLAINED: {round(scores.unexplained_share * 100)}% of the loss ({scores.unexplained_boe:,.1f} boe).")
    L.append("LOOKED GUILTY BUT RULED OUT:")
    dis = dismissed_causes(evidence, scores, candidates, context, intake)
    L += [f"  - {w}: {why} [{', '.join(ids)}]" if ids else f"  - {w}: {why}" for w, why, ids in dis] or ["  - none"]
    L.append("RECORDS NOT TO BELIEVE:")
    doubt = [c for c in contradictions.contradictions if c.verified]
    L += [f"  - {c.distrust} ({c.well_id}, {c.production_day:%m/%d/%Y}): it says "
          f"\"{c.a_says if c.distrust == c.record_a else c.b_says}\", but {c.trust} shows "
          f"\"{c.b_says if c.distrust == c.record_a else c.a_says}\". Rule {c.rule}: {c.reason}" for c in doubt] or ["  - none"]
    L.append(f"CONFIDENCE: {confidence.level}. {confidence.why}")
    for r in confidence.what_would_raise_it:
        L.append(f"  - would raise it: {r}")
    paper = [f for f in reality.findings if f.strength == "strong"]
    if paper:
        L.append("PAPER-LOSS CHECKS: " + " ".join(f"{f.says} [{', '.join(f.record_ids[:3])}]" for f in paper))
    return "\n".join(L)


def template_form(intake, scores: ScoreResult, confidence: Confidence, contradictions: ContradictionResult,
                  evidence: EvidenceSet, candidates: Candidates, context: ContextPack) -> BriefForm:
    """A plain brief written by the code from the findings, used when the model is unavailable."""
    catalog = load_catalog()
    causes = []
    for cid in scores.kept:
        s = next(x for x in scores.causes if x.cause_id == cid)
        top = sorted([e for e in evidence.items + contradictions.added_evidence
                      if e.cause_id == cid and e.supports and not e.set_aside], key=lambda e: ORDER[e.strength])[:2]
        ids = sorted({r for e in top for r in e.record_ids})
        causes.append(BriefCause(cause_id=cid, share_pct=round(s.share * 100), lost_boe=s.lost_boe,
                                 why=" ".join(e.says for e in top) or s.explanation, record_ids=ids))
    names = " and ".join(catalog[c].name for c in scores.kept) or "no confirmed cause"
    paper = " It is on paper only: the well is producing." if scores.real_loss == "no" else ""
    head = f"{intake.well_id} lost {scores.lost_boe:,.1f} boe from {intake.loss_start:%m/%d/%Y}: {names} ({confidence.level} confidence).{paper}"
    return BriefForm(
        headline=head, what_happened=scores.summary,
        causes=causes,
        not_the_cause=[BriefDismissed(what=w, why=why, record_ids=ids)
                       for w, why, ids in dismissed_causes(evidence, scores, candidates, context, intake)],
        records_to_doubt=[BriefDoubt(record_id=c.distrust,
                                     why=f"It says {c.a_says if c.distrust == c.record_a else c.b_says}, but {c.trust} "
                                         f"shows {c.b_says if c.distrust == c.record_a else c.a_says}.")
                          for c in contradictions.contradictions if c.verified],
        confidence_note=confidence.why,
        next_steps=["Confirm the leading cause in the field."] if scores.kept else ["Check the best lead in the field."])


def write_brief(findings: str, client: LLMClient | None = None, config: dict | None = None) -> tuple[BriefForm | None, str]:
    """Ask the model for the brief. Returns (form, source); form is None if the model failed."""
    cfg = config or load_config()
    client = client or LLMClient(cfg)
    prompt = load_prompt("brief_writer")
    try:
        form, _ = client.structured(model=cfg["llm"]["brief_model"], system=prompt.system,
                                    user=prompt.user(findings=findings), schema=BriefForm,
                                    prompt_id=prompt.id, prompt_version=prompt.version)
        return form, "model"
    except LLMError:
        return None, "template"


def render(form: BriefForm, intake: Intake, scores: ScoreResult, confidence: Confidence,
           similar: list[SimilarCase], validation: Validation, source: str, as_of) -> str:
    catalog = load_catalog()
    L = [f"# {form.headline}", "",
         f"**{intake.well_id}** {intake.well_name} · {intake.facility_id} · {intake.lift_type.replace('_', ' ')} "
         f"{intake.well_type} · investigated {as_of:%m/%d/%Y} · loss {intake.loss_start:%m/%d/%Y} to "
         f"{intake.loss_end:%m/%d/%Y} · **{scores.lost_boe:,.1f} boe** · confidence **{confidence.level}**", ""]
    if validation.problems:
        L += ["> **Check before use:** " + " ".join(validation.problems), ""]
    L += ["## What happened", form.what_happened, ""]
    if form.causes:
        L += ["## Causes", "", "| Cause | Share | boe | Why |", "|---|---|---|---|"]
        for c in form.causes:
            ids = f" ({', '.join(c.record_ids)})" if c.record_ids else ""
            L.append(f"| {catalog[c.cause_id].name} | {c.share_pct}% | {c.lost_boe:,.1f} | {c.why}{ids} |")
        if scores.unexplained_share >= 0.05:
            L.append(f"| Unexplained | {round(scores.unexplained_share * 100)}% | {scores.unexplained_boe:,.1f} | "
                     f"Needs a closer look |")
        L.append("")
    if form.not_the_cause:
        L += ["## Looked guilty, but ruled out"] + [
            f"- **{d.what}**: {d.why}" + (f" ({', '.join(d.record_ids)})" if d.record_ids and not
                                         all(r in d.why for r in d.record_ids) else "") for d in form.not_the_cause] + [""]
    if form.records_to_doubt:
        L += ["## Records not to believe"] + [f"- **{d.record_id}**: {d.why}" for d in form.records_to_doubt] + [""]
    L += [f"## Confidence: {confidence.level}", form.confidence_note, ""]
    L += [f"- {'Passed' if c.passed else 'Failed'}: {c.name}. {c.says}" for c in confidence.checks] + [""]
    if form.next_steps:
        L += ["## Next steps"] + [f"{i}. {s}" for i, s in enumerate(form.next_steps, 1)] + [""]
    if similar:
        L += ["## Similar past cases", "Shown as a reminder only; past cases never add points to a cause.", ""]
        L += [f"- {s.case_id} ({s.well_id}, {s.date:%m/%d/%Y}), {s.similarity:.0%} alike on {', '.join(s.matched_on)}: "
              f"{s.cause_name}, fixed by \"{s.fix}\" in {s.days_to_resolve} days." for s in similar] + [""]
    L.append(f"_Brief written by {'Claude (brief writer v' + load_prompt('brief_writer').version + ')' if source == 'model' else 'the code (model unavailable)'}; "
             f"{validation.checked_ids} record IDs and {validation.checked_numbers} numbers checked by code._")
    return "\n".join(L)
