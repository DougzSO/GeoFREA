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
from geofrea.lcoe_modeling.scenarios import ParameterRange, build_scenarios
from geofrea_platform.reduced import lcoe_reduced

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


def presets() -> list[dict[str, float]]:
    """S00, S15 and S16 of the F6 scenario table built from the ranges above (S15 and S16: every parameter at its favorable or adverse limit)."""
    ranges = {k: ParameterRange(k, NOMINAL[k], *v) for k, v in RANGES.items()}
    table = build_scenarios(ranges, NOMINAL, "energy_parameter")
    out = []
    for sid in ("S00", "S15", "S16"):
        row = table[table["scenario_id"] == sid].iloc[0]
        out.append({k: float(row[k]) for k in NOMINAL})
    return out


def bins_of(cf, dist, low, high, p_mw) -> dict:
    """Invented supply bins: the cells grouped by bins of capacity factor and distance, capacity-weighted means as in the exporter."""
    key = (np.floor(cf / 0.05)).astype(int) * 100 + np.floor(dist / 50.0).astype(int)
    rows = []
    for k in sorted(set(key)):
        at = key == k
        w = p_mw[at]
        rows.append(
            [
                "central",
                "m0",
                float(np.average(cf[at], weights=w)),
                float(np.average(dist[at], weights=w)),
                float(np.average(low[at], weights=w)),
                float(np.average(high[at], weights=w)),
                float(w.sum()),
            ]
        )
    return {
        "columns": [
            "land_scenario",
            "member",
            "cf",
            "dist_sub_km",
            "degradation_low",
            "degradation_high",
            "capacity_mw",
        ],
        "rows": rows,
    }


def curve_of(bins: dict, p: dict[str, float]) -> dict:
    """Supply curve of the bins by the reduced form: LCOE ascending, cumulative capacity (GW) and energy (TWh)."""
    cols = {c: i for i, c in enumerate(bins["columns"])}
    r = np.array(bins["rows"], dtype=object)
    cf = r[:, cols["cf"]].astype(float)
    mw = r[:, cols["capacity_mw"]].astype(float)
    lc = lcoe_reduced(
        cf,
        r[:, cols["dist_sub_km"]].astype(float),
        r[:, cols["degradation_low"]].astype(float),
        r[:, cols["degradation_high"]].astype(float),
        p,
    )
    order = np.argsort(lc, kind="stable")
    return {
        "lcoe": lc[order].tolist(),
        "cum_gw": (np.cumsum(mw[order]) / 1000.0).tolist(),
        "cum_twh": (np.cumsum(mw[order] * 8760.0 * cf[order]) / 1e6).tolist(),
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
    labels = ["nominal"] + [f"random{i}" for i in range(1, N_SETS)]
    sets += presets()
    labels += ["S00", "S15", "S16"]
    columns = {k: np.array([s[k] for s in sets]) for k in NOMINAL}
    bins = bins_of(cf, dist, low, high, p_mw)
    block = lcoe_block(cells, SampleInputs.from_mapping(columns, len(sets)))
    doc = {
        "note": "Invented cells and parameters; LCOE from lcoe_block of F6 (USD/MWh); presets S00, S15 and S16 from build_scenarios; curves from the reduced form. No real data.",
        "cells": {
            "cf": cf.tolist(),
            "dist_sub_km": dist.tolist(),
            "degradation_low": low.tolist(),
            "degradation_high": high.tolist(),
        },
        "labels": labels,
        "ranges": {k: list(v) for k, v in RANGES.items()},
        "parameters": sets,
        "lcoe": block.T.tolist(),
        "bins": bins,
        "curves": {
            label: curve_of(bins, sets[labels.index(label)]) for label in ("S00", "S15", "S16")
        },
    }
    target.write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(f"{target}: {N_CELLS} cells, {len(sets)} parameter sets")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
