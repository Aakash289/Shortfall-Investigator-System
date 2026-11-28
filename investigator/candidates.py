"""Stage 6: candidate causes. Which of the 21 causes could possibly explain this loss?

Plain words: start from the whole catalogue and remove only what is physically
impossible for this well. Everything else stays on the list, even if it looks unlikely,
because stage 7 should weigh it with evidence rather than have it quietly dropped here.

A cause is impossible when:
  - the catalogue says it cannot affect this kind of well (an ESP failure on a rod pump
    well, liquid loading on an oil well, a power outage on a well with no electric lift);
  - it is about a meter the well does not have: a meter fault needs a metered well, and
    an allocation error needs an allocated one.

For each remaining cause we also note two quick fits, used later as weak evidence:
  - shape: is the loss sudden or gradual, as the cause usually is?
  - scope: does the cause's usual reach (one well, a battery, a feeder) match what
    stage 3 found?
"""

from __future__ import annotations

from catalog import load_catalog
from investigator.models import Candidate, Candidates, Intake, Scoping


def article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def run_candidates(intake: Intake, scoping: Scoping) -> Candidates:
    keep, out = [], []
    shared_type = scoping.shared_group.group_type if scoping.shared_group else None
    for cause in load_catalog().values():
        base = dict(cause_id=cause.id, name=cause.name, group=cause.group)
        if not cause.can_affect(intake.well_type, intake.lift_type):
            lifts = " or ".join(x.replace("_", " ") for x in cause.applies_to.lift_types)
            kind = f"{intake.lift_type.replace('_', ' ')} {intake.well_type}"
            out.append(Candidate(**base, possible=False,
                                 why=f"Not possible: {cause.name} affects {' and '.join(cause.applies_to.well_types)} wells "
                                     f"{'of any lift type' if lifts == 'any' else 'lifted by ' + lifts}, "
                                     f"and {intake.well_id} is {article(kind)} {kind} well."))
            continue
        if cause.id == "meter_fault" and not intake.is_metered:
            out.append(Candidate(**base, possible=False,
                                 why=f"Not possible: {intake.well_id} has no meter of its own; its volume is allocated."))
            continue
        if cause.id == "allocation_error" and intake.is_metered:
            out.append(Candidate(**base, possible=False,
                                 why=f"Not possible: {intake.well_id} is metered, so allocation does not set its volume."))
            continue
        shape_fits = cause.shape == "either" or cause.shape == intake.shape
        if cause.scope == "well":
            scope_fits = scoping.scope == "well"
        else:
            # A shared cause fits if stage 3 found that kind of group dropping, even when
            # the well turned out worse than its group.
            area_like = {"area", "field"}
            scope_fits = (cause.scope == scoping.scope or cause.scope == shared_type
                          or (cause.scope in area_like and (scoping.scope in area_like or shared_type in area_like)))
        keep.append(Candidate(**base, possible=True, shape_fits=shape_fits, scope_fits=scope_fits,
                              why=f"Possible for {article(intake.lift_type)} {intake.lift_type.replace('_', ' ')} {intake.well_type} well. "
                                  f"Usually {cause.shape} ({'fits' if shape_fits else 'does not fit'} this {intake.shape} loss), "
                                  f"usually reaches {cause.scope.replace('_', ' ')} "
                                  f"({'fits' if scope_fits else 'does not fit'} the scope found)."))
    return Candidates(candidates=keep, ruled_out=out)
