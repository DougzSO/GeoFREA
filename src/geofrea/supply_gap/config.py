"""Registered configuration of M2 (`config/supply_gap.yaml`): the nested fleet scenarios and the structural constants (DEC-126, DEC-129).

Nothing here is a scientific threshold. The 2/3 agreement of U-09 is the constant of M1 (`fleet_risk.hydro_metrics.MIN_SIGN_AGREEMENT`) and is not repeated. There is
no probability of realisation of a planned project, no demand value (OQ-138) and no cost threshold (OQ-135). The file is part of the pre-registered subset.
"""

from __future__ import annotations

from itertools import pairwise
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from .contracts import SCENARIOS


class SupplyGapConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hours_per_year: int = (
        8760  # the conversion of a capacity factor into annual energy (the instruction of DEC-125)
    )
    expected_members: int = 15  # 5 climate models x 3 SSPs per window (U-01, U-09); the contract of F4, checked, never imposed
    fleet_reference: str = "operating_fleet_snapshot_2026_09"  # R1 (DEC-129): the operating fleet of the snapshot, a static counterfactual
    scenario_statuses: dict[
        str, list[str]
    ] = {}  # F0..F3 -> the GEM statuses of the scenario (nested)
    excluded_statuses: list[
        str
    ] = []  # kept in the inventory, in no scenario (cancelled, shelved, mothballed, retired, inferred)
    inferred_marker: str = "inferred"  # a status that contains it is never in a scenario
    d1_sources: dict[
        str, str
    ] = {}  # country -> the official plan that gives the national context (not ingested; DEC-127)

    @field_validator("scenario_statuses")
    @classmethod
    def _nested(cls, v: dict[str, list[str]]) -> dict[str, list[str]]:
        if not v:
            return v
        if tuple(v) != SCENARIOS:
            raise ValueError(f"scenario_statuses must define exactly {SCENARIOS} in order")
        for a, b in pairwise(SCENARIOS):
            if not set(v[a]) < set(v[b]):
                raise ValueError(f"{a} must be a strict subset of {b} (nested scenarios)")
        return v


def load_config(path: Path) -> SupplyGapConfig:
    """The registered configuration; a missing or empty file is the empty one (the phase then refuses to build a scenario)."""
    if not Path(path).is_file():
        return SupplyGapConfig()
    return SupplyGapConfig.model_validate(
        yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    )
