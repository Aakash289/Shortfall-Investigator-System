"""Stage 5: note reading (LLM, Haiku). Turn messy shift notes into checked facts.

Plain words:
  1. Take the notes from the evidence pack, oldest first, in batches of 20.
  2. Give Claude (Haiku, with the production engineer persona in prompts/note_reader.md)
     the notes and a roster of the wells on those batteries, with the names crews use for
     them ("112", "12-1H", "CC 12-1"). Claude fills in a form: one fact per observation.
  3. The code then checks every fact, because an LLM can slip:
       - the note ID must be one we sent, otherwise the fact is dropped;
       - every well ID must be on the roster, otherwise it is removed;
       - one of the well's names must actually appear in the note text; if not, the
         match is downgraded to "unsure" and the reason is written in `checks`;
       - if the crew's name fits more than one well at that battery (two pads both called
         "16-4H"), the other wells are listed in `also_could_be` and the match is "unsure".
         The fact then also counts, more weakly, for the well under investigation.
  4. Coverage: any well a note names that no fact covers is listed in `missed_mentions`,
     so a remark the model skipped shows up in the trace instead of vanishing.
  5. The code adds what it can work out for certain: the timestamp, the production day
     (a note before 7:00 AM is about the day before) and whether the fact is about the
     well under investigation.

The facts are observations only ("tripped on overload", "won't restart"), never causes.
Turning observations into causes is stages 6 to 9.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

import pandas as pd

from investigator.config import load_config
from investigator.db import DataStore
from investigator.llm.client import LLMClient
from investigator.llm.prompts import load_prompt
from investigator.models import ContextPack, Intake, NoteReading, NoteReadingResult, ReadFact

BATCH = 20                 # notes per call: small enough that the answer never runs long


def well_aliases(well_id: str, well_name: str) -> list[str]:
    """The names a crew might write: "112", "12-1H", "12-1", "CC 12-1"."""
    lease, number = well_name.rsplit(" ", 1)
    initials = "".join(p[0] for p in lease.split()).upper()
    short = number.rstrip("H")
    return [str(int(well_id.split("-")[1])), number, short, f"{initials} {short}"]


def _mentions(text: str, aliases: list[str]) -> bool:
    t = text.lower()
    return any(re.search(rf"(?<![\w-]){re.escape(a.lower())}(?![\w])", t) for a in aliases)


def production_day(ts: datetime):
    return (ts - timedelta(days=1)).date() if ts.hour < 7 else ts.date()


def run_note_reading(store: DataStore, intake: Intake, context: ContextPack, client: LLMClient | None = None,
                     config: dict | None = None) -> NoteReadingResult:
    cfg = config or load_config()
    client = client or LLMClient(cfg)
    prompt = load_prompt("note_reader")
    model = cfg["llm"]["note_model"]

    wells = store.wells()
    roster_df = wells[wells["facility_id"].isin(context.facility_ids)]
    aliases = {r.well_id: well_aliases(r.well_id, r.well_name) for r in roster_df.itertuples()}
    notes = sorted(context.notes, key=lambda n: (n["timestamp"], n["note_id"]))
    by_id = {n["note_id"]: n for n in notes}

    facts: list[ReadFact] = []
    dropped: list[str] = []
    for i in range(0, len(notes), BATCH):
        batch = notes[i:i + BATCH]
        bats = sorted({n["facility_id"] for n in batch})
        roster = "\n".join(f"{w} | {roster_df.set_index('well_id').at[w, 'well_name']} | crews write: "
                           f"{', '.join(repr(a) for a in aliases[w])}"
                           for w in roster_df.loc[roster_df["facility_id"].isin(bats), "well_id"])
        lines = "\n".join(f"{n['note_id']} | {pd.Timestamp(n['timestamp']):%m/%d/%Y %H:%M} | {n['crew']} | "
                          f"{n['facility_id']} | {n['text']}" for n in batch)
        user = prompt.user(batteries=", ".join(bats),
                           start=f"{pd.Timestamp(batch[0]['timestamp']):%m/%d/%Y}",
                           end=f"{pd.Timestamp(batch[-1]['timestamp']):%m/%d/%Y}",
                           roster=roster, notes=lines)
        answer, _ = client.structured(model=model, system=prompt.system, user=user, schema=NoteReading,
                                      prompt_id=prompt.id, prompt_version=prompt.version)
        sent = {n["note_id"] for n in batch}
        for f in answer.facts:
            if f.note_id not in sent:
                dropped.append(f"{f.note_id}: not one of the notes sent, fact dropped ({f.detail})")
                continue
            note = by_id[f.note_id]
            checks = []
            ids = []
            for w in f.well_ids:
                if w not in aliases:
                    checks.append(f"{w} is not on the roster, removed")
                else:
                    ids.append(w)
            match = f.well_match
            for w in ids:
                if not _mentions(note["text"], aliases[w]):
                    checks.append(f"none of {w}'s names appear in the note text")
                    match = "unsure"
            if f.well_ids and not ids:
                match = "unsure"
            # The crew's name may fit several wells: two pads on one battery can both be "16-4H".
            others = sorted(w for w, al in aliases.items() if w not in ids and _mentions(note["text"], al)
                            and roster_df.set_index("well_id").at[w, "facility_id"] == note["facility_id"])
            if ids and others:
                checks.append(f"the crew's name also fits {', '.join(others)}")
                match = "unsure"
            ts = pd.Timestamp(note["timestamp"]).to_pydatetime()
            facts.append(ReadFact(**{**f.model_dump(), "well_ids": ids, "well_match": match},
                                  timestamp=f"{ts:%m/%d/%Y %H:%M}", production_day=production_day(ts),
                                  about_target=intake.well_id in ids or (bool(ids) and intake.well_id in others),
                                  also_could_be=others if ids else [], checks=checks))

    facts.sort(key=lambda x: (datetime.strptime(x.timestamp, "%m/%d/%Y %H:%M"), x.note_id))

    # Coverage check: a well the note names that no fact covers may be a missed remark.
    covered = {(f.note_id, w) for f in facts for w in f.well_ids + f.also_could_be}
    missed = []
    for n in notes:
        for w, al in aliases.items():
            if roster_df.set_index("well_id").at[w, "facility_id"] != n["facility_id"]:
                continue
            if _mentions(n["text"], al) and (n["note_id"], w) not in covered:
                missed.append(f"{n['note_id']} names {w} (\"{n['text'][:70]}\") but no fact covers it")
    calls = [c.__dict__ for c in client.calls if c.prompt_id == prompt.id]
    return NoteReadingResult(facts=facts, notes_read=len(notes), notes_with_facts=len({f.note_id for f in facts}),
                             dropped=dropped, missed_mentions=missed, calls=calls)
