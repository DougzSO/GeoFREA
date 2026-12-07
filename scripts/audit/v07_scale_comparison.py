"""V-07 scale check: the statistics of the 0.1 degree rerun beside those of the 0.05 degree run (MAUP), per country, technology, land scenario and member.

Read only. Inputs: F5 `potential_aggregates_<tech>` (all land scenarios and members) and F6 `supply_curve_<tech>` (central scenario) of both scales under
`GEOFREA_DATA_DIR/outputs/<ISO>/`. Reported per row: the value at each scale and the relative difference (0.1 - 0.05) / 0.05. The in-code invariant of M-F3-06 (the
0.1 degree cells aggregate the same pixels) is tested on the eligible area: its relative difference must be at most `--area-tol`. The other differences are
the MAUP effect and are reported, not judged: V-07 sets no acceptance threshold and none is assumed here.

Usage: python scripts/audit/v07_scale_comparison.py --out docs/evidence/v07 [--countries PRT IND BRA]
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import numpy as np
import pandas as pd

TECHS = ("solar", "wind")
STATS = ("n_cells", "eligible_area_km2", "P_GW", "E_TWh", "cf_energy_weighted")


def _rel(new: float, old: float) -> float:
    return float((new - old) / old) if old not in (0, 0.0) and np.isfinite(old) else float("nan")


def e_weighted_median_lcoe(sc: pd.DataFrame) -> pd.Series:
    """Per member: the LCOE at which the cumulative energy of the supply curve reaches half of its total (the curve is sorted by rank)."""
    out = {}
    for member, g in sc.groupby("member", observed=True):
        g = g.sort_values("rank")
        half = g["cum_E_TWh"].iloc[-1] / 2.0
        out[str(member)] = float(g["lcoe_nominal"].to_numpy()[np.searchsorted(g["cum_E_TWh"].to_numpy(), half)])
    return pd.Series(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--countries", nargs="+", default=["PRT", "IND", "BRA"])
    ap.add_argument("--area-tol", type=float, default=1e-6)
    args = ap.parse_args()
    root = Path(os.environ["GEOFREA_DATA_DIR"]) / "outputs"
    rows, bad = [], []
    for iso in args.countries:
        for tech in TECHS:
            a = {s: pd.read_parquet(root / iso / "technical_potential" / "data" / f"potential_aggregates_{tech}__{s}.parquet") for s in ("0p05", "0p1")}
            key = ["scenario", "member"]
            m = a["0p05"].merge(a["0p1"], on=key, suffixes=("_0p05", "_0p1"), how="outer", indicator=True)
            if (m["_merge"] != "both").any():
                bad.append(f"{iso} {tech}: aggregate rows present at one scale only: {int((m['_merge'] != 'both').sum())}")
            m = m[m["_merge"] == "both"]
            for _, r in m.iterrows():
                for stat in STATS:
                    rows.append({"country": iso, "tech": tech, "source": "F5", "scenario": r["scenario"], "member": r["member"], "statistic": stat,
                                 "0p05": r[f"{stat}_0p05"], "0p1": r[f"{stat}_0p1"], "rel_diff": _rel(r[f"{stat}_0p1"], r[f"{stat}_0p05"])})
            sc = {s: pd.read_parquet(root / iso / "lcoe_modeling" / "data" / f"supply_curve_{tech}__{s}.parquet") for s in ("0p05", "0p1")}
            tot = {s: sc[s].groupby("member", observed=True).agg(P=("cum_P_GW", "max"), E=("cum_E_TWh", "max")) for s in sc}
            med = {s: e_weighted_median_lcoe(sc[s]) for s in sc}
            for member in tot["0p05"].index.astype(str):
                for stat, v05, v1 in (("supply_curve_P_GW", tot["0p05"].loc[member, "P"], tot["0p1"].loc[member, "P"]),
                                       ("supply_curve_E_TWh", tot["0p05"].loc[member, "E"], tot["0p1"].loc[member, "E"]),
                                       ("lcoe_at_half_energy", med["0p05"][member], med["0p1"][member])):
                    rows.append({"country": iso, "tech": tech, "source": "F6", "scenario": "central", "member": member, "statistic": stat,
                                 "0p05": float(v05), "0p1": float(v1), "rel_diff": _rel(float(v1), float(v05))})
    df = pd.DataFrame(rows)
    args.out.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.out / "v07_scale_comparison.csv", index=False)
    area = df[df["statistic"] == "eligible_area_km2"]
    area_fail = area[area["rel_diff"].abs() > args.area_tol]
    summary = df[df["statistic"] != "n_cells"].groupby(["country", "tech", "statistic"])["rel_diff"].agg(["median", "min", "max"]).reset_index()
    summary.to_csv(args.out / "v07_summary_by_statistic.csv", index=False)
    print(summary.to_string(index=False))
    print(f"rows: {len(df)}; eligible-area rows above tol {args.area_tol}: {len(area_fail)} of {len(area)}")
    for b in bad:
        print("PROBLEM:", b)
    return 1 if (len(area_fail) or bad) else 0


if __name__ == "__main__":
    raise SystemExit(main())
