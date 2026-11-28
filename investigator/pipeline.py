"""Entry point for one investigation, and the helper that lists every known record ID.

Plain words: drop 11 ran the twelve stages in a straight line here. Since drop 12 the
same stages run as a LangGraph graph (investigator/graph.py), which adds the branches:
shared or single route, a second look when confidence is Low, an optional engineer
review. investigate() below simply hands over to the graph.

    python -m investigator.run_stages --scenario SC-P07 --brief
"""

from __future__ import annotations

from datetime import date


def known_ids(intake, context, notes, contradictions, evidence, store) -> set[str]:
    ids = set(context.record_ids) | {f.note_id for f in notes.facts}
    ids |= {c.record_a for c in contradictions.contradictions} | {c.record_b for c in contradictions.contradictions}
    ids |= {r for e in evidence.items + contradictions.added_evidence for r in e.record_ids}
    ids |= set(store.wells()["well_id"]) | set(context.facility_ids) | {intake.power_feeder_id, intake.gathering_line_id}
    return ids


def investigate(well_id: str, as_of: date, split: str = "practice", note_client=None, check_client=None,
                brief_client=None, save: bool = True, config: dict | None = None, review=None,
                wider: bool = True) -> dict:
    """Run one investigation. Since drop 12 this goes through the LangGraph graph in
    investigator/graph.py, which adds the branches; the stages are the same."""
    from investigator.graph import investigate as run_graph
    return run_graph(well_id, as_of, split, note_client, check_client, brief_client, save=save,
                     review=review, wider=wider, config=config)
