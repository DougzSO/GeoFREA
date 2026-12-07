"""L-268 / V-07: where does a difference of the eligible area between the 0.05 and the 0.1 degree chains come from? Read only.

    python scripts/audit/l268_candidate_scale_check.py <out_dir>

Per country, technology and scenario, from the F3 tables of `GEOFREA_DATA_DIR/outputs/<ISO>/land_eligibility/data`:
  pixel invariant   sum of `cell_area_km2` and of `eligible_area_km2` over ALL cells, at 0.05, at 0.1 and in `cells_0p1deg_<tech>` (M-F3-06)
  candidate set     the same sums over the candidate cells (a cell-level selection, M-F3-04)
  attribution       every 0.1 degree cell is a parent of the 0.05 cells with (row // 2, col // 2); per parent, the eligible area kept by the candidates
                    at 0.05 (its children that are candidates) against the area kept at 0.1 (the parent, if it is a candidate). The sum of the per-parent
                    differences is the part of the total difference explained by a different cell-level decision; the residual is what is not.
Writes `l268_candidate_scale_check.csv` under `<out_dir>`.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from geofrea.core import paths as core_paths

COLUMNS = ["cell_id", "row", "col", "cell_area_km2", "eligible_area_km2"]


def one(folder: Path, tech: str, scenario: str) -> dict:
    cells05 = pd.read_parquet(folder / f"cells_{tech}__{scenario}__0p05.parquet", columns=COLUMNS)
    cells10 = pd.read_parquet(folder / f"cells_{tech}__{scenario}__0p1.parquet", columns=COLUMNS)
    cand05 = set(
        pd.read_parquet(
            folder / f"candidates_{tech}__{scenario}__0p05.parquet", columns=["cell_id"]
        )["cell_id"]
    )
    cand10 = set(
        pd.read_parquet(
            folder / f"candidates_{tech}__{scenario}__0p1.parquet", columns=["cell_id"]
        )["cell_id"]
    )
    cells05["parent_row"], cells05["parent_col"] = cells05["row"] // 2, cells05["col"] // 2
    kept05 = (
        cells05[cells05["cell_id"].isin(cand05)]
        .groupby(["parent_row", "parent_col"])["eligible_area_km2"]
        .sum()
        .rename("kept05")
    )
    parents = cells10.merge(kept05, left_on=["row", "col"], right_index=True, how="left")
    parents["kept05"] = parents["kept05"].fillna(0.0)
    parents["kept10"] = np.where(parents["cell_id"].isin(cand10), parents["eligible_area_km2"], 0.0)
    differ = parents[(parents["kept05"] - parents["kept10"]).abs() > 1e-9]
    total05 = float(parents["kept05"].sum())
    total10 = float(parents["kept10"].sum())
    return {
        "tech": tech,
        "scenario": scenario,
        "all_cells_area_0p05": float(cells05["cell_area_km2"].sum()),
        "all_cells_area_0p1": float(cells10["cell_area_km2"].sum()),
        "all_cells_eligible_0p05": float(cells05["eligible_area_km2"].sum()),
        "all_cells_eligible_0p1": float(cells10["eligible_area_km2"].sum()),
        "candidate_cells_0p05": len(cand05),
        "candidate_cells_0p1": len(cand10),
        "candidate_eligible_0p05": total05,
        "candidate_eligible_0p1": total10,
        "delta_candidate_eligible": total05 - total10,
        "parents_total": len(parents),
        "parents_with_different_decision": len(differ),
        "explained_by_parents": float((differ["kept05"] - differ["kept10"]).sum()),
        "sum_abs_parent_difference": float((differ["kept05"] - differ["kept10"]).abs().sum()),
    }


def main(out: Path) -> None:
    data = core_paths.data_root()
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for iso in ("BRA", "IND", "PRT"):
        folder = data / "outputs" / iso / "land_eligibility" / "data"
        for tech in ("solar", "wind"):
            for scenario in ("central", "permissive", "restrictive"):
                rows.append({"country": iso, **one(folder, tech, scenario)})
    frame = pd.DataFrame(rows)
    frame["rel_pixel_eligible_diff"] = (
        frame["all_cells_eligible_0p05"] - frame["all_cells_eligible_0p1"]
    ).abs() / frame["all_cells_eligible_0p05"]
    frame["rel_candidate_eligible_diff"] = (
        frame["delta_candidate_eligible"].abs() / frame["candidate_eligible_0p05"]
    )
    frame["residual_not_explained"] = (
        frame["delta_candidate_eligible"] - frame["explained_by_parents"]
    )
    frame.to_csv(out / "l268_candidate_scale_check.csv", index=False)
    show = [
        "country",
        "tech",
        "scenario",
        "rel_pixel_eligible_diff",
        "delta_candidate_eligible",
        "rel_candidate_eligible_diff",
        "parents_with_different_decision",
        "residual_not_explained",
    ]
    print(frame[show].to_string(index=False, float_format=lambda v: f"{v:.3e}"))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
