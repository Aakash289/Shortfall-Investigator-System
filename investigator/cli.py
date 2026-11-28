"""The command line. Run from the project folder:

    python -m investigator scenarios                          list the planted scenarios
    python -m investigator morning --date 03/14/2026          the morning list for a production day
    python -m investigator investigate --scenario SC-P07      investigate one scenario's well
    python -m investigator investigate --well W-112 --date 03/15/2026
    python -m investigator investigate --scenario SC-P15 --review    pause for engineer approval

Dates can be MM/DD/YYYY or YYYY-MM-DD. --date for `investigate` is the investigation
morning; for `morning` it is the production day that just closed.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import typer

from investigator.config import ROOT, load_config

app = typer.Typer(add_completion=False, help="Shortfall Investigator System", no_args_is_help=True)


def parse_date(text: str) -> date:
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise typer.BadParameter(f"{text!r} is not a date like 03/15/2026")


def answer_key(split: str) -> list[dict]:
    path = ROOT / "ground_truth" / f"{split}.json"
    if not path.exists():
        raise typer.BadParameter("No answer key yet. Run: python -m datagen.generate")
    return json.loads(path.read_text())


@app.command()
def scenarios(split: str = typer.Option("practice", help="practice or heldout")):
    """List the planted scenarios: ID, well, investigation morning, type."""
    for s in answer_key(split):
        d = date.fromisoformat(s["investigation_date"])
        typer.echo(f"{s['scenario_id']:7} {s['target_well_id']:6} {d:%m/%d/%Y}  {s['type']}")


@app.command()
def morning(date_: str = typer.Option(..., "--date", help="Production day, e.g. 03/14/2026"),
            split: str = typer.Option("practice"), top: int = typer.Option(15, help="How many wells to show")):
    """Stage 0: the morning list for one production day."""
    from investigator.db import DataStore
    from investigator.detector import label_wells, morning_list
    cfg = load_config()
    day = parse_date(date_)
    st = DataStore(ROOT / cfg["data"][f"{split}_db"], as_of=day + timedelta(days=1))
    try:
        start = day - timedelta(days=45)
        labels = label_wells(st.production(start=start), st.forecasts(start=start), cfg)
        ml = morning_list(labels, day, st.wells())
    finally:
        st.close()
    counts = ml["label"].value_counts().to_dict()
    typer.echo(f"Morning list for production day {day:%m/%d/%Y}: {counts.get('Shortfall', 0)} Shortfall, "
               f"{counts.get('Watch', 0)} Watch, {counts.get('Noise', 0)} Noise (within normal wobble)\n")
    for r in ml.head(top).itertuples():
        typer.echo(f"  {r.label:9} {r.well_id}  {r.well_name:20} {r.facility_id}  forecast {r.forecast_boe:7.1f}  "
                   f"actual {r.actual_boe:7.1f}  lost {r.lost_boe:6.1f} boe  ({r.gap:.0%})")


@app.command()
def investigate(scenario: str = typer.Option(None, help="Scenario ID, e.g. SC-P07"),
                well: str = typer.Option(None, help="Well ID, e.g. W-112"),
                date_: str = typer.Option(None, "--date", help="Investigation morning, e.g. 03/15/2026"),
                split: str = typer.Option("practice"),
                review: bool = typer.Option(False, help="Pause for the engineer to approve or correct the brief"),
                wider: bool = typer.Option(True, help="Allow the second, wider look when confidence is Low"),
                quiet: bool = typer.Option(False, help="Only the headline, confidence and file paths")):
    """Investigate one well: all twelve stages, the brief, the checks and the trace."""
    from investigator.graph import investigate as run
    from investigator.llm.client import LLMError
    if scenario:
        s = next((x for x in answer_key(split) if x["scenario_id"] == scenario), None)
        if s is None:
            raise typer.BadParameter(f"No scenario {scenario} in the {split} set")
        well, as_of = s["target_well_id"], date.fromisoformat(s["investigation_date"])
    elif well and date_:
        as_of = parse_date(date_)
    else:
        raise typer.BadParameter("Give --scenario, or --well and --date")

    def ask(brief):
        typer.echo(brief.markdown)
        typer.echo("\nReview this brief:  1 approve   2 approve with a correction   3 reject")
        choice = typer.prompt("Your choice", default="1").strip()
        if choice.startswith("2"):
            return {"decision": "correct", "comment": typer.prompt("Type the correction")}
        if choice.startswith("3"):
            return {"decision": "reject", "comment": typer.prompt("Why is it rejected", default="")}
        return {"decision": "approve"}

    try:
        out = run(well, as_of, split, review=ask if review else None, wider=wider)
    except LLMError as e:
        raise SystemExit(f"Could not run: {e}")
    b, v, c = out["brief"], out["validation"], out["confidence"]
    if quiet:
        typer.echo(f"{b.form.headline}\nConfidence: {c.level}")
    elif not review:
        typer.echo(b.markdown)
    calls = out["llm_calls"]
    typer.echo(f"\n---\nPath: {' > '.join(out['path'])}")
    if out.get("first_pass"):
        typer.echo(f"Second look: first pass was {out['first_pass']['confidence']}, now {c.level}.")
    typer.echo(f"Checks: {'passed' if v.passed else 'problems found'}, {len(v.fixed)} fixed "
               f"({v.checked_ids} record IDs, {v.checked_numbers} numbers checked)")
    for x in v.problems:
        typer.echo(f"  problem: {x}")
    typer.echo(f"Model calls: {len(calls)} ({sum(1 for x in calls if x['from_cache'])} from cache), "
               f"{out['run']['seconds']} s")
    if out.get("review"):
        r = out["review"]
        typer.echo(f"Review: {r['decision']}" + (f" ({r['comment']})" if r.get("comment") else ""))
    typer.echo(f"Brief: {out['brief_path']}\nTrace: {out['trace_path']}")


if __name__ == "__main__":
    app()
