"""The registered configuration of F7 (`config/climate_evaluation.yaml`): the member matrix and the metric catalogue."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    source: Literal["technical_potential", "fleet_risk", "supply_gap", "adaptive_expansion"]
    table: str
    value: str
    unit: str  # `from_row`: the unit column of the source row
    adverse: Literal["low", "high", "none"]
    why: str
    denominator: str | None = None
    target: str | None = None  # column of the coverage target; members are summarised only when their targets are equal
    valid: list[str] = ["evaluated"]


class ClimateEvaluationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gcms: list[str]
    ssps: list[str]
    ghms: list[str]
    reference_member: str
    numeric_tolerance: float
    metrics: list[Metric]


def load_config(path: Path) -> ClimateEvaluationConfig:
    cfg = ClimateEvaluationConfig.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
    ids = [m.id for m in cfg.metrics]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: a metric id is repeated")
    return cfg
