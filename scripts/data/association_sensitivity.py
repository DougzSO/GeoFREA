"""Sensitivity of the plant-to-river association of M1 to the distance limit (read-only; no hydrology result is read).

Brazil: coverage by class (plants and capacity) for a range of limits around the operational one (1,202 m, `config/fleet_risk.yaml`).
Portugal and India (exploratory, no limit registered): only the structure of the coordinates (exact / approximate, plants and capacity). The Brazilian
limit is never applied to them.

    python scripts/data/association_sensitivity.py [--out DIR]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd
import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from geofrea.core import paths as core_paths
from geofrea.fleet_risk.config import load_config
from geofrea.fleet_risk.inputs import CANONICAL_DIR, read_reaches_basins
from geofrea.fleet_risk.pipeline import classify_plants
from geofrea.fleet_risk.plants import load_hydro_plants, read_units

LIMITS_M = (300, 600, 900, 1202, 1500, 2000, 3000, 5000)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=REPO / "docs" / "evidence" / "m1_association")
    a = ap.parse_args(argv)
    names = {
        k: v["gem_country_name"]
        for k, v in yaml.safe_load(
            (REPO / "config" / "countries.yaml").read_text(encoding="utf-8")
        ).items()
        if isinstance(v, dict) and "gem_country_name" in v
    }
    cfg = load_config(REPO / "config" / "fleet_risk.yaml")
    raw = core_paths.fetched_raw("gem", "").parent
    units = read_units(raw / CANONICAL_DIR)
    rows = []
    plants, _ = load_hydro_plants(units, "BRA", names["BRA"])
    reaches, basins = read_reaches_basins("BRA", plants, raw, cfg.hydrosheds_region["BRA"])
    for lim in sorted(set(LIMITS_M) | {cfg.max_distance_m["BRA"]}):
        cls = classify_plants(plants, reaches, basins, max_distance_m=lim, candidate_radius_m=None)
        g = cls.groupby("association").agg(
            n=("capacity_mw", "size"), capacity_mw=("capacity_mw", "sum")
        )
        for k in ("reliable", "approximate", "unassociated"):
            n, c = (g.loc[k, "n"], g.loc[k, "capacity_mw"]) if k in g.index else (0, 0.0)
            rows.append(
                {
                    "country": "BRA",
                    "limit_m": lim,
                    "class": k,
                    "plants": int(n),
                    "capacity_mw": float(c),
                    "share_plants": n / len(cls),
                    "share_capacity": c / cls["capacity_mw"].sum(),
                }
            )
    pd.DataFrame(rows).to_csv(a.out / "brazil_threshold_sensitivity.csv", index=False)
    st = []
    for iso in ("BRA", "PRT", "IND"):
        p, _ = load_hydro_plants(units, iso, names[iso])
        for acc, g in p.groupby("location_accuracy"):
            st.append(
                {
                    "country": iso,
                    "coordinates": acc,
                    "plants": len(g),
                    "capacity_mw": float(g["capacity_mw"].sum()),
                    "share_capacity": float(g["capacity_mw"].sum() / p["capacity_mw"].sum()),
                    "status": "operational limit"
                    if iso == "BRA"
                    else "exploratory: no limit registered",
                }
            )
    pd.DataFrame(st).to_csv(a.out / "coordinate_structure_by_country.csv", index=False)
    print(
        pd.DataFrame(rows).pivot(index="limit_m", columns="class", values="share_capacity").round(3)
    )
    print(pd.DataFrame(st))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
