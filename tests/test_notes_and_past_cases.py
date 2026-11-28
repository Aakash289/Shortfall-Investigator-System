"""Tests for the shift note generator and the past cases."""

import re
from datetime import date

import numpy as np
import pytest

from catalog import load_catalog
from datagen.notes import NoteWriter, background_notes, load_phrase_bank, number_notes
from datagen.past_cases import build_past_cases
from datagen.production import draw_well_params, simulate_true_production
from datagen.records import (
    apply_background_events, background_events, background_work_orders, schedule_well_tests,
)
from datagen.world import build_world

START, DAYS, SEED = date(2026, 1, 1), 180, 42


@pytest.fixture(scope="module")
def wells():
    return build_world(7)


@pytest.fixture(scope="module")
def notes(wells):
    params = draw_well_params(wells, SEED)
    frame, changes = simulate_true_production(wells, params, START, DAYS, SEED)
    events = background_events(wells, START, DAYS, SEED)
    frame = apply_background_events(frame, wells, events)
    sched = schedule_well_tests(wells, START, DAYS, SEED)
    jobs = background_work_orders(wells, START, DAYS, SEED)
    return background_notes(wells, frame, changes, events, sched, jobs, START, DAYS, SEED)


def test_about_3000_notes(notes):
    assert 2700 < len(notes) < 3300


def test_crews_hand_over_around_6am_and_6pm(notes):
    hours = notes["timestamp"].dt.hour
    assert hours.isin([5, 6, 17, 18]).all()
    assert set(notes["crew"]) == {"day", "night"}


def test_notes_use_field_shorthand(notes):
    text = " ".join(notes["text"])
    for word in ["wtr", "SWD", "reset"]:
        assert word in text


def test_notes_never_name_a_cause(notes):
    ids = "|".join(load_catalog().keys())
    assert not notes["text"].str.contains(ids).any()
    assert not notes["text"].str.contains("cause", case=False).any()


def test_some_notes_have_typos(notes):
    bank_words = set(re.findall(r"[a-z]{4,}", str(load_phrase_bank()["situations"])))
    note_words = re.findall(r"[a-z]{4,}", " ".join(notes["text"]))
    unknown = [w for w in note_words if w not in bank_words]
    share = len(unknown) / len(note_words)
    assert 0.01 < share < 0.10


def test_writer_names_wells_three_ways(wells):
    writer = NoteWriter(wells, np.random.default_rng(1))
    writer.bank = {**writer.bank, "wrong_well_rate": 0.0}
    names = {writer.well_ref("W-112") for _ in range(60)}
    assert names == {"112", "12-1H", "CC 12-1"}


def test_wrong_well_numbers_never_match_the_real_one(wells):
    writer = NoteWriter(wells, np.random.default_rng(2))
    for _ in range(50):
        assert writer._wrong_ref("W-112") != "112"


def test_note_ids_are_in_time_order(notes):
    numbered = number_notes(notes)
    assert numbered["note_id"].is_unique
    assert numbered["timestamp"].is_monotonic_increasing


def test_past_cases(wells):
    cases = build_past_cases(wells, SEED)
    catalog = load_catalog()
    assert len(cases) == 150
    assert set(cases["confirmed_cause_id"]) == set(catalog)
    # Every case sits on a well where its cause is physically possible.
    for _, c in cases.iterrows():
        assert catalog[c["confirmed_cause_id"]].can_affect(c["well_type"], c["lift_type"])
    # All before the 180-day window, so none overlaps a test scenario.
    assert cases["date"].max() < START
    assert cases["date"].min() >= date(2024, 1, 1)
    # Common causes appear more often than rare ones.
    counts = cases["confirmed_cause_id"].value_counts()
    assert counts["rod_pump_failure"] > counts["weather_access"]
