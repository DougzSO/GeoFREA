"""T-M2 (exclusions, cost drivers, resource models, parameters with sources and tiers) and T-M3 (the futures design) from configuration.

Both read configuration and the `members` artifact of F4; no number is computed. A thesis build refuses a value that is a proxy or a test
value (D9), and an uncertain parameter without a value or a range; a synthetic fixture is built as a test build, which stamps its
outputs "TEST VALUES".
"""

from __future__ import annotations

import pandas as pd

from geofrea.config_models.land_availability import Levels, MinArea, ScenarioValue
from geofrea.core.schemas import UnitCost, VerifiedValue
from geofrea.results_synthesis.members import members_table
from geofrea.results_synthesis.output import BuildContext, NotBuilt, write_table

T_M2, T_M3 = "T-M2", "T-M3"
# T-M2 `low` and `high`: the restrictive and permissive land scenario values, or the minimum and maximum of a sampled parameter
BOUND_RESTRICTION, BOUND_RANGE = "restriction_bounds", "parameter_range"

# the sampled keys of Group 3 and the entry of `connection` that holds each (source currency, as recorded); the degradation weight is a position
# in [0, 1] between the bounds of the cell
_GROUP3_ENTRY = {
    "line_cost_usd_per_km": "line_cost_per_km",
    "bay_cost_usd": "bay_cost",
    "road_cost_usd_per_km": "road_cost_per_km",
    "tortuosity_grid": "tortuosity_grid",
    "tortuosity_road": "tortuosity_road",
}


class ThesisValueError(RuntimeError):
    """A value a thesis table would show is a proxy, a test value, or missing (D9; A-09)."""


def _verified(ctx: BuildContext, technology: str) -> dict[str, VerifiedValue]:
    if ctx.country_params is None:
        raise NotBuilt(f"{ctx.iso} has no block in parameters.json")
    params = getattr(ctx.country_params.technologies, technology)
    return {
        name: value
        for name in type(params).model_fields
        if isinstance(value := getattr(params, name), VerifiedValue)
    }


def check_values(ctx: BuildContext, technology: str) -> None:
    """Refuse proxy and test values (unless the build is a test build), and an uncertain parameter without a value or a range.

    Raises:
        ThesisValueError: listing every offending parameter.
    """
    values = _verified(ctx, technology)
    uncertain = set(ctx.registry.technologies[technology].uncertain_parameters)
    problems = []
    for name, v in sorted(values.items()):
        if v.proxy:
            problems.append(f"{name}: proxy value")
        if v.synthetic and not ctx.test_values:
            problems.append(f"{name}: test value in a thesis build")
        if name in uncertain and (v.value is None or v.range is None):
            problems.append(f"{name}: uncertain parameter without a value or a range")
    if problems:
        raise ThesisValueError(f"{ctx.iso} {technology}: " + "; ".join(problems))


def _unit_label(entry) -> str:
    """The unit of a Group 3 value with its currency and price year; a part the source does not give is left out, never printed as None."""
    parts = [str(x) for x in (entry.currency, entry.price_year) if x is not None]
    return f"{entry.unit} ({', '.join(parts)})" if parts else str(entry.unit)


def _group3_row(ctx: BuildContext, technology: str, name: str) -> dict:
    """The T-M3 row of a Group 3 sampled parameter: costs in the currency and unit of their source (F6 converts them to 2024 USD)."""
    description = ctx.experiments.uncertain_parameters[name].description
    if name == "degradation_weight":
        return {
            "parameter": name, "description": description, "unit": "weight", "nominal": None, "min": 0.0, "max": 1.0,
            "distribution": "uniform", "range_source": "bounds of the PV thermal zone or of the wind vintages (parameters.json)",
            "range_tier": 2, "nominal_source": None, "nominal_tier": 2, "flag": "",
        }  # fmt: skip
    entry = getattr(ctx.country_params.connection, _GROUP3_ENTRY[name]) if ctx.country_params.connection else None
    if entry is None:
        raise NotBuilt(f"{ctx.iso} has no connection block in parameters.json")
    if isinstance(entry, UnitCost):
        flag = "test value" if entry.synthetic else ("to be sourced" if entry.value is None else "")
        return {
            "parameter": name, "description": description, "unit": _unit_label(entry),
            "nominal": entry.value, "min": entry.low, "max": entry.high, "distribution": "uniform",
            "range_source": entry.source, "range_tier": entry.tier, "nominal_source": entry.source, "nominal_tier": entry.tier, "flag": flag,
        }  # fmt: skip
    return {
        "parameter": name, "description": description, "unit": entry.unit, "nominal": entry.value, "min": entry.range.min,
        "max": entry.range.max, "distribution": entry.range.distribution, "range_source": entry.range.source,
        "range_tier": entry.range.tier, "nominal_source": entry.source, "nominal_tier": entry.tier, "flag": _flag(entry),
    }  # fmt: skip


def _flag(v: VerifiedValue) -> str:
    return "test value" if v.synthetic else ("proxy" if v.proxy else "")


def _scenario_row(name: str, item: ScenarioValue) -> dict:
    """One land parameter with a value per scenario: `nominal` is the central value, `low` the restrictive and `high` the permissive one (null: no limit)."""

    return {
        "category": "exclusion",
        "name": name,
        "nominal": item.central,
        "low": item.restrictive,
        "high": item.permissive,
        "bound_kind": BOUND_RESTRICTION,
        "unit": item.unit,
        "source": item.source,
        "tier": item.tier,
        "status": item.status,
        "flag": "",
    }


def _land_rows(ctx: BuildContext, technology: str) -> list[dict]:
    land_availability = ctx.experiments.land_availability
    land = land_availability.technologies.get(technology)
    if land is None:
        return []
    rows = [_scenario_row("river_width_exponent", land_availability.riparian.width_exponent)]
    for name in type(land).model_fields:
        item = getattr(land, name)
        if isinstance(item, ScenarioValue):
            rows.append(_scenario_row(name, item))
        elif isinstance(item, MinArea):
            rows.append(_scenario_row("min_cluster_km2", item.cluster_km2))
            rows.append(_scenario_row("min_pixel_fraction", item.pixel_fraction))
        elif isinstance(item, Levels):
            rows.append(
                {
                    "category": "exclusion",
                    "name": name,
                    "nominal": item.nominal,
                    "low": None,
                    "high": None,
                    "bound_kind": None,
                    "unit": "level",
                    "source": item.source,
                    "tier": None,
                    "status": item.status,
                    "flag": "",
                }
            )
    return rows


def t_m2(ctx: BuildContext) -> None:
    """T-M2, one table per technology: the land-availability parameters (E1 to E6 and the candidate filter), the structural choices of the
    registry (resource layers, capacity-factor model, exclusion and cost-driver lists) and every parameter with its source and tier.

    Implements: T-M2.
    """
    for technology in ctx.technologies:
        ctx.begin()
        try:
            check_values(ctx, technology)
            registry = ctx.registry.technologies[technology]
            values = _verified(ctx, technology)
        except NotBuilt as exc:
            ctx.skip(T_M2, technology, str(exc))
            continue
        rows = _land_rows(ctx, technology)
        for category, listing in (
            ("resource model", [registry.cf_model, *registry.resource_layers]),
            ("exclusion constraint", registry.exclusions),
            ("cost driver", registry.cost_drivers),
        ):
            rows += [
                {
                    "category": category,
                    "name": item,
                    "nominal": None,
                    "low": None,
                    "high": None,
                    "bound_kind": None,
                    "unit": None,
                    "source": None,
                    "tier": None,
                    "status": None,
                    "flag": "",
                }
                for item in listing
            ]
        for name, v in sorted(values.items()):
            rows.append(
                {
                    "category": "parameter",
                    "name": name,
                    "nominal": v.value,
                    "low": v.range.min if v.range else None,
                    "high": v.range.max if v.range else None,
                    "bound_kind": BOUND_RANGE if v.range else None,
                    "unit": v.unit,
                    "source": v.source,
                    "tier": v.tier,
                    "status": v.status,
                    "flag": _flag(v),
                }
            )
        frame = pd.DataFrame(rows).astype({"nominal": "object"})
        write_table(
            ctx,
            T_M2,
            "methods",
            frame,
            f"Method inputs for {technology}: land-availability parameters, resource and cost-driver choices, and parameters with sources and evidence tiers.",
            technology=technology,
        )


def t_m3(ctx: BuildContext) -> None:
    """T-M3: the uncertain parameters per technology with nominal value, range, distribution, source and tier, and the members of the futures design.

    Implements: T-M3.
    """
    for technology in ctx.technologies:
        ctx.begin()
        try:
            check_values(ctx, technology)
            values = _verified(ctx, technology)
        except NotBuilt as exc:
            ctx.skip(T_M3, technology, str(exc))
            continue
        rows = []
        for name in ctx.registry.technologies[technology].uncertain_parameters:
            if name == "degradation_weight" or name in _GROUP3_ENTRY:
                rows.append(_group3_row(ctx, technology, name))
                continue
            v = values[name]
            assert v.range is not None  # checked above
            rows.append(
                {
                    "parameter": name,
                    "description": ctx.experiments.uncertain_parameters[name].description,
                    "unit": v.unit,
                    "nominal": v.value,
                    "min": v.range.min,
                    "max": v.range.max,
                    "distribution": v.range.distribution,
                    "range_source": v.range.source,
                    "range_tier": v.range.tier,
                    "nominal_source": v.source,
                    "nominal_tier": v.tier,
                    "flag": _flag(v),
                }
            )
        write_table(
            ctx,
            T_M3,
            "uncertain_parameters",
            pd.DataFrame(rows),
            f"Cost parameters of {technology} with their ranges; the deterministic cost scenarios S00 to S16 of F6 vary the eight cost parameters between the limits of these ranges (M-F6-13, U-03).",
            technology=technology,
        )
    ctx.begin()
    if not ctx.reader.has("members"):
        ctx.skip(T_M3, "members", "the F4 `members` artifact is not registered")
        return
    members = members_table(ctx.reader)
    write_table(
        ctx,
        T_M3,
        "members",
        members,
        "Climate members of the futures design: the reference member and the GCM, SSP and window of every projection member.",
    )
