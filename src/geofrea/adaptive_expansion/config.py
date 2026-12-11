"""Registered configuration of M3 (`config/adaptive_expansion.yaml`): the axes and the constants of the arithmetic (DEC-130 to DEC-142).

Nothing here is a scientific threshold. There is no risk function (OQ-134), no cost-premium limit (OQ-135), no value of lost load, no probability and no solver.
The file is part of the pre-registered subset.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, field_validator

from .contracts import (
    COST_SCENARIOS,
    FLEET_SCENARIOS,
    LAND_SCENARIOS,
    POOLING_MODES,
    RULES,
)


class AdaptiveExpansionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: list[str] = []
    pooling_modes: list[str] = []
    fleet_scenarios: list[str] = []
    cost_scenarios: list[str] = []
    land_scenarios: list[str] = []
    demand_scenario: str = "supply_only_counterfactual"
    expected_members: int = 15
    reference_member: str = "m0"
    supply_curve_points: int = 21
    rho_descriptive_grid: list[float] = []
    numeric_tolerance: float = 1.0e-9

    @field_validator(
        "rules", "pooling_modes", "fleet_scenarios", "cost_scenarios", "land_scenarios"
    )
    @classmethod
    def _no_duplicates(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("an axis must not repeat a value")
        return v

    @field_validator("supply_curve_points")
    @classmethod
    def _points(cls, v: int) -> int:
        if v < 2:
            raise ValueError("a supply curve needs at least two points")
        return v

    @field_validator("numeric_tolerance")
    @classmethod
    def _tolerance(cls, v: float) -> float:
        if not 0.0 < v < 1.0e-3:
            raise ValueError("the arithmetic tolerance must lie in (0, 1e-3)")
        return v

    def validate_axes(self) -> None:
        """The axes must be the ones that the method defines: a configuration cannot add a rule, a pooling mode or a scenario the code does not implement."""
        for name, got, allowed in (
            ("rules", self.rules, RULES),
            ("pooling_modes", self.pooling_modes, POOLING_MODES),
            ("fleet_scenarios", self.fleet_scenarios, FLEET_SCENARIOS),
            ("cost_scenarios", self.cost_scenarios, COST_SCENARIOS),
            ("land_scenarios", self.land_scenarios, LAND_SCENARIOS),
        ):
            extra = sorted(set(got) - set(allowed))
            if extra:
                raise ValueError(f"{name}: {extra} are not implemented ({sorted(allowed)})")
        if "B0" not in self.rules:
            raise ValueError("the least-cost baseline B0 is mandatory (M-M3-02)")
        if "P0" not in self.pooling_modes:
            raise ValueError(
                "P0 is the main result and must always be reported beside P1 (DEC-136)"
            )
        if self.demand_scenario != "supply_only_counterfactual":
            raise ValueError(
                "only the supply-only counterfactual demand enters the optimisation (DEC-140)"
            )


def load_config(path: Path) -> AdaptiveExpansionConfig:
    """The registered configuration; a missing or empty file is the empty one (the phase then refuses to run: an empty axis is not a scenario)."""
    if not Path(path).is_file():
        return AdaptiveExpansionConfig()
    cfg = AdaptiveExpansionConfig.model_validate(
        yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    )
    if cfg.rules:
        cfg.validate_axes()
    return cfg
