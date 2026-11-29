"""Stage 12: validate the brief and save the trace.

Plain words: the brief is the only thing most people will read, so the code checks it
against the findings before it goes out.

What the code FIXES (and lists in `fixed`):
  - a cause the brief names that was not kept: removed; a kept cause it left out: added;
  - a share or volume that differs from stage 9: replaced with stage 9's figure;
  - a record ID in a list that is not a real record: removed;
  - a [record ID] in the text that is not a real record: removed from the text;
  - a confidence note that does not state the level stage 10 gave: replaced.

What it can only FLAG (listed in `problems`, shown at the top of the brief):
  - a number or date in the text that appears nowhere in the findings (small counts up
    to 10 and clock times are not checked);
  - a paper-only loss whose headline does not say so.

Then everything is saved:
  outputs/traces/<well>_<date>.json   every stage's output, every model call (model, prompt
                                      version, cache hit, tokens), the validation, timings
  outputs/briefs/<well>_<date>.md     the brief as the engineer sees it
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from investigator.config import ROOT
from investigator.models import BriefCause, BriefForm, Confidence, ScoreResult, Validation

ID = re.compile(r"\[([A-Z]{1,3}-[\w-]+|\d{7})\]")
NUMBER = re.compile(r"(?<![\w/-])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?![\w/])")
DATE = re.compile(r"\b(\d{2}/\d{2}(?:/\d{4})?)\b")
TIME = re.compile(r"\b\d{1,2}:\d{2}(?:\s?[AP]M)?\b")
SMALL = {str(i) for i in range(11)}       # counts like "2 notes" or "3 wells" need no source


def _norm(x: str) -> str:
    x = x.replace(",", "")
    return x[:-2] if x.endswith(".0") else x


def validate_brief(form: BriefForm, findings: str, known_ids: set[str], scores: ScoreResult,
                   confidence: Confidence, dismissed: list | None = None) -> tuple[BriefForm, Validation]:
    fixed, problems = [], []
    known = set(known_ids)

    # ---- causes, shares and volumes come from stage 9, always ----
    by_code = {s.cause_id: s for s in scores.causes}
    causes = []
    for c in form.causes:
        if c.cause_id not in scores.kept:
            fixed.append(f"Removed {c.cause_id}: stage 9 did not keep it.")
            continue
        s = by_code[c.cause_id]
        want_pct, want_boe = round(s.share * 100), round(s.lost_boe, 1)
        if c.share_pct != want_pct or abs(c.lost_boe - want_boe) > 0.5:
            fixed.append(f"{c.cause_id}: share {c.share_pct}% / {c.lost_boe} boe set to stage 9's {want_pct}% / {want_boe} boe.")
            c.share_pct, c.lost_boe = want_pct, want_boe
        causes.append(c)
    for cid in scores.kept:
        if cid not in {c.cause_id for c in causes}:
            s = by_code[cid]
            causes.append(BriefCause(cause_id=cid, share_pct=round(s.share * 100), lost_boe=round(s.lost_boe, 1),
                                     why=s.explanation, record_ids=[]))
            fixed.append(f"Added {cid}: stage 9 kept it but the brief left it out.")
    order = {c: i for i, c in enumerate(scores.kept)}
    form.causes = sorted(causes, key=lambda c: order[c.cause_id])

    # ---- record IDs in lists ----
    checked_ids = 0
    for group in (form.causes, form.not_the_cause):
        for item in group:
            good = [r for r in item.record_ids if r in known]
            checked_ids += len(item.record_ids)
            for r in set(item.record_ids) - set(good):
                fixed.append(f"Removed unknown record ID {r}.")
            item.record_ids = good
    kept_doubts = {}
    for d in form.records_to_doubt:
        checked_ids += 1
        if d.record_id not in known:
            fixed.append(f"Removed a doubt about unknown record {d.record_id}.")
        elif d.record_id in kept_doubts:                 # one line per record, reasons joined
            kept_doubts[d.record_id].why += " Also: " + d.why
            fixed.append(f"Combined the two lines about {d.record_id}.")
        else:
            kept_doubts[d.record_id] = d
    form.records_to_doubt = list(kept_doubts.values())

    # Ruled-out items keep the record IDs the code found for them, even if the brief left them out.
    for item in form.not_the_cause:
        if not item.record_ids and dismissed:
            what = item.what.lower()
            match = next((ids for name, _, ids in dismissed if name.split(" (")[0].lower() in what
                          or what.split(" (")[0] in name.lower()), None)
            if match:
                item.record_ids = [r for r in match if r in known]
                fixed.append(f"Added the record IDs for \"{item.what}\" ({', '.join(item.record_ids)}).")

    # ---- record IDs and numbers in the text ----
    allowed_numbers = {_norm(n) for n in NUMBER.findall(findings)}
    allowed_dates = set(DATE.findall(findings)) | {d[:5] for d in DATE.findall(findings)}
    checked_numbers = 0

    def clean(text: str) -> str:
        nonlocal checked_ids, checked_numbers
        for rid in ID.findall(text):
            checked_ids += 1
            if rid not in known:
                text = text.replace(f"[{rid}]", "")
                fixed.append(f"Removed unknown record ID [{rid}] from the text.")
        bare = ID.sub("", text)
        for d in DATE.findall(bare):
            checked_numbers += 1
            if d not in allowed_dates and d[:5] not in allowed_dates:
                problems.append(f"The brief mentions the date {d}, which is not in the findings.")
        for n in NUMBER.findall(TIME.sub("", DATE.sub("", bare))):
            checked_numbers += 1
            if _norm(n) not in allowed_numbers and _norm(n) not in SMALL:
                problems.append(f"The brief mentions {n}, which is not in the findings.")
        return text

    form.headline = clean(form.headline)
    form.what_happened = clean(form.what_happened)
    for c in form.causes:
        c.why = clean(c.why)
    for d in form.not_the_cause:
        d.why = clean(d.why)
    for d in form.records_to_doubt:
        d.why = clean(d.why)
    form.confidence_note = clean(form.confidence_note)
    form.next_steps = [clean(s) for s in form.next_steps][:4]

    # ---- confidence and paper loss ----
    if confidence.level.lower() not in form.confidence_note.lower():
        form.confidence_note = f"{confidence.level}. {confidence.why}"
        fixed.append(f"Confidence note replaced: it did not state the level ({confidence.level}).")
    if scores.real_loss == "no" and "paper" not in form.headline.lower():
        problems.append("The loss is on paper only, but the headline does not say so.")

    problems = list(dict.fromkeys(problems))
    return form, Validation(passed=not problems, fixed=fixed, problems=problems,
                            checked_ids=checked_ids, checked_numbers=checked_numbers)


def save_trace(stages: dict, run_info: dict, brief_markdown: str, out_dir: Path | None = None) -> tuple[Path, Path]:
    """Write the full trace (JSON) and the brief (Markdown, plus a PDF copy beside it).
    Returns the trace and Markdown paths; the PDF has the same name ending in .pdf."""
    out_dir = out_dir or ROOT / "outputs"
    stem = f"{run_info['well_id']}_{run_info['as_of'].replace('-', '')}"
    traces, briefs = out_dir / "traces", out_dir / "briefs"
    traces.mkdir(parents=True, exist_ok=True)
    briefs.mkdir(parents=True, exist_ok=True)

    def dump(v):
        if hasattr(v, "model_dump"):
            return v.model_dump(mode="json")
        if isinstance(v, list):
            return [dump(x) for x in v]
        return v
    body = {"run": run_info, "stages": {k: dump(v) for k, v in stages.items()}}
    body["run"]["trace_hash"] = hashlib.sha256(json.dumps(body["stages"], sort_keys=True, default=str)
                                               .encode()).hexdigest()[:16]
    body["run"]["saved_at"] = datetime.now().isoformat(timespec="seconds")
    tpath, bpath = traces / f"{stem}.json", briefs / f"{stem}.md"
    tpath.write_text(json.dumps(body, indent=1, default=str), encoding="utf-8")
    bpath.write_text(brief_markdown, encoding="utf-8")
    try:                                    # the PDF is a convenience: it never stops a run
        from investigator.brief_pdf import markdown_to_pdf
        markdown_to_pdf(brief_markdown, bpath.with_suffix(".pdf"))
    except Exception:
        bpath.with_suffix(".pdf").unlink(missing_ok=True)
    return tpath, bpath
