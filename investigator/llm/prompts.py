"""Load versioned prompt files from investigator/prompts/.

Plain words: each prompt lives in its own Markdown file, so it can be read and reviewed
like any document. The file starts with a small header:

    ---
    id: note_reader
    version: 1.0
    ---
    ## system
    (the persona and the rules)
    ## user
    (the request, with $placeholders filled in at run time)

The version is part of the cache key: edit a prompt, bump its version.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from string import Template

import yaml

from investigator.config import ROOT

PROMPT_DIR = ROOT / "investigator" / "prompts"


@dataclass(frozen=True)
class Prompt:
    id: str
    version: str
    system: str
    user_template: str

    def user(self, **values) -> str:
        return Template(self.user_template).substitute(**values)


@lru_cache(maxsize=None)
def load_prompt(prompt_id: str) -> Prompt:
    text = (PROMPT_DIR / f"{prompt_id}.md").read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise ValueError(f"{prompt_id}.md has no --- header ---")
    head = yaml.safe_load(m.group(1))
    parts = re.split(r"^## (system|user)\s*$", m.group(2), flags=re.M)
    sections = {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    if head.get("id") != prompt_id or "system" not in sections or "user" not in sections:
        raise ValueError(f"{prompt_id}.md needs id: {prompt_id}, a ## system and a ## user section")
    return Prompt(id=prompt_id, version=str(head["version"]), system=sections["system"], user_template=sections["user"])
