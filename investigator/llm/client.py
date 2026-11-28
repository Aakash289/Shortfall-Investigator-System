"""One door for every Claude call in the system.

Plain words: the three LLM stages (note reading, contradictions, brief) all go through
this client, so they all get the same safeguards:

  Structured output   Claude must answer by filling in a form whose fields come from a
                      Pydantic model. Free text is never parsed. The client uses the API's
                      structured-output mode (output_config with a JSON schema). If a model
                      does not accept that, it falls back to a forced tool call, and if the
                      model does not accept that either (current Sonnet models refuse a
                      forced tool), to a tool the model is told to use. Whichever way the
                      answer arrives, it is checked against the same form.
  No sampling knobs   current Claude models and SDKs no longer take a temperature setting,
                      so repeatability comes from the other safeguards here.
  Pinned models       model names come from config.yaml, never "latest".
  One retry           if the answer does not fit the form, Claude is shown the error and
                      asked once more. A second failure is an error, not a guess.
  Response cache      every answer is saved under a key made from the model, the prompt's
                      name and version, the exact input and the form. The same question
                      asked again is answered from the cache: same answer, no cost, and
                      the evaluation can be re-run offline.

Changing a prompt means bumping its version, which changes the key, so an old cached
answer is never mixed with a new prompt.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, TypeVar

from pydantic import BaseModel, ValidationError

from investigator.config import ROOT, load_config

T = TypeVar("T", bound=BaseModel)
FORM_NAME = "record_answer"


class LLMError(RuntimeError):
    pass


@dataclass
class CallInfo:
    """What happened on one call, for the trace."""
    model: str
    prompt_id: str
    prompt_version: str
    cache_key: str
    from_cache: bool
    attempts: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    saved_input_tokens: int = 0       # a cache hit: what the original call used (0 if not recorded)
    saved_output_tokens: int = 0
    saved_seconds: float = 0.0
    seconds: float = 0.0
    mode: str = ""                            # output_config, forced_tool or auto_tool
    errors: list[str] = field(default_factory=list)


def inline_schema(schema: dict) -> dict:
    """Pydantic puts nested models under $defs and points to them with $ref. Replace every
    $ref with the definition itself, so the form Claude sees is one self-contained schema."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                return walk(dict(defs[name]))
            return {k: walk(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


def _read_json(text: str):
    """The answer's JSON, also when it comes wrapped in a code fence or with words around it."""
    if not text:
        return None
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("{"):] if "{" in t else t
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        a, b = t.find("{"), t.rfind("}")
        if a >= 0 and b > a:
            try:
                return json.loads(t[a:b + 1])
            except json.JSONDecodeError:
                return None
        return None


def strict_schema(form: dict) -> dict:
    """The form as the structured-output mode wants it (no extra fields allowed, and so on).
    The SDK has a helper for this; if its private location moves, a simple version is used."""
    try:
        from anthropic.lib._parse._transform import transform_schema
        return transform_schema(form)
    except Exception:
        def walk(node):
            if isinstance(node, dict):
                node = {k: walk(v) for k, v in node.items()}
                if node.get("type") == "object":
                    node["additionalProperties"] = False
                    node.setdefault("required", list(node.get("properties", {})))
                return node
            if isinstance(node, list):
                return [walk(v) for v in node]
            return node
        return walk(form)


# Which way of getting a filled-in form each model accepted, remembered for this run.
_MODE: dict[str, str] = {}
MODES = ("output_config", "forced_tool", "auto_tool")


def _anthropic_transport(api_key: str):
    """The real call. Kept separate so tests can swap in a stand-in.

    Takes the form (a JSON schema) and returns the filled-in answer as a dict, trying
    the three ways of asking in order until the model accepts one."""
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)

    def ask(mode, model, system, messages, form, max_tokens):
        if mode == "output_config":
            r = client.messages.create(model=model, system=system, messages=messages, max_tokens=max_tokens,
                                       output_config={"format": {"type": "json_schema", "schema": strict_schema(form)}})
            text = "".join(b.text for b in r.content if b.type == "text")
            answer = _read_json(text)
            raw = text[:300]
        else:
            tool = {"name": FORM_NAME, "description": "Record your answer in this form.", "input_schema": form}
            choice = {"type": "tool", "name": FORM_NAME} if mode == "forced_tool" else {"type": "auto"}
            sys_text = system if mode == "forced_tool" else \
                system + f"\n\nAlways answer by calling the {FORM_NAME} tool exactly once. Do not answer in text."
            r = client.messages.create(model=model, system=sys_text, messages=messages, max_tokens=max_tokens,
                                       tools=[tool], tool_choice=choice)
            block = next((b for b in r.content if b.type == "tool_use"), None)
            answer = None if block is None else block.input
            raw = "".join(getattr(b, "text", "") for b in r.content)[:300]
        return {"input": answer, "input_tokens": r.usage.input_tokens, "output_tokens": r.usage.output_tokens,
                "stop_reason": r.stop_reason, "mode": mode, "raw": raw}

    def send(*, model, system, messages, form, max_tokens) -> dict:
        start = MODES.index(_MODE[model]) if model in _MODE else 0
        last_error, last_out = None, None
        for mode in MODES[start:]:
            try:
                out = ask(mode, model, system, messages, form, max_tokens)
            except anthropic.BadRequestError as e:
                text = str(e).lower()
                # Only fall back when the model refuses this way of asking, not on other errors.
                if not any(w in text for w in ("output_config", "output format", "json_schema", "tool_choice",
                                               "not supported", "unsupported")):
                    raise
                last_error = e
                continue
            if out["input"] is None and out.get("stop_reason") != "max_tokens":
                # The model accepted the request but returned no readable form: try the next way.
                last_out = out
                continue
            _MODE[model] = mode
            return out
        if last_out is not None:
            return last_out                       # the client reports it, with the reason
        raise LLMError(f"{model} accepted none of the ways to return a form: {last_error}")
    return send


class LLMClient:
    def __init__(self, config: dict | None = None, transport: Callable[..., dict] | None = None,
                 cache_dir: str | Path | None = None, use_cache: bool = True):
        self.cfg = (config or load_config())["llm"]
        self.cache_dir = Path(cache_dir) if cache_dir else ROOT / self.cfg["cache_dir"]
        self.use_cache = use_cache
        self._transport = transport
        self.calls: list[CallInfo] = []

    # ---- the transport is created only when a real call is needed ----
    def _send(self, **kwargs) -> dict:
        if self._transport is None:
            try:
                from dotenv import load_dotenv
                load_dotenv(ROOT / ".env")
            except ImportError:
                pass
            key = os.environ.get("ANTHROPIC_API_KEY", "")
            if not key or key == "your-key-here":
                raise LLMError("No ANTHROPIC_API_KEY. Copy .env.example to .env and add your key.")
            self._transport = _anthropic_transport(key)
        return self._transport(**kwargs)

    @staticmethod
    def cache_key(model: str, prompt_id: str, prompt_version: str, system: str, user: str, schema: dict) -> str:
        blob = json.dumps({"model": model, "prompt": prompt_id, "version": prompt_version, "system": system,
                           "user": user, "schema": schema}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:32]

    def structured(self, *, model: str, system: str, user: str, schema: type[T], prompt_id: str,
                   prompt_version: str, max_tokens: int = 16000) -> tuple[T, CallInfo]:
        form = inline_schema(schema.model_json_schema())
        key = self.cache_key(model, prompt_id, prompt_version, system, user, form)
        info = CallInfo(model=model, prompt_id=prompt_id, prompt_version=prompt_version, cache_key=key, from_cache=False)
        path = self.cache_dir / f"{prompt_id}-{key}.json"

        if self.use_cache and path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            info.from_cache = True
            info.saved_input_tokens = saved.get("input_tokens", 0)
            info.saved_output_tokens = saved.get("output_tokens", 0)
            info.saved_seconds = saved.get("seconds", 0.0)
            self.calls.append(info)
            return schema.model_validate(saved["answer"]), info

        messages = [{"role": "user", "content": user}]
        start = time.time()
        answer = None
        for attempt in range(1 + self.cfg["max_retries"]):
            info.attempts = attempt + 1
            out = self._send(model=model, system=system, messages=messages, form=form, max_tokens=max_tokens)
            if out.get("stop_reason") == "max_tokens" and out.get("input") is None:
                # Cut off: ask again with room to finish (the SDK refuses non-streamed calls much
                # above 21,000 output tokens, so stay under that).
                max_tokens = min(max_tokens * 2, 20000)
            info.mode = out.get("mode", info.mode)
            info.input_tokens += out.get("input_tokens", 0)
            info.output_tokens += out.get("output_tokens", 0)
            try:
                if out.get("input") is None:
                    why = ("the answer was cut off at the output limit" if out.get("stop_reason") == "max_tokens"
                           else f"no form was filled in (stop reason {out.get('stop_reason')}, "
                                f"answer began: {out.get('raw', '')[:120]!r})")
                    raise ValueError(why)
                answer = schema.model_validate(out["input"])
                break
            except (ValidationError, ValueError) as e:
                msg = str(e)[:1500]
                info.errors.append(msg)
                # Show Claude what it sent and what was wrong, then ask once more.
                messages = [{"role": "user", "content": user},
                            {"role": "assistant", "content": f"(previous answer) {json.dumps(out.get('input'))[:3000]}"},
                            {"role": "user", "content": f"That answer did not fit the form: {msg}\n"
                                                        f"Answer again, filling in the form correctly."}]
        info.seconds = round(time.time() - start, 2)
        self.calls.append(info)
        if answer is None:
            raise LLMError(f"{prompt_id}: answer did not fit the form after {info.attempts} attempts: {info.errors[-1]}")

        if self.use_cache:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"model": model, "prompt_id": prompt_id, "prompt_version": prompt_version,
                                        "input_tokens": info.input_tokens, "output_tokens": info.output_tokens,
                                        "seconds": info.seconds,
                                        "answer": answer.model_dump(mode="json")}, indent=1), encoding="utf-8")
        return answer, info
