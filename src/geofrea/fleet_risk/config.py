"""Registered configuration of M1 (`config/fleet_risk.yaml`): association limits and the H1 / H2 rules (M-M1-06, M-F7-14).

Nothing has a default value. Until the owner approves the numbers the file is empty: the phase then refuses a country without an association limit
and reports the statistics without a decision when a rule is absent. The file is part of the pre-registered subset (`core.preregistration`).
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict


class FleetRiskH1(BaseModel):
    """Numbers of the H1 rule (see `hypotheses.H1Rule`)."""

    model_config = ConfigDict(extra="forbid")

    min_region_plants: int
    min_region_capacity_share: float
    min_cancellation: float


class FleetRiskH2(BaseModel):
    """Numbers of the H2 rule (see `hypotheses.H2Rule`)."""

    model_config = ConfigDict(extra="forbid")

    top_fraction: float
    min_plants: int
    min_top_share: float
    min_excess_over_capacity: float


class FleetRiskConfig(BaseModel):
    """`max_distance_m` and `candidate_radius_m` map a country code to metres (from `scripts/data/validate_association.py`)."""

    model_config = ConfigDict(extra="forbid")

    max_distance_m: dict[str, float] = {}
    candidate_radius_m: dict[str, float] = {}
    hydrosheds_region: dict[
        str, str
    ] = {}  # HydroSHEDS continental code of the country (sa, as, eu, ...)
    region_gadm_level: int | None = None  # GADM administrative level that gives the region of a plant (DEC-117); the same for every country
    h1: FleetRiskH1 | None = None
    h2: FleetRiskH2 | None = None


def load_config(path: Path) -> FleetRiskConfig:
    """The registered configuration; a missing or empty file is the empty configuration."""
    if not Path(path).is_file():
        return FleetRiskConfig()
    return FleetRiskConfig.model_validate(
        yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    )
