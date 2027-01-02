"""JSON Schema of the bundle contract, generated from the models (V3-04). `docs/platform/bundle.schema.json` is this output."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from geofrea_platform.contract import (
    CONTRACT_VERSION,
    Boundaries,
    CellLayers,
    ClimateFigures,
    ClimateLayers,
    CountryTables,
    Limitations,
    Manifest,
    Parameters,
    RegionOutlines,
    Registry,
    SupplyBins,
    WorldFleet,
    WorldMetric,
)

MODELS = {
    "registry": Registry,
    "world_metric": WorldMetric,
    "world_fleet": WorldFleet,
    "boundaries": Boundaries,
    "parameters": Parameters,
    "cell_layers": CellLayers,
    "supply_bins": SupplyBins,
    "country_tables": CountryTables,
    "region_outlines": RegionOutlines,
    "climate_figures": ClimateFigures,
    "climate_layers": ClimateLayers,
    "limitations": Limitations,
    "manifest": Manifest,
}


def contract_schema() -> dict:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "GeoFREA platform bundle contract",
        "contract_version": CONTRACT_VERSION,
        "files": {name: model.model_json_schema() for name, model in MODELS.items()},
    }


def render() -> str:
    return json.dumps(contract_schema(), indent=1, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.write_text(render(), encoding="utf-8", newline="\n")
    print(target)
