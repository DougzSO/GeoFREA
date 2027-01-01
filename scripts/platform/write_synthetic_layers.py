"""Invented cell layers for the synthetic bundle (V3-10): one small block inside the invented country XAA, solar.

    python scripts/platform/write_synthetic_layers.py web/synthetic_bundle

The files follow the contract of the cell layers (sparse index, float32, null -9999). Nothing here comes from the thesis.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from geofrea_platform.bundle import write_synthetic_manifest
from geofrea_platform.contract import CellLayers, SupplyBins

ISO, TECH = "XAA", "solar"
ROWS, COLS = 30, 40
ORIGIN_LON, ORIGIN_LAT = -55.0, 6.5
NULL = -9999.0
UNITS = {
    "cf_m0": "1",
    "cf_median": "1",
    "cf_min": "1",
    "cf_max": "1",
    "n_members": "members",
    "dist_sub_km": "km",
    "degradation_low": "1/yr",
    "degradation_high": "1/yr",
}


def main(folder: Path) -> None:
    rng = np.random.default_rng(10)
    rr, cc = np.divmod(np.arange(ROWS * COLS), COLS)
    keep = ((rr - 14.5) / 14.0) ** 2 + (
        (cc - 19.5) / 19.0
    ) ** 2 < 1.0  # an ellipse, so the map has a shape
    keep &= (rr * 7 + cc * 3) % 11 != 0  # a few holes
    flat = np.flatnonzero(keep).astype("<i4")
    r, c = np.divmod(flat, COLS)
    median = (
        0.16
        + 0.012 * (COLS - c) / COLS * 10
        + 0.01 * np.sin(r / 4.0)
        + rng.normal(0, 0.003, flat.size)
    )
    layers = {
        "cf_median": median,
        "cf_m0": median + rng.normal(0, 0.004, flat.size),
        "cf_min": median - rng.uniform(0.005, 0.02, flat.size),
        "cf_max": median + rng.uniform(0.005, 0.02, flat.size),
        "n_members": np.where(rng.uniform(size=flat.size) < 0.1, 13, 15).astype(float),
        "dist_sub_km": 5 + 2.2 * c + 1.1 * r,
        "degradation_low": np.full(flat.size, 0.004),
        "degradation_high": np.full(flat.size, 0.007),
    }
    layers["cf_m0"][3] = NULL  # one null cell, so the null state has an example
    (folder / "cell_index_XAA_solar.i32").write_bytes(flat.tobytes())
    entries = []
    for name, values in layers.items():
        file = f"cell_{name}_{ISO}_{TECH}.f32"
        (folder / file).write_bytes(values.astype("<f4").tobytes())
        entries.append(
            {
                "name": name,
                "file": file,
                "dtype": "float32",
                "unit": UNITS[name],
                "null_value": NULL,
            }
        )
    doc = {
        "country": ISO,
        "technology": TECH,
        "step_deg": 0.05,
        "origin_lon": ORIGIN_LON,
        "origin_lat": ORIGIN_LAT,
        "rows": ROWS,
        "cols": COLS,
        "n_cells": int(flat.size),
        "index_file": "cell_index_XAA_solar.i32",
        "layers": entries,
        "supply_bins_file": "supply_bins_XAA_solar.json",
    }
    CellLayers.model_validate(doc)
    bins = {
        "country": ISO,
        "technology": TECH,
        "cf_step": 0.01,
        "dist_step_km": 5.0,
        "columns": [
            "land_scenario",
            "member",
            "cf",
            "dist_sub_km",
            "degradation_low",
            "degradation_high",
            "capacity_mw",
        ],
        "rows": [["central", "m0", 0.2, 20.0, 0.004, 0.007, 100.0]],
    }
    SupplyBins.model_validate(bins)
    for name, obj in (
        (f"cell_layers_{ISO}_{TECH}.json", doc),
        ("supply_bins_XAA_solar.json", bins),
    ):
        (folder / name).write_text(json.dumps(obj, indent=1) + "\n", encoding="utf-8", newline="\n")
    write_synthetic_manifest(folder)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
