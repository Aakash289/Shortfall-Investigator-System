"""The shared cause catalogue.

`load_catalog()` reads catalog/causes.yaml and returns a dictionary of Cause
objects keyed by cause ID. Pydantic checks every entry on load, so a typo in
the YAML (a wrong group name, a missing field) fails loudly at startup instead
of quietly producing bad data later.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

CATALOG_PATH = Path(__file__).parent / "causes.yaml"

WellType = Literal["oil", "gas"]
LiftType = Literal["esp", "rod_pump", "gas_lift", "natural_flow", "any"]
Group = Literal["well", "shared", "planned", "no_real_loss"]
Scope = Literal["well", "battery", "feeder", "gathering_line", "area", "field"]
Shape = Literal["sudden", "gradual", "either"]


class AppliesTo(BaseModel):
    well_types: list[WellType]
    lift_types: list[LiftType]


class DataSignature(BaseModel):
    """How a cause shows up in the data. Read by the generator only."""

    phases: str
    uptime: str
    tubing_pressure: str
    casing_pressure: str
    recovery: str
    records: list[str]


class Cause(BaseModel):
    id: str = Field(pattern=r"^[a-z_]+$")
    name: str
    group: Group
    applies_to: AppliesTo
    scope: Scope
    shape: Shape
    description: str
    data_signature: DataSignature

    def can_affect(self, well_type: str, lift_type: str) -> bool:
        """True if this cause is physically possible for a well of this type and lift."""
        type_ok = well_type in self.applies_to.well_types
        lift_ok = "any" in self.applies_to.lift_types or lift_type in self.applies_to.lift_types
        return type_ok and lift_ok


@lru_cache(maxsize=1)
def load_catalog(path: Path = CATALOG_PATH) -> dict[str, Cause]:
    """Load and validate the catalogue. Returns {cause_id: Cause}."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    causes = [Cause(**entry) for entry in raw["causes"]]
    ids = [c.id for c in causes]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate cause IDs in causes.yaml")
    return {c.id: c for c in causes}
