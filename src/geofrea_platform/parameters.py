"""Live cost parameters and their registered ranges (V3-05, D6).

Nominal value and limits come from the scenario table F6 resolved (`lcoe_scenarios_<tech>__0p05.parquet`): the nominal vector is S00 and the
limits are the values of the one-at-a-time rows of each parameter. Unit, source and tier come from `config/parameters.json` and must agree
with the scenario table; a disagreement stops the export. A parameter with no range in a country (the Indian line cost) is not live there.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

from geofrea_platform.contract import Parameter
from geofrea_platform.source import RoundSource, SourceError

PARAMETER_KEYS = (
    "capex_usd_per_kw",
    "opex_fixed_frac",
    "discount_rate",
    "lifetime_years",
    "degradation_weight",
    "line_cost_usd_per_km",
    "bay_cost_usd",
    "tortuosity_grid",
)
TECHNOLOGIES = ("solar", "wind")


def _close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)


def ranges_from_scenarios(table: pd.DataFrame) -> dict[str, tuple[float, float, float]]:
    """`{key: (nominal, minimum, maximum)}` for the parameters that have a range (a row of their own) in the scenario table."""
    nominal = table[table["scenario_id"] == "S00"]
    if len(nominal) != 1:
        raise SourceError("the scenario table has no single S00 row")
    out: dict[str, tuple[float, float, float]] = {}
    for key in PARAMETER_KEYS:
        own = table[table["parameter"] == key][key]
        if own.empty:
            continue
        nom = float(nominal.iloc[0][key])
        out[key] = (nom, min(nom, float(own.min())), max(nom, float(own.max())))
    return out


def _metadata(country: dict, tech: str, key: str) -> tuple[dict | None, str, str, int]:
    """`(entry to cross-check or None, unit, source, tier)` of one parameter, from `config/parameters.json`."""
    techs, conn = country["technologies"][tech], country["connection"]
    if key in techs:
        entry = techs[key]
        rng = entry.get("range") or {}
        return (
            entry,
            str(entry["unit"]),
            str(rng.get("source") or entry["source"]),
            int(rng.get("tier") or entry["tier"]),
        )
    if key in ("line_cost_usd_per_km", "bay_cost_usd"):
        entry = conn["line_cost_per_km" if key == "line_cost_usd_per_km" else "bay_cost"]
        per = "km" if key == "line_cost_usd_per_km" else "project"
        source = f"{entry['source']} ({entry['currency']}, price year {entry['price_year']}, converted to 2024 USD)"
        return None, f"USD (2024)/{per}", source, int(entry["tier"])
    if key == "tortuosity_grid":
        entry = conn["tortuosity_grid"]
        rng = entry["range"]
        return entry, str(entry["unit"]), str(rng["source"]), int(rng.get("tier") or entry["tier"])
    if key == "degradation_weight":
        entry = techs.get("degradation_by_zone") or techs["degradation_rate"]
        unit = "position between the lower and the upper degradation bound (0 to 1)"
        return None, unit, str(entry["source"]), int(entry["tier"])
    raise SourceError(f"{key}: no metadata rule")


def country_parameters(iso: str, source: RoundSource, config_file: Path) -> list[Parameter]:
    country = json.loads(config_file.read_text(encoding="utf-8"))["countries"][iso]
    out: list[Parameter] = []
    for tech in TECHNOLOGIES:
        name = f"lcoe_scenarios_{tech}__0p05.parquet"
        table = source.table(iso, "lcoe_modeling", name)
        for key, (nominal, low, high) in ranges_from_scenarios(table).items():
            entry, unit, origin, tier = _metadata(country, tech, key)
            if entry is not None:
                if entry.get("value") is not None and not _close(float(entry["value"]), nominal):
                    raise SourceError(f"{iso} {tech} {key}: nominal differs from the configuration")
                rng = entry.get("range") or {}
                for bound, value in (("min", low), ("max", high)):
                    if rng.get(bound) is not None and not _close(float(rng[bound]), value):
                        raise SourceError(
                            f"{iso} {tech} {key}: {bound} differs from the configuration"
                        )
            out.append(
                Parameter(
                    technology=tech,  # type: ignore[arg-type]
                    name=key,
                    unit=unit,
                    nominal=nominal,
                    minimum=low,
                    maximum=high,
                    source=origin,
                    tier=tier,  # type: ignore[arg-type]
                )
            )
    return out
