"""Reference vectors for the LCOE kernel of the browser (V3-06 action 6, used by V3-13).

Invented cells and parameter sets, with the LCOE of the Python kernel of F6 (`lcoe_block`). They hold no real data. The energy of a cell is
`P * 8760 * CF` at the nominal energy parameter, so the kernel and the reduced form of `geofrea_platform.reduced` see the same cell.

    python scripts/platform/write_reference_vectors.py web/tests/fixtures/lcoe_reference_vectors.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from geofrea.lcoe_modeling.kernel import CellInputs, SampleInputs, lcoe_block

N_CELLS = 120
N_SETS = 12
NOMINAL = {
    "capex_usd_per_kw": 800.0,
    "opex_fixed_frac": 0.025,
    "opex_var_usd_per_mwh": 0.0,
    "lifetime_years": 30.0,
    "discount_rate": 0.06,
    "degradation_weight": 0.0,
    "line_cost_usd_per_km": 400000.0,
    "bay_cost_usd": 3000000.0,
    "road_cost_usd_per_km": 0.0,
    "tortuosity_grid": 1.25,
    "tortuosity_road": 1.25,
    "reference_project_mw": 100.0,
    "transmission_loss_per_km": 0.0,
    "energy_parameter": -0.003,
}
RANGES = {
    "capex_usd_per_kw": (500.0, 1300.0),
    "opex_fixed_frac": (0.02, 0.035),
    "discount_rate": (0.03, 0.12),
    "lifetime_years": (20.0, 30.0),
    "degradation_weight": (0.0, 1.0),
    "line_cost_usd_per_km": (250000.0, 700000.0),
    "bay_cost_usd": (2000000.0, 6000000.0),
    "tortuosity_grid": (1.2, 1.3),
}


def main(target: Path) -> None:
    rng = np.random.default_rng(20270101)
    cf = rng.uniform(0.08, 0.6, N_CELLS)
    dist = rng.uniform(0.0, 250.0, N_CELLS)
    low = rng.uniform(0.001, 0.008, N_CELLS)
    high = low + rng.uniform(0.0, 0.006, N_CELLS)
    p_mw = rng.uniform(20.0, 400.0, N_CELLS)
    cells = CellInputs(
        p_mw=p_mw,
        dist_sub_km=dist,
        dist_road_km=np.zeros(N_CELLS),
        energy_mwh=p_mw * 8760.0 * cf,
        energy_offset=np.ones(N_CELLS),
        energy_slope=np.zeros(N_CELLS),
        degradation_low=low,
        degradation_high=high,
    )
    sets = [dict(NOMINAL)]
    for _ in range(N_SETS - 1):
        sets.append({**NOMINAL, **{k: float(rng.uniform(*v)) for k, v in RANGES.items()}})
    for s in sets:
        s["lifetime_years"] = float(round(s["lifetime_years"]))
    columns = {k: np.array([s[k] for s in sets]) for k in NOMINAL}
    block = lcoe_block(cells, SampleInputs.from_mapping(columns, len(sets)))
    doc = {
        "note": "Invented cells and parameters; LCOE from lcoe_block of F6 (USD/MWh). No real data.",
        "cells": {
            "cf": cf.tolist(),
            "dist_sub_km": dist.tolist(),
            "degradation_low": low.tolist(),
            "degradation_high": high.tolist(),
        },
        "parameters": sets,
        "lcoe": block.T.tolist(),
    }
    target.write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(f"{target}: {N_CELLS} cells, {len(sets)} parameter sets")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
