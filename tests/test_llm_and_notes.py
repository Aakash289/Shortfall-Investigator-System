"""The Claude client, the prompt files and stage 5 note reading.

These tests never call the real API: a stand-in "transport" plays Claude's part, so they
run offline and free. One live test at the bottom calls the real model; it runs only when
you ask for it:  $env:RUN_LIVE="1"; python -m pytest tests/test_llm_and_notes.py -k live
"""

import json
import os
import re
from datetime import date

import pytest
from pydantic import BaseModel

from investigator.config import ROOT, load_config
from investigator.context import run_context
from investigator.db import DataStore
from investigator.intake import run_intake
from investigator.llm.client import LLMClient, LLMError, inline_schema
from investigator.llm.prompts import load_prompt
from investigator.models import NoteReading
from investigator.note_reading import production_day, run_note_reading, well_aliases
from investigator.reality_check import run_reality_check
from investigator.scoping import run_scoping

CFG = load_config()
DB = ROOT / CFG["data"]["practice_db"]


class Answer(BaseModel):
    word: str
    count: int


def fake(answers):
    """A stand-in for Claude that hands back the given answers in order and records each call."""
    sent = []

    def send(**kw):
        sent.append(kw)
        a = answers[min(len(sent) - 1, len(answers) - 1)]
        return {"input": a, "input_tokens": 10, "output_tokens": 5}
    send.sent = sent
    return send


# ---- the client -----------------------------------------------------------------------

def test_structured_answer_is_validated_and_cached(tmp_path):
    t = fake([{"word": "hi", "count": 2}])
    c = LLMClient(CFG, transport=t, cache_dir=tmp_path)
    a, info = c.structured(model="m", system="s", user="u", schema=Answer, prompt_id="p", prompt_version="1")
    assert a.count == 2 and not info.from_cache and len(t.sent) == 1
    # Same question again: answered from the cache, Claude is not called.
    a2, info2 = c.structured(model="m", system="s", user="u", schema=Answer, prompt_id="p", prompt_version="1")
    assert a2 == a and info2.from_cache and len(t.sent) == 1


def test_call_settings_are_fixed(tmp_path):
    t = fake([{"word": "hi", "count": 2}])
    LLMClient(CFG, transport=t, cache_dir=tmp_path).structured(
        model="m", system="s", user="u", schema=Answer, prompt_id="p", prompt_version="1")
    kw = t.sent[0]
    assert "temperature" not in kw                      # current SDKs reject it
    assert kw["model"] == "m" and kw["form"]["type"] == "object"      # the form to fill in == {"type": "tool", "name": "record_answer"}   # must fill in the form


def test_new_prompt_version_means_new_cache_entry(tmp_path):
    t = fake([{"word": "a", "count": 1}])
    c = LLMClient(CFG, transport=t, cache_dir=tmp_path)
    c.structured(model="m", system="s", user="u", schema=Answer, prompt_id="p", prompt_version="1")
    c.structured(model="m", system="s", user="u", schema=Answer, prompt_id="p", prompt_version="2")
    assert len(t.sent) == 2


def test_bad_answer_gets_one_retry(tmp_path):
    t = fake([{"word": "a"}, {"word": "a", "count": 3}])          # first answer misses a field
    a, info = LLMClient(CFG, transport=t, cache_dir=tmp_path).structured(
        model="m", system="s", user="u", schema=Answer, prompt_id="p", prompt_version="1")
    assert a.count == 3 and info.attempts == 2 and info.errors
    assert "did not fit the form" in t.sent[1]["messages"][-1]["content"]


def test_two_bad_answers_raise(tmp_path):
    t = fake([{"word": "a"}])
    with pytest.raises(LLMError):
        LLMClient(CFG, transport=t, cache_dir=tmp_path).structured(
            model="m", system="s", user="u", schema=Answer, prompt_id="p", prompt_version="1")
    assert not list(tmp_path.iterdir())                            # a failure is never cached


def test_missing_key_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setattr("investigator.llm.client.ROOT", tmp_path)    # no .env to load
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        LLMClient(CFG, cache_dir=tmp_path).structured(
            model="m", system="s", user="u", schema=Answer, prompt_id="p", prompt_version="1")


def test_form_has_no_references():
    form = inline_schema(NoteReading.model_json_schema())
    assert "$ref" not in json.dumps(form) and "$defs" not in form


# ---- prompts ----------------------------------------------------------------------------

def test_note_reader_prompt_loads():
    p = load_prompt("note_reader")
    assert p.version and "production engineer" in p.system and "Never diagnose" in p.system
    text = p.user(batteries="CTB-04", start="03/01/2026", end="03/14/2026", roster="R", notes="N")
    assert "CTB-04" in text and "$" not in text


# ---- stage 5 with a stand-in reader ---------------------------------------------------------

def rule_reader(extra=None):
    """Stands in for Haiku: one fact per note, wells matched by name. Plus optional bad facts."""
    def send(**kw):
        user = kw["messages"][0]["content"]
        roster = dict(re.findall(r"^(W-\d+) \| .*? \| crews write: (.*)$", user, re.M))
        facts = []
        for nid, text in re.findall(r"^(N-\d+) \| .*? \| .*? \| .*? \| (.*)$", user, re.M):
            ids = [w for w, al in roster.items()
                   if any(re.search(rf"(?<![\w-]){re.escape(a.strip(chr(39)))}(?!\w)", text)
                          for a in al.split(", "))]
            obs = "would_not_restart" if "wont restart" in text else "restarted" if "back on" in text else "routine"
            facts.append({"note_id": nid, "well_ids": ids[:1], "subject": "well" if ids else "battery",
                          "observation": obs, "detail": text[:60], "status_after": "unknown",
                          "well_match": "certain"})
        return {"input": {"facts": facts + (extra or [])}, "input_tokens": 100, "output_tokens": 50}
    return send


@pytest.fixture(scope="module")
def w112():
    if not DB.exists():
        pytest.skip("run python -m datagen.generate first")
    st = DataStore(DB, as_of=date(2026, 3, 15))
    i = run_intake(st, "W-112")
    r = run_reality_check(st, i)
    s = run_scoping(st, i, r)
    return st, i, run_context(st, i, s)


def test_note_facts_for_w112(w112, tmp_path):
    st, i, c = w112
    out = run_note_reading(st, i, c, LLMClient(CFG, transport=rule_reader(), cache_dir=tmp_path))
    assert out.notes_read == len(c.notes)
    by_note = {f.note_id: f for f in out.facts}
    assert by_note["N-2231"].about_target and by_note["N-2231"].observation == "would_not_restart"
    # N-2240 was written at 06:05 on 03/15, so it describes production day 03/14.
    assert by_note["N-2240"].production_day == date(2026, 3, 14)
    assert by_note["N-2240"].timestamp == "03/15/2026 06:05"


def test_code_checks_catch_llm_slips(w112, tmp_path):
    st, i, c = w112
    bad = [
        {"note_id": "N-9999", "well_ids": ["W-112"], "subject": "well", "observation": "stopped",
         "detail": "made up", "status_after": "down", "well_match": "certain"},
        {"note_id": "N-2231", "well_ids": ["W-999"], "subject": "well", "observation": "stopped",
         "detail": "wrong well", "status_after": "down", "well_match": "certain"},
        {"note_id": "N-2231", "well_ids": ["W-101"], "subject": "well", "observation": "stopped",
         "detail": "well not named in the note", "status_after": "down", "well_match": "certain"},
    ]
    out = run_note_reading(st, i, c, LLMClient(CFG, transport=rule_reader(bad), cache_dir=tmp_path))
    assert any("N-9999" in d for d in out.dropped)
    gone = [f for f in out.facts if f.detail == "wrong well"][0]
    assert gone.well_ids == [] and gone.well_match == "unsure"
    doubt = [f for f in out.facts if f.detail == "well not named in the note"][0]
    assert doubt.well_match == "unsure" and doubt.checks


def test_aliases_and_production_day():
    assert well_aliases("W-112", "Cedar Creek 12-1H") == ["112", "12-1H", "12-1", "CC 12-1"]
    from datetime import datetime
    assert production_day(datetime(2026, 3, 15, 6, 59)) == date(2026, 3, 14)
    assert production_day(datetime(2026, 3, 15, 7, 0)) == date(2026, 3, 15)


# ---- live (only when asked) -----------------------------------------------------------------

@pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="set RUN_LIVE=1 to call the real model")
def test_live_note_reading_w112(w112):
    st, i, c = w112
    out = run_note_reading(st, i, c, LLMClient(CFG))
    target = [f for f in out.facts if f.about_target]
    assert any(f.note_id == "N-2231" for f in target)
    assert any(f.note_id == "N-2240" for f in target)
    assert not out.dropped


# ---- the three ways of asking for a form ------------------------------------------------------

def test_falls_back_when_a_model_refuses_a_way_of_asking(monkeypatch):
    """Current Sonnet refuses a forced tool call. The client must move on to the next way."""
    import anthropic
    import httpx
    from types import SimpleNamespace
    from investigator.llm import client as mod

    def refuse(msg):
        req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        return anthropic.BadRequestError(msg, response=httpx.Response(400, request=req), body=None)

    asked = []

    class FakeMessages:
        def create(self, **kw):
            mode = "output_config" if "output_config" in kw else kw["tool_choice"]["type"]
            asked.append(mode)
            if mode == "output_config":
                raise refuse("output_config: format is not supported for this model")
            if mode == "tool":
                raise refuse('tool_choice: type "tool" and "any" are not supported for this model.')
            block = SimpleNamespace(type="tool_use", input={"word": "ok", "count": 1})
            return SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=1, output_tokens=1),
                                   stop_reason="tool_use")

    monkeypatch.setattr(anthropic, "Anthropic", lambda api_key: SimpleNamespace(messages=FakeMessages()))
    mod._MODE.clear()
    send = mod._anthropic_transport("key")
    out = send(model="claude-test", system="s", messages=[{"role": "user", "content": "u"}],
               form=inline_schema(Answer.model_json_schema()), max_tokens=100)
    assert out["input"] == {"word": "ok", "count": 1} and out["mode"] == "auto_tool"
    assert asked == ["output_config", "tool", "auto"]
    # The next call to the same model goes straight to the way that worked.
    asked.clear()
    send(model="claude-test", system="s", messages=[{"role": "user", "content": "u"}],
         form=inline_schema(Answer.model_json_schema()), max_tokens=100)
    assert asked == ["auto"]


def test_other_api_errors_are_not_hidden(monkeypatch):
    import anthropic
    import httpx
    from types import SimpleNamespace
    from investigator.llm import client as mod

    class FakeMessages:
        def create(self, **kw):
            req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
            raise anthropic.BadRequestError("messages: too long", response=httpx.Response(400, request=req), body=None)

    monkeypatch.setattr(anthropic, "Anthropic", lambda api_key: SimpleNamespace(messages=FakeMessages()))
    mod._MODE.clear()
    with pytest.raises(anthropic.BadRequestError):
        mod._anthropic_transport("key")(model="m2", system="s", messages=[], form={"type": "object"}, max_tokens=10)


def test_unreadable_answer_moves_to_the_next_way(monkeypatch):
    """Haiku accepted structured-output mode but sent back nothing readable: try the next way."""
    import anthropic
    from types import SimpleNamespace
    from investigator.llm import client as mod
    asked = []

    class FakeMessages:
        def create(self, **kw):
            mode = "output_config" if "output_config" in kw else kw["tool_choice"]["type"]
            asked.append(mode)
            usage = SimpleNamespace(input_tokens=1, output_tokens=1)
            if mode == "output_config":
                return SimpleNamespace(content=[SimpleNamespace(type="text", text="Sorry, here are the facts...")],
                                       usage=usage, stop_reason="end_turn")
            block = SimpleNamespace(type="tool_use", input={"word": "ok", "count": 2})
            return SimpleNamespace(content=[block], usage=usage, stop_reason="tool_use")

    monkeypatch.setattr(anthropic, "Anthropic", lambda api_key: SimpleNamespace(messages=FakeMessages()))
    mod._MODE.clear()
    out = mod._anthropic_transport("key")(model="haiku-test", system="s", messages=[{"role": "user", "content": "u"}],
                                          form=inline_schema(Answer.model_json_schema()), max_tokens=100)
    assert out["input"] == {"word": "ok", "count": 2} and asked == ["output_config", "tool"]


def test_json_in_a_code_fence_is_read():
    from investigator.llm.client import _read_json
    assert _read_json('```json\n{"word": "a", "count": 1}\n```') == {"word": "a", "count": 1}
    assert _read_json('Here it is: {"word": "a", "count": 1} done') == {"word": "a", "count": 1}
    assert _read_json("no json here") is None


def test_cut_off_answer_is_retried_with_more_room(tmp_path):
    sent = []

    def send(**kw):
        sent.append(kw["max_tokens"])
        if len(sent) == 1:
            return {"input": None, "stop_reason": "max_tokens"}
        return {"input": {"word": "a", "count": 1}}
    a, info = LLMClient(CFG, transport=send, cache_dir=tmp_path).structured(
        model="m", system="s", user="u", schema=Answer, prompt_id="p", prompt_version="1")
    assert a.count == 1 and sent[1] > sent[0] and "cut off" in info.errors[0]
