"""The shapes of what each stage hands to the next.

Plain words: every stage writes its result into one of these Pydantic models. They act
as a contract: a later stage (or the LLM) can rely on the fields being there and being
the right type, and the trace file is just these models saved as JSON.

Every finding carries the record IDs it rests on (P-112-20260314, N-2240, WO-0412 ...),
so the brief can cite them and the validator can check the citations are real.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

Strength = Literal["strong", "moderate", "weak"]


class Finding(BaseModel):
    """One observation from the data, with the records behind it."""
    kind: str                                   # e.g. "stale_forecast", "unreported_downtime"
    strength: Strength
    says: str                                   # one plain sentence
    record_ids: list[str] = Field(default_factory=list)
    numbers: dict[str, float | int | str | None] = Field(default_factory=dict)


# ---- Stage 1: intake ------------------------------------------------------------

class PhaseLoss(BaseModel):
    forecast: float
    actual: float
    lost: float
    lost_pct: float | None


class Trend(BaseModel):
    before: float | None                        # average over the 14 days before the loss
    during: float | None                        # average over the loss window
    change: float | None


class ChokeChange(BaseModel):
    date: date
    from_64ths: int
    to_64ths: int
    record_id: str


class Intake(BaseModel):
    well_id: str
    well_name: str
    api_number: str
    facility_id: str
    power_feeder_id: str
    gathering_line_id: str
    field_id: str
    area: str
    well_type: str
    lift_type: str
    is_metered: bool
    as_of: date                                 # investigation morning
    last_day: date                              # last production day visible
    flag_label: str                             # Shortfall or Watch on the last day
    loss_start: date
    loss_end: date
    days: int
    shape: Literal["sudden", "gradual"]
    forecast_boe: float
    actual_boe: float
    lost_boe: float
    gap_pct: float                              # over the window
    flag_day_gap: float
    wobble: float                               # the well's normal daily scatter
    phases: dict[str, PhaseLoss]
    water_cut: Trend
    tubing_psig: Trend
    casing_psig: Trend
    line_psig: Trend
    uptime_lost_hours: float
    choke_changes: list[ChokeChange]
    record_ids: list[str]                       # production rows in the window


# ---- Stage 2: reality check --------------------------------------------------------

class ForecastInfo(BaseModel):
    version: str
    method: str
    created_date: date
    age_days: int


class RealityCheck(BaseModel):
    forecast: ForecastInfo | None
    findings: list[Finding]
    paper_loss_suspected: bool                  # a hint only: the pipeline never stops here
    summary: str


# ---- Stage 3: scoping -----------------------------------------------------------------

class GroupCheck(BaseModel):
    group_type: Literal["feeder", "battery", "gathering_line", "area", "field"]
    group_id: str
    pool: str                                   # which wells were compared, in plain words
    pool_size: int
    dropped: int
    share: float
    dropped_well_ids: list[str]
    event_ids: list[str]                        # calendar events aimed at this group around the start
    shared: bool
    why: str


class Scoping(BaseModel):
    groups: list[GroupCheck]
    scope: Literal["well", "feeder", "battery", "gathering_line", "area", "field"]
    scope_id: str
    shared_group: GroupCheck | None             # the shared drop found, even when the well is worse
    target_drop: float
    group_median_drop: float | None
    worse_than_group: bool
    affected_well_ids: list[str]
    route: Literal["shared", "single"]
    summary: str


# ---- Stage 4: context -------------------------------------------------------------------

class ContextPack(BaseModel):
    """Everything later stages may read, already cut off at the investigation morning."""
    window_start: date                          # 14 days before the loss start
    window_end: date
    facility_ids: list[str]
    notes: list[dict]
    work_orders: list[dict]
    events: list[dict]
    well_tests: list[dict]
    facility_daily: list[dict]
    neighbours: list[dict]                      # same-battery wells: gap before and during
    record_ids: list[str]                       # every ID in this pack, for citation checks


# ---- Stage 5: note reading -------------------------------------------------------------
# The first two models are the form Claude fills in. The last two are what the stage hands
# on after the code has checked Claude's answer.

Observation = Literal[
    "stopped", "would_not_restart", "restarted", "trip_or_alarm", "reset", "low_rate",
    "high_water", "gas_change", "pressure_high", "pressure_low", "choke_change",
    "frozen_or_methanol", "paraffin_or_hot_oil", "chemical_treatment", "sand_or_solids",
    "waiting_on_rig", "work_requested", "power_outage", "compressor_down",
    "high_line_pressure", "planned_shut_in", "roads_or_weather", "well_test",
    "sales_cutback", "routine", "other"]


class NoteFact(BaseModel):
    note_id: str = Field(description="The note's ID exactly as given, e.g. N-2231")
    well_ids: list[str] = Field(description="Roster well IDs this fact is about; empty for a battery-wide fact")
    subject: Literal["well", "battery", "feeder", "gathering_line", "area", "none"]
    observation: Observation
    detail: str = Field(description="Plain-English paraphrase of what the note says, at most 20 words")
    status_after: Literal["running", "down", "unknown"]
    well_match: Literal["certain", "likely", "unsure"]


class NoteReading(BaseModel):
    facts: list[NoteFact]


class ReadFact(NoteFact):
    timestamp: str                              # MM/DD/YYYY HH:MM
    production_day: date                        # a note before 7:00 AM describes the day before
    about_target: bool
    also_could_be: list[str] = Field(default_factory=list)   # other roster wells the crew's name fits
    checks: list[str] = Field(default_factory=list)   # what the code changed or doubted


class NoteReadingResult(BaseModel):
    facts: list[ReadFact]
    notes_read: int
    notes_with_facts: int
    dropped: list[str]                          # facts the code threw out, with the reason
    missed_mentions: list[str] = Field(default_factory=list)   # wells named in a note but in no fact
    calls: list[dict]                           # model, prompt version, cache hit, tokens


# ---- Stages 6 and 7: candidates and evidence ------------------------------------------------

Source = Literal["production", "pressure", "uptime", "notes", "work_orders", "events", "tests",
                 "neighbours", "facility", "forecast", "allocation"]


class Candidate(BaseModel):
    cause_id: str
    name: str
    group: str
    possible: bool
    why: str                                    # why it is on the list, or why it is ruled out
    shape_fits: bool | None = None
    scope_fits: bool | None = None


class Candidates(BaseModel):
    candidates: list[Candidate]                 # only the possible ones
    ruled_out: list[Candidate]                  # impossible for this well, with the reason


class Evidence(BaseModel):
    cause_id: str
    supports: bool                              # True = for this cause, False = against it
    strength: Strength
    source: Source
    says: str
    record_ids: list[str] = Field(default_factory=list)
    set_aside: str | None = None                # why stage 8 set it aside (it rests on a record not to believe)


class EvidenceSet(BaseModel):
    items: list[Evidence]
    features: dict[str, float | int | str | bool | None]    # the measurements the rules used


# ---- Stage 8: contradictions ----------------------------------------------------------------
# ProposedContradiction / ContradictionReport are the form Sonnet fills in. Contradiction and
# ContradictionResult are what the stage hands on after the code has checked them.

class ProposedContradiction(BaseModel):
    record_a: str = Field(description="ID of the first record, exactly as in the case file")
    record_b: str = Field(description="ID of the second record, exactly as in the case file")
    well_id: str = Field(description="The well both records are about, or the battery ID for a battery-wide record")
    production_day: str = Field(description="The production day both records describe, MM/DD/YYYY")
    a_says: str = Field(description="What record A claims, in a few words")
    b_says: str = Field(description="What record B claims, in a few words")
    trust: str = Field(description="The ID of the record to believe")
    rule: int = Field(description="The number of the trust rule that decides it (1 to 5)")
    reason: str = Field(description="One sentence on why the trusted record wins")


class ContradictionReport(BaseModel):
    contradictions: list[ProposedContradiction]


class Contradiction(BaseModel):
    record_a: str
    record_b: str
    well_id: str
    production_day: date
    a_says: str
    b_says: str
    trust: str                                  # the record to believe, as decided by the code's rules
    distrust: str
    rule: int
    reason: str
    found_by: Literal["model", "code", "both"]
    verified: bool                              # the code confirmed the disagreement in the data
    notes: list[str] = Field(default_factory=list)   # what the code changed or doubted


class ContradictionResult(BaseModel):
    contradictions: list[Contradiction]
    rejected: list[str]                         # proposals the code threw out, with the reason
    added_evidence: list[Evidence]              # evidence a contradiction itself provides
    discounted: list[str]                       # evidence set aside because it rests on a distrusted record
    calls: list[dict]


# ---- Stage 9: score and loss split ------------------------------------------------------------

class CauseScore(BaseModel):
    cause_id: str
    name: str
    group: str
    points_for: int
    points_against: int
    score: int                                  # points_for - points_against
    sources: list[str]                          # kinds of source that support it
    kept: bool                                  # score >= keep threshold
    explanation: str                            # how the score adds up, in plain words
    share: float = 0.0                          # share of the lost volume it explains
    lost_boe: float = 0.0
    split_basis: str = ""                       # how its share was worked out


class ScoreResult(BaseModel):
    causes: list[CauseScore]                    # every candidate, best first
    kept: list[str]                             # cause IDs kept, largest share of the loss first
    best_lead: str | None = None                # when nothing is kept: the best-scoring cause, as a lead to check
    lost_boe: float
    unexplained_share: float
    unexplained_boe: float
    real_loss: Literal["yes", "no", "partly"]   # is the lost volume real or on paper?
    summary: str


# ---- Stage 10: confidence ---------------------------------------------------------------------

class Check(BaseModel):
    name: str
    passed: bool
    says: str


class Confidence(BaseModel):
    level: Literal["High", "Medium", "Low"]
    checks: list[Check]
    why: str                                    # one plain paragraph: why this level
    what_would_raise_it: list[str]


# ---- Similar past cases -------------------------------------------------------------------------

class SimilarCase(BaseModel):
    case_id: str
    date: date
    well_id: str
    similarity: float
    matched_on: list[str]
    cause_id: str
    cause_name: str
    fix: str
    days_to_resolve: int


# ---- Stage 11: the brief ------------------------------------------------------------------------
# BriefForm is what Sonnet fills in; the code renders it and checks it in stage 12.

class BriefCause(BaseModel):
    cause_id: str = Field(description="Cause ID exactly as given in the findings")
    share_pct: int = Field(description="Share of the loss, whole percent, as given in the findings")
    lost_boe: float = Field(description="boe this cause explains, as given in the findings")
    why: str = Field(description="One or two plain sentences on why, citing record IDs in brackets")
    record_ids: list[str] = Field(description="Record IDs this rests on, exactly as given")


class BriefDismissed(BaseModel):
    what: str = Field(description="The cause or record that looked guilty but is not, in a few words")
    why: str = Field(description="One plain sentence on why it is ruled out")
    record_ids: list[str]


class BriefDoubt(BaseModel):
    record_id: str
    why: str = Field(description="One plain sentence: what it claims and which record shows it is wrong")


class BriefForm(BaseModel):
    headline: str = Field(description="One sentence: the well, what is wrong, and how sure we are")
    what_happened: str = Field(description="Two to four plain sentences telling the story with dates and record IDs")
    causes: list[BriefCause]
    not_the_cause: list[BriefDismissed]
    records_to_doubt: list[BriefDoubt]
    confidence_note: str = Field(description="One or two sentences restating the confidence level and its reason")
    next_steps: list[str] = Field(description="Up to four concrete actions for the field team, most urgent first")


class Brief(BaseModel):
    form: BriefForm
    markdown: str
    source: Literal["model", "template"]        # template: written by code when the model was unavailable
    similar_cases: list[SimilarCase]


# ---- Stage 12: validation and trace -----------------------------------------------------------------

class Validation(BaseModel):
    passed: bool                                # no problem left after the fixes
    fixed: list[str]                            # what the code corrected in the brief
    problems: list[str]                         # what it could not correct, shown on the brief
    checked_ids: int
    checked_numbers: int
