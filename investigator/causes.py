"""How the investigator RECOGNISES each of the 21 causes: one small rule set per cause.

Plain words: catalog/causes.yaml says what a cause is. This file says what an engineer
looks for to recognise it, written independently, so the evaluation does not simply
compare the generator with itself.

Each rule reads the measurements of the well (see evidence.measure), the note facts from
stage 5, work orders, events, the battery's daily totals, what stage 3 found about the
neighbours and what stage 2 found about paper losses. It returns evidence items:

    for or against | strong, moderate or weak | which kind of source | one sentence | record IDs

Rough guide to strength:
  strong    a record that names the problem (a work order to pull the ESP, a crew note
            saying "wont restart", the compressor logged as tripped), or a measurement that
            is hard to explain any other way (water cut up 8 points with liquid steady)
  moderate  a clear pattern that fits, but could have another explanation
  weak      consistent with the cause, but common to several causes

A note matched to the well only as "unsure" by stage 5 counts one level weaker.
"""

from __future__ import annotations

from datetime import timedelta

import pandas as pd

from investigator.models import Candidate, Evidence

LOWER = {"strong": "moderate", "moderate": "weak", "weak": "weak"}


# ---- helpers ---------------------------------------------------------------------------

def E(cause, supports, strength, source, says, ids=()):
    return Evidence(cause_id=cause, supports=supports, strength=strength, source=source, says=says,
                    record_ids=[str(i) for i in ids])


def _num(x, default=0.0):
    return default if x is None else x


def target_notes(case, observations, lead_days=5, words=None, need_words=False):
    """Facts about the flagged well, from a few days before the loss to the morning.
    A fact counts if its observation is in the list, or its wording has one of the words.
    With need_words, the wording must have one of the words (e.g. "frac")."""
    since = case.intake.loss_start - timedelta(days=lead_days * case.extra.get("lead_scale", 1))
    out = []
    for f in case.notes.facts:
        if not f.about_target or f.production_day < since:
            continue
        has_word = bool(words) and any(w in f.detail.lower() for w in words)
        if need_words:
            if has_word:
                out.append(f)
        elif f.observation in observations or has_word:
            out.append(f)
    return out


def shut_in_on_purpose(case):
    return target_notes(case, set(), words=("frac", "per eng", "per completions", "loto"), need_words=True)


CLOSED_ROADS = ("roads closed", "road closed", "couldnt get", "couldn't get", "could not get", "washed out",
                "flooded", "impassable", "no access")


def group_notes(case, observations, lead_days=2, words=None, need_words=False):
    """Battery-wide (or wider) facts in the window: "comp down", "roads closed".
    With need_words, the observation must match AND the wording must have one of the words."""
    since = case.intake.loss_start - timedelta(days=lead_days * case.extra.get("lead_scale", 1))
    out = []
    for f in case.notes.facts:
        if f.subject == "well" or f.production_day < since:
            continue
        has_word = bool(words) and any(w in f.detail.lower() for w in words)
        if (need_words and (f.observation in observations or not observations) and has_word) or \
                (not need_words and (f.observation in observations or has_word)):
            out.append(f)
    return out


def note_evidence(cause, facts, strength, says):
    if not facts:
        return []
    seen, uniq = set(), []
    for x in facts:                      # one note can hold several facts: count the note once
        if x.note_id not in seen:
            seen.add(x.note_id)
            uniq.append(x)
    facts = uniq
    sure = any(f.well_match != "unsure" or f.subject != "well" for f in facts)
    first = facts[0]
    text = f"{says}: \"{first.detail}\" ({first.note_id}, {first.timestamp})"
    if len(facts) > 1:
        text += f", and {len(facts) - 1} more note(s)"
    return [E(cause, True, strength if sure else LOWER[strength], "notes", text, [f.note_id for f in facts])]


def work_orders(case, equipment=None, words=(), well=True, lead_days=2):
    wo = case.work_orders
    if wo.empty:
        return wo
    since = case.intake.loss_start - timedelta(days=lead_days * case.extra.get("lead_scale", 1))
    m = (wo["wo_type"] == "corrective") & (pd.to_datetime(wo["opened_date"]).dt.date >= since)
    if equipment:
        m &= wo["equipment"].isin(equipment if isinstance(equipment, (list, tuple)) else [equipment])
    if words:
        m &= wo["description"].str.upper().str.contains("|".join(words))
    m &= (wo["well_id"] == case.intake.well_id) if well else wo["facility_id"].isin(case.context.facility_ids)
    return wo[m]


def wo_evidence(cause, wo, strength, says):
    if wo.empty:
        return []
    r = wo.iloc[0]
    closed = r.get("closed_date")
    state = (f"closed {pd.Timestamp(closed):%m/%d/%Y}" if closed is not None and not pd.isna(closed)
             else f"still {str(r['status']).replace('_', ' ')} that morning")
    return [E(cause, True, strength, "work_orders",
              f"{says}: work order {r['wo_id']} \"{r['description']}\" opened {pd.Timestamp(r['opened_date']):%m/%d/%Y}, "
              f"{state}", wo["wo_id"].tolist())]


def events(case, types, scope_type, scope_ids, planned=None, words=()):
    ev = case.events
    if ev.empty:
        return ev
    # Only events around the start of the loss, or in the last two days (still going on).
    # An event in the middle of a long slide did not start it.
    s, e = pd.to_datetime(ev["start_time"]), pd.to_datetime(ev["end_time"])
    def overlaps(lo, hi):
        return (s < pd.Timestamp(hi)) & (e > pd.Timestamp(lo))
    near_start = overlaps(case.intake.loss_start - timedelta(days=1), case.intake.loss_start + timedelta(days=2))
    recent = overlaps(case.store_last_day - timedelta(days=1), case.store_last_day + timedelta(days=2))
    m = ev["event_type"].isin(types) & (ev["scope_type"] == scope_type) & ev["scope_id"].isin(scope_ids) & (near_start | recent)
    if planned is not None:
        m &= ev["is_planned"] == planned
    if words:
        m &= ev["description"].str.lower().str.contains("|".join(words))
    return ev[m]


def hours(ev_row) -> float:
    return (pd.Timestamp(ev_row["end_time"]) - pd.Timestamp(ev_row["start_time"])).total_seconds() / 3600


def shared(case, gtype):
    g = case.scoping.shared_group
    return g if g is not None and g.group_type == gtype and g.shared else None


def neighbour_text(g):
    wells = ", ".join(g.dropped_well_ids[:8]) + (" and others" if len(g.dropped_well_ids) > 8 else "")
    return f"{g.why} Wells that dropped: {wells}."


def group(case, gtype):
    return next((g for g in case.scoping.groups if g.group_type == gtype), None)


def stopped(case) -> bool:
    """Down now: almost no output on one of the last 3 days, or most of the last day lost."""
    f = case.f
    return f["zero_days_recent"] >= 1 or f["uptime_lost_last_day"] >= 12


def stop_evidence(cause, case, strength="moderate"):
    f = case.f
    if not stopped(case):
        return []
    return [E(cause, True, strength, "uptime",
              f"{case.intake.well_id} stopped: {f['uptime_lost_hours']:.0f} hours lost in the window and "
              f"{f['zero_days']} day(s) with almost no output", case.intake.record_ids[-1:])]


def gradual_slide(case):
    f = case.f
    return f["shape"] == "gradual" and _num(f["slide_per_day"]) > 0.002


def all_phases_similar(case, tol=0.1):
    f = case.f
    drops = [f["oil_drop"], f["gas_drop"], f["water_drop"]]
    drops = [d for d in drops if d is not None]
    return len(drops) >= 2 and max(drops) - min(drops) <= tol and min(drops) > 0.02


def last_rec(case):
    return case.intake.record_ids[-1:]


def on_purpose_against(cause, case):
    """A well shut in on purpose (for a frac, by the engineer) has not failed."""
    p = shut_in_on_purpose(case)
    if not p:
        return []
    return [E(cause, False, "strong", "notes", f"The crew shut the well in on purpose: \"{p[0].detail}\" ({p[0].note_id})",
              [x.note_id for x in p])]


# ---- Group 1: problems inside one well --------------------------------------------------------

def esp_failure(case):
    c, f, out = "esp_failure", case.f, []
    out += stop_evidence(c, case)
    if stopped(case) and _num(f["lift_ratio"], 1) < 0.4:
        out.append(E(c, True, "weak", "pressure", f"Tubing fell to near line pressure (lift {f['lift_ratio']:.0%} of "
                                                  f"normal), so nothing is being lifted", last_rec(case)))
    if stopped(case) and _num(f["casing_change"]) > 5:
        out.append(E(c, True, "weak", "pressure", f"Casing rose {f['casing_change']:.0f} psi as fluid builds up behind a stopped pump", last_rec(case)))
    out += note_evidence(c, target_notes(case, {"would_not_restart"}), "strong", "Crew could not restart it")
    out += note_evidence(c, target_notes(case, set(), lead_days=7, words=("overload", " ol", "esp"), need_words=True),
                         "moderate", "The ESP was tripping before the loss")
    out += wo_evidence(c, work_orders(case, "ESP", ("FAIL", "PULL", "RESTART")), "strong", "Pump job opened")
    if not stopped(case) and _num(f["gap_now"]) < 0.5:
        out.append(E(c, False, "moderate", "uptime", f"{case.intake.well_id} is still running most hours, so the pump has not stopped", last_rec(case)))
    return out + on_purpose_against(c, case)


def rod_pump_failure(case):
    c, f, out = "rod_pump_failure", case.f, []
    out += stop_evidence(c, case)
    out += note_evidence(c, target_notes(case, {"waiting_on_rig", "would_not_restart"}, words=("rod", "no fluid", "rig")),
                         "strong", "Crew reports the pump is not lifting")
    out += note_evidence(c, target_notes(case, {"low_rate"}, words=("pumping off", "low fluid")),
                         "moderate", "Crew reports low fluid")
    out += wo_evidence(c, work_orders(case, "rod pump", ("ROD", "FLUID", "RIG")), "strong", "Rig job opened")
    if not stopped(case) and _num(f["oil_drop"]) > 0.08 and _num(f["water_drop"]) > 0.05 \
            and _num(f["casing_change_pct"]) > 0.03:
        out.append(E(c, True, "strong" if _num(f["casing_change_pct"]) >= 0.08 else "moderate", "pressure", f"Oil and water are both falling while casing pressure rises "
                                                      f"{f['casing_change_pct']:.0%}: fluid is building up that the pump no longer lifts", last_rec(case)))
    return out + on_purpose_against(c, case)


def gas_lift_problem(case):
    c, f, out = "gas_lift_problem", case.f, []
    if _num(f["casing_change_pct"]) < -0.12:
        out.append(E(c, True, "strong", "pressure", f"Casing pressure fell {-f['casing_change_pct']:.0%}: less lift gas is "
                                                    f"going into the well", last_rec(case)))
    if _num(f["liquid_drop"]) > 0.2 and not stopped(case):
        out.append(E(c, True, "moderate", "production", f"Liquid is down {f['liquid_drop']:.0%} while the well keeps running", last_rec(case)))
    out += note_evidence(c, target_notes(case, {"gas_change", "pressure_low", "other", "low_rate", "trip_or_alarm"},
                                         words=("inj", "lift gas", "erratic")), "moderate", "Crew noticed lift trouble")
    out += wo_evidence(c, work_orders(case, "gas lift"), "strong", "Gas lift job opened")
    if _num(f["casing_change_pct"]) > -0.03 and not work_orders(case, "gas lift").shape[0]:
        out.append(E(c, False, "moderate", "pressure", "Casing (injection) pressure is steady, so lift gas is still going in", last_rec(case)))
    return out


def liquid_loading(case):
    c, f, out = "liquid_loading", case.f, []
    if gradual_slide(case) and _num(f["gas_drop"]) > 0.08:
        out.append(E(c, True, "moderate", "production", f"Gas is sliding, down {f['gas_drop']:.0%}", last_rec(case)))
    if _num(f["casing_change"]) > 20 and not stopped(case):
        out.append(E(c, True, "strong", "pressure", f"Casing pressure is climbing ({f['casing_change']:+.0f} psi) while gas falls: "
                                                    f"liquid is collecting in the well", last_rec(case)))
    if _num(f["erratic_ratio"]) > 1.8:
        out.append(E(c, True, "moderate", "production", f"Daily gas has become erratic ({f['erratic_ratio']:.1f} times its normal swings)", last_rec(case)))
    out += note_evidence(c, target_notes(case, {"gas_change", "other", "low_rate"}, words=("heading", "blew down", "blow down", "unload", "swab")),
                         "moderate", "Crew saw the well heading or blew it down")
    if _num(f["casing_change"]) < 5 and gradual_slide(case):
        out.append(E(c, False, "moderate", "pressure", "Casing pressure is not rising, which loading would cause", last_rec(case)))
    return out


def water_breakthrough(case):
    c, f, out = "water_breakthrough", case.f, []
    wc = _num(f["water_cut_change"])
    if wc >= 0.05:
        out.append(E(c, True, "strong", "production", f"Water cut rose {wc * 100:.0f} points "
                                                      f"({_num(f['water_cut_before']):.0%} to {_num(f['water_cut_now']):.0%})", last_rec(case)))
    elif wc >= 0.025:
        out.append(E(c, True, "moderate", "production", f"Water cut rose {wc * 100:.1f} points", last_rec(case)))
    if wc >= 0.025 and abs(_num(f["liquid_drop"])) < 0.08:
        out.append(E(c, True, "moderate", "production", "Total liquid is steady while oil falls: water is replacing oil", last_rec(case)))
    out += note_evidence(c, target_notes(case, {"high_water"}, words=("more wtr", "more water", "tanks filling")),
                         "moderate", "Crew noticed more water")
    if wc < 0.01:
        out.append(E(c, False, "moderate", "production", f"Water cut has not risen ({wc * 100:+.1f} points)", last_rec(case)))
    return out


def scale(case):
    c, f, out = "scale", case.f, []
    rate = _num(f["slide_per_day"])
    if gradual_slide(case) and rate >= 0.009:
        out.append(E(c, True, "moderate", "production", f"A steady slide of about {rate:.1%} of forecast a day, the pace of a "
                                                        f"restriction building", last_rec(case)))
    if gradual_slide(case) and all_phases_similar(case):
        out.append(E(c, True, "weak", "production", "Oil, gas and water are falling together, so it is a flow restriction, "
                                                    "not a change in what the well makes", last_rec(case)))
    if gradual_slide(case) and abs(_num(f["water_cut_change"])) < 0.02 and f["uptime_lost_hours"] < 4:
        out.append(E(c, True, "weak", "uptime", "No change in water cut and no lost hours while the rate falls", last_rec(case)))
    # The scale inhibitor stopped going in shortly before the slide: the well was unprotected.
    chem = work_orders(case, "chemical pump", (), lead_days=10)
    out += wo_evidence(c, chem, "moderate", "The chemical (scale inhibitor) pump was down")
    out += note_evidence(c, target_notes(case, {"chemical_treatment"}, lead_days=10, words=("chem pump", "inhibitor", "scale")),
                         "moderate", "Crew noted the chemical pump")
    if gradual_slide(case) and _num(f["water_cut_now"]) >= 0.4:
        out.append(E(c, True, "weak", "production", f"The well makes a lot of water ({_num(f['water_cut_now']):.0%} water cut), "
                                                    f"which is where scale comes from", last_rec(case)))
    wax = target_notes(case, {"paraffin_or_hot_oil"}, words=("wax", "paraffin", "hot oil"))
    if wax:
        out.append(E(c, False, "moderate", "notes", f"The crew saw wax ({wax[0].note_id}), which points to paraffin instead",
                     [x.note_id for x in wax]))
    if gradual_slide(case) and rate < 0.006:
        out.append(E(c, False, "weak", "production", f"The slide ({rate:.2%} a day) is slower than scale usually builds", last_rec(case)))
    out += casing_rise_against(c, case)
    if gradual_slide(case) and f["water_cut_now"] is not None and f["water_cut_now"] < 0.4:
        out.append(E(c, False, "weak", "production", f"Little water ({f['water_cut_now']:.0%} water cut) to lay down scale", last_rec(case)))
    return out


def casing_rise_against(cause, case):
    """On a pumped well, casing pressure climbing while the rate falls means fluid is
    building up in the well: the pump is not keeping up, not a restriction in the pipe."""
    f = case.f
    if case.intake.lift_type in ("rod_pump", "esp") and _num(f["casing_change_pct"]) >= 0.08 and not stopped(case):
        return [E(cause, False, "strong", "pressure", f"Casing pressure rose {f['casing_change_pct']:.0%} as the rate fell: fluid is "
                                                      f"building up, which points at the pump, not a restriction", last_rec(case))]
    return []


def paraffin(case):
    c, f, out = "paraffin", case.f, []
    out += note_evidence(c, target_notes(case, {"paraffin_or_hot_oil"}, lead_days=14, words=("wax", "paraffin", "hot oil")),
                         "strong", "Crew saw wax")
    if gradual_slide(case) and all_phases_similar(case):
        out.append(E(c, True, "weak", "production", "All phases falling together, as a building restriction does", last_rec(case)))
    if gradual_slide(case) and _num(f["slide_per_day"]) >= 0.008:
        out.append(E(c, True, "weak", "production", f"A steady slide of about {_num(f['slide_per_day']):.1%} a day", last_rec(case)))
    if gradual_slide(case) and case.intake.loss_start.month in (11, 12, 1, 2, 3):
        out.append(E(c, True, "weak", "production", f"It started in a cold month ({case.intake.loss_start:%B}), when wax builds fastest"))
    if gradual_slide(case) and f["water_cut_now"] is not None and f["water_cut_now"] < 0.5:
        out.append(E(c, True, "weak", "production", f"An oil-rich well ({f['water_cut_now']:.0%} water cut): wax comes from the oil", last_rec(case)))
    out += casing_rise_against(c, case)
    return out


def sand_plugging(case):
    c, f, out = "sand_plugging", case.f, []
    out += note_evidence(c, target_notes(case, {"sand_or_solids"}, words=("sand",)), "strong", "Crew found sand")
    out += wo_evidence(c, work_orders(case, None, ("SAND",)), "strong", "Cleanout job opened")
    if _num(f["tubing_change"]) > 10 and 0.25 < _num(f["gap_now"]) < 0.75 and not stopped(case):
        out.append(E(c, True, "moderate", "pressure", f"Volume dropped by about half while tubing pressure rose "
                                                      f"{f['tubing_change']:+.0f} psi: something is restricting flow at surface", last_rec(case)))
    return out


def fast_decline(case):
    c, f, out = "fast_decline", case.f, []
    rate = _num(f["slide_per_day"])
    if gradual_slide(case) and 0.002 < rate < 0.009:
        out.append(E(c, True, "moderate", "production", f"A slow, steady slide of {rate:.2%} of forecast a day, with no step", last_rec(case)))
    if gradual_slide(case) and all_phases_similar(case, 0.08) and f["uptime_lost_hours"] < 4:
        out.append(E(c, True, "weak", "production", "All phases easing together and no lost hours", last_rec(case)))
    named = [x for x in case.notes.facts if x.about_target and x.production_day >= case.intake.loss_start - timedelta(days=5)
             and x.observation not in ("routine", "well_test")]
    jobs = work_orders(case, lead_days=10)
    if gradual_slide(case) and not named and jobs.empty:
        out.append(E(c, True, "weak", "notes", "Nothing recorded about the well during the slide: no trips, repairs or remarks"))
    elif gradual_slide(case) and not jobs.empty:
        r = jobs.iloc[0]
        out.append(E(c, False, "moderate", "work_orders", f"Work order {r['wo_id']} (\"{r['description']}\") shows something "
                                                          f"was wrong at the well, so this is not just the rock giving less",
                     jobs["wo_id"].tolist()))
    if rate >= 0.012:
        out.append(E(c, False, "moderate", "production", f"The slide ({rate:.1%} a day) is faster than reservoir decline", last_rec(case)))
    return out


# ---- Group 2: shared problems ---------------------------------------------------------------------

def battery_trip(case):
    c, f, out = "battery_trip", case.f, []
    fac = case.facility
    if not fac.empty:
        tr = fac[(fac["facility_id"] == case.intake.facility_id) & (fac["compressor_status"] == "tripped")
                 & (pd.to_datetime(fac["date"]).dt.date >= case.intake.loss_start - timedelta(days=1))]
        if len(tr):
            out.append(E(c, True, "strong", "facility", f"The {case.intake.facility_id} compressor is logged as tripped on "
                                                        f"{pd.Timestamp(tr.iloc[0]['date']):%m/%d/%Y}", tr["record_id"].tolist()))
    out += note_evidence(c, group_notes(case, {"compressor_down"}, words=("comp ",)), "strong", "Crew reports the compressor down")
    out += wo_evidence(c, work_orders(case, "compressor", well=False), "moderate", "Compressor job opened")
    g = shared(case, "battery")
    if g:
        out.append(E(c, True, "strong", "neighbours", neighbour_text(g)))
    elif out and group(case, "battery") and group(case, "battery").share < 0.3:
        out.append(E(c, False, "moderate", "neighbours", f"Only {group(case, 'battery').share:.0%} of the battery dropped, "
                                                         f"so most wells were not held back"))
    return out


def power_outage(case):
    c, f, out = "power_outage", case.f, []
    ev = events(case, ["power_outage"], "feeder", [case.intake.power_feeder_id])
    long_ev = ev[[hours(r) >= 1 for _, r in ev.iterrows()]] if len(ev) else ev
    if len(long_ev):
        r = long_ev.iloc[0]
        out.append(E(c, True, "strong", "events", f"{r['event_id']}: {r['description']} ({hours(r):.1f} hours, "
                                                  f"{pd.Timestamp(r['start_time']):%m/%d/%Y %H:%M})", long_ev["event_id"].tolist()))
    for _, r in ev.iterrows():
        if hours(r) < 1:
            out.append(E(c, False, "moderate", "events", f"{r['event_id']} lasted only {hours(r) * 60:.0f} minutes, too short to "
                                                         f"explain a loss of this size", [r["event_id"]]))
    g = shared(case, "feeder")
    if g:
        out.append(E(c, True, "strong", "neighbours", neighbour_text(g)))
    elif len(ev) and group(case, "feeder") and group(case, "feeder").share < 0.3:
        out.append(E(c, False, "strong", "neighbours", f"The other electric wells on {case.intake.power_feeder_id} did not drop "
                                                       f"({group(case, 'feeder').share:.0%} did), so the power reached them"))
    out += ended_against(c, case, long_ev)
    out += note_evidence(c, group_notes(case, {"power_outage"}, words=("power",)) +
                         target_notes(case, {"power_outage"}), "moderate", "Crew reports power off")
    if len(long_ev) and f["uptime_lost_hours"] >= 0.5 * hours(long_ev.iloc[0]):
        out.append(E(c, True, "moderate", "uptime", f"{case.intake.well_id} lost {f['uptime_lost_hours']:.0f} hours, enough to "
                                                    f"cover the outage", last_rec(case)))
    return out


def line_constraint(case):
    c, f, out = "line_constraint", case.f, []
    if _num(f["line_change"]) >= 20:
        out.append(E(c, True, "strong", "pressure", f"Line pressure rose {f['line_change']:+.0f} psi on "
                                                    f"{case.intake.gathering_line_id}, holding the wells back", last_rec(case)))
    g = shared(case, "gathering_line")
    if g:
        out.append(E(c, True, "strong", "neighbours", neighbour_text(g)))
    out += note_evidence(c, group_notes(case, {"high_line_pressure"}, words=("line press",)), "moderate", "Crew reports high line pressure")
    out += wo_evidence(c, work_orders(case, None, ("PIG", "DIFF PRESS"), well=False), "moderate", "Line job opened")
    if _num(f["line_change"]) < 5 and (out or case.scoping.scope == "gathering_line"):
        out.append(E(c, False, "moderate", "pressure", f"Line pressure is steady ({_num(f['line_change']):+.0f} psi)", last_rec(case)))
    return out


def hydrates_freeze(case):
    c, f, out = "hydrates_freeze", case.f, []
    ev = events(case, ["weather"], "area", [case.intake.area], words=("freeze", "cold", "temps"))
    if len(ev):
        r = ev.iloc[0]
        out.append(E(c, True, "moderate", "events", f"{r['event_id']}: {r['description']}", ev["event_id"].tolist()))
    out += note_evidence(c, group_notes(case, {"frozen_or_methanol"}) + target_notes(case, {"frozen_or_methanol"}),
                         "moderate", "Crew reports freezing")
    g = shared(case, "area") or shared(case, "field")
    if g:
        out.append(E(c, True, "strong", "neighbours", neighbour_text(g)))
    elif len(ev):
        out.append(E(c, False, "strong", "neighbours", "The freeze is on the calendar, but the other gas wells in the area did "
                                                       "not drop, so it did not reach the wells"))
    out += ended_against(c, case, ev)
    return out


def weather_access(case):
    c, f, out = "weather_access", case.f, []
    ev = events(case, ["weather"], "area", [case.intake.area], words=("storm", "flood", "road", "rain"))
    if len(ev):
        r = ev.iloc[0]
        out.append(E(c, True, "moderate", "events", f"{r['event_id']}: {r['description']}", ev["event_id"].tolist()))
        if not stopped(case):
            out.append(E(c, False, "strong", "uptime", f"{case.intake.well_id} kept running ({f['uptime_lost_hours']:.0f} hours lost), "
                                                       f"so the weather did not keep the crew from it", last_rec(case)))
    out += ended_against(c, case, ev)
    # Only clear wording: "rouds done" (rounds) or "roads graded" must not count.
    out += note_evidence(c, group_notes(case, {"roads_or_weather"}, words=CLOSED_ROADS, need_words=True),
                         "moderate", "Crew reports roads closed")
    g = shared(case, "area")
    if g and stopped(case):
        out.append(E(c, True, "strong", "neighbours", neighbour_text(g)))
    return out


def curtailment(case):
    c, f, out = "curtailment", case.f, []
    ev = events(case, ["curtailment"], "field", [case.intake.field_id])
    if len(ev):
        r = ev.iloc[0]
        out.append(E(c, True, "strong", "events", f"{r['event_id']}: {r['description']}", ev["event_id"].tolist()))
    g = shared(case, "field")
    if g:
        out.append(E(c, True, "strong", "neighbours", neighbour_text(g)))
    elif len(ev):
        out.append(E(c, False, "moderate", "neighbours", "A cutback is on the calendar but the field's wells did not drop together"))
    out += ended_against(c, case, ev)
    out += note_evidence(c, group_notes(case, {"sales_cutback"}, words=("pipeline", "less gas", "choked back gas")),
                         "moderate", "Crew reports the buyer cutting back")
    return out


# ---- Group 3: planned work ------------------------------------------------------------------------

def planned_shutdown(case):
    c, f, out = "planned_shutdown", case.f, []
    ev = events(case, ["planned_shutdown"], "facility", [case.intake.facility_id], planned=True)
    if len(ev):
        r = ev.iloc[0]
        out.append(E(c, True, "moderate", "events", f"{r['event_id']}: {r['description']} on "
                                                    f"{pd.Timestamp(r['start_time']):%m/%d/%Y %H:%M}", ev["event_id"].tolist()))
    out += note_evidence(c, group_notes(case, {"planned_shut_in"}, words=("loto", "planned")), "strong", "Crew shut the battery in for planned work")
    g = shared(case, "battery")
    if g and stopped(case):
        out.append(E(c, True, "strong", "neighbours", neighbour_text(g)))
    if len(ev) and not g and not stopped(case):
        out.append(E(c, False, "strong", "neighbours", "The shutdown is on the calendar, but the battery's wells kept producing, "
                                                       "so it did not happen (likely postponed)"))
    out += ended_against(c, case, ev)
    return out


def choke_change(case):
    c, f, out = "choke_change", case.f, []
    cuts = [x for x in case.intake.choke_changes if x.to_64ths < x.from_64ths and x.date >= case.intake.loss_start - timedelta(days=1)]
    if cuts:
        x = cuts[0]
        # Flow through a choke goes roughly with the square root of its size, so a cut
        # from 24 to 13 alone would take about 26% off. How much of today's gap is that?
        expected = 1 - (x.to_64ths / x.from_64ths) ** 0.5
        share = expected / max(_num(f["gap_now"]), 0.01)
        strength = "strong" if share >= 0.5 else "moderate" if share >= 0.2 else "weak"
        out.append(E(c, True, strength, "production", f"Choke cut from {x.from_64ths}/64 to {x.to_64ths}/64 on {x.date:%m/%d/%Y}, "
                                                      f"enough for about {expected:.0%} less flow ({min(share, 1):.0%} of today's gap)",
                     [x.record_id]))
        if _num(f["tubing_change"]) > 0:
            out.append(E(c, True, "weak", "pressure", f"Tubing pressure rose {f['tubing_change']:+.0f} psi behind the smaller choke", last_rec(case)))
    out += note_evidence(c, target_notes(case, {"choke_change"}), "moderate", "Crew changed the choke")
    if not cuts and not target_notes(case, {"choke_change"}):
        out.append(E(c, False, "moderate", "production", "No choke change was recorded"))
    return out


def offset_frac_shutin(case):
    c, f, out = "offset_frac_shutin", case.f, []
    out += note_evidence(c, target_notes(case, set(), words=("frac",), need_words=True),
                         "strong", "Crew shut the well in for an offset frac")
    if out:
        out += stop_evidence(c, case, "moderate")
    return out


# ---- Group 4: no real loss --------------------------------------------------------------------------

def _from_reality(case, cause, mapping):
    out = []
    for fnd in case.reality.findings:
        if fnd.kind in mapping:
            source, strength = mapping[fnd.kind]
            out.append(E(cause, True, strength or fnd.strength, source, fnd.says, fnd.record_ids))
    return out


def stale_forecast(case):
    c = "stale_forecast"
    out = _from_reality(case, c, {"stale_forecast": ("forecast", None), "forecast_high_before_loss": ("tests", None),
                                  "forecast_drift": ("forecast", None)})
    info = case.reality.forecast
    if info and info.age_days < 180 and info.method != "type_curve":
        out.append(E(c, False, "moderate", "forecast", f"The forecast is recent ({info.version}, {info.age_days} days old) and "
                                                        f"fitted to this well"))
    return out


def allocation_error(case):
    c = "allocation_error"
    out = _from_reality(case, c, {"unreported_downtime": ("allocation", None), "battery_wide_dip": ("neighbours", None),
                                  "test_contradicts_reported": ("tests", None)})
    if not any(x.supports and x.strength == "strong" for x in out):
        out.append(E(c, False, "moderate", "allocation", "No neighbour at the battery shows hidden downtime, and no test "
                                                         "disagrees with the allocated volume"))
    return out


def meter_fault(case):
    c, f = "meter_fault", case.f
    out = _from_reality(case, c, {"meter_fault": ("production", None), "test_contradicts_reported": ("tests", "moderate")})
    if any(x.kind == "meter_fault" for x in case.reality.findings) and f["uptime_lost_hours"] < 2:
        out.append(E(c, True, "moderate", "uptime", f"{case.intake.well_id} reported running all its hours while it "
                                                    f"measured nothing", last_rec(case)))
    out += note_evidence(c, target_notes(case, set(), words=("meter",), need_words=True), "strong",
                         "Crew reports the meter")
    out += wo_evidence(c, work_orders(case, "meter", ("ZERO", "REPAIR")), "strong", "Meter job opened")
    if f["zero_days"] and _num(f["lift_ratio"], 1) < 0.4:
        out.append(E(c, False, "moderate", "pressure", "Tubing pressure fell with the volume, so the well really stopped", last_rec(case)))
    return out


RULES = {fn.__name__: fn for fn in [
    esp_failure, rod_pump_failure, gas_lift_problem, liquid_loading, water_breakthrough, scale, paraffin,
    sand_plugging, fast_decline, battery_trip, power_outage, line_constraint, hydrates_freeze, weather_access,
    curtailment, planned_shutdown, choke_change, offset_frac_shutin, stale_forecast, allocation_error, meter_fault]}


def common_checks(case, cand: Candidate) -> list[Evidence]:
    """The quick fits from stage 6, as weak evidence against when they do not fit."""
    out = []
    if cand.shape_fits is False:
        out.append(E(cand.cause_id, False, "weak", "production",
                     f"{cand.name} is usually {'sudden' if case.intake.shape == 'gradual' else 'gradual'}, but this loss is {case.intake.shape}"))
    if cand.scope_fits is False and cand.group != "no_real_loss":
        from catalog import load_catalog
        reach = load_catalog()[cand.cause_id].scope.replace("_", " ")
        text = (f"{cand.name} is a one-well problem, but the whole {case.scoping.scope.replace('_', ' ')} dropped"
                if reach == "well" else f"{cand.name} usually hits a whole {reach}, but no such group dropped with this well")
        out.append(E(cand.cause_id, False, "weak", "neighbours", text))
    return out


def ended_against(cause, case, ev):
    """An event that ended days ago cannot explain a loss that is still going today."""
    if ev is None or ev.empty:
        return []
    last_end = pd.to_datetime(ev["end_time"]).max()
    if last_end.date() < case.store_last_day - timedelta(days=1) and _num(case.f["gap_now"]) > 0.05:
        return [E(cause, False, "moderate", "events", f"{', '.join(ev['event_id'])} ended {last_end:%m/%d/%Y %H:%M}, "
                                                      f"but the well is still short today", ev["event_id"].tolist())]
    return []
