"""V3-06 checks on the real cells (actions 3 to 5 of the command). Prints and writes counts and maxima only.

    python scripts/platform/check_cell_layers.py --data-dir <GEOFREA_DATA_DIR> --round <id> --bundle <folder> [--report <file>]

3. The reduced LCOE form against `lcoe_summary` of F6 for S00, S15 and S16, in every cell and member.
4. The LCOE at the median capacity factor against the median of the 15 member LCOEs, in the cells that have every member.
5. The supply curve from the bins against the curve of F6 at S00, at every step of 1 USD/MWh, for each land scenario and for `m0`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from geofrea_platform.layers import LAND_SCENARIOS, REFERENCE_MEMBER, scenario_cells
from geofrea_platform.reduced import HOURS, degradation_bounds, lcoe_reduced
from geofrea_platform.source import RoundSource

REPO = Path(__file__).resolve().parents[2]
SCENARIOS = {"S00": "lcoe_nominal", "S15": "lcoe_envelope_low", "S16": "lcoe_envelope_high"}


def params_of(table: pd.DataFrame, scenario: str) -> dict[str, float]:
    row = table[table["scenario_id"] == scenario].iloc[0]
    return {
        k: float(row[k])
        for k in table.columns
        if k not in ("scenario_id", "kind", "parameter", "bound", "side")
    }


def curve_gap(e_a: np.ndarray, c_a: np.ndarray, e_b: np.ndarray, c_b: np.ndarray) -> float:
    """Largest difference of cumulative energy at steps of 1 USD/MWh, relative to the national total of `a`."""
    top = int(np.ceil(min(np.nanmax(c_a[np.isfinite(c_a)]), 1e4))) + 1
    grid = np.arange(0, top + 1, 1.0)
    total = e_a.sum()
    ia, ib = np.argsort(c_a), np.argsort(c_b)
    ca, cb = np.cumsum(e_a[ia]), np.cumsum(e_b[ib])
    sa = np.searchsorted(c_a[ia], grid, side="right")
    sb = np.searchsorted(c_b[ib], grid, side="right")
    va = np.where(sa > 0, ca[np.maximum(sa - 1, 0)], 0.0)
    vb = np.where(sb > 0, cb[np.maximum(sb - 1, 0)], 0.0)
    return float(np.max(np.abs(va - vb)) / total)


def check(source: RoundSource, iso: str, tech: str, bundle: Path, lines: list[str]) -> bool:
    ok = True
    scen = source.table(iso, "lcoe_modeling", f"lcoe_scenarios_{tech}__0p05.parquet")
    nominal = params_of(scen, "S00")
    if nominal["road_cost_usd_per_km"] != 0 or nominal["transmission_loss_per_km"] != 0:
        lines.append(
            f"{iso} {tech}: the reduced form does not hold (road cost or transmission loss not zero)"
        )
        return False
    config = REPO / "config" / "parameters.json"
    zones = json.loads(config.read_text(encoding="utf-8"))["countries"][iso]["technologies"][tech]
    summary = source.table(
        iso,
        "lcoe_modeling",
        f"lcoe_summary_{tech}__0p05.parquet",
        columns=["cell_id", "member", *SCENARIOS.values()],
    )
    summary["member"] = summary["member"].astype(str)
    # action 3: every cell and member
    potential = source.table(
        iso,
        "technical_potential",
        f"potential_{tech}__central__0p05.parquet",
        columns=["cell_id", "member", "CF"],
    )
    potential["member"] = potential["member"].astype(str)
    cols = ["cell_id", "dist_sub_km"] + (["pvcz_zone"] if tech == "solar" else [])
    cand = source.table(
        iso, "land_eligibility", f"candidates_{tech}__central__0p05.parquet", columns=cols
    )
    if tech == "solar":
        low, high, _ = degradation_bounds(
            cand["pvcz_zone"].to_numpy(), zones["degradation_by_zone"]["zones"]
        )
    else:
        rng = zones["degradation_rate"]["range"]
        low, high = np.full(len(cand), rng["min"]), np.full(len(cand), rng["max"])
    cand = cand.assign(low=low, high=high).set_index("cell_id")
    merged = summary.merge(potential, on=["cell_id", "member"], how="left")
    merged = merged.join(cand[["dist_sub_km", "low", "high"]], on="cell_id")
    worst = {}
    for sid, col in SCENARIOS.items():
        got = lcoe_reduced(
            merged["CF"].to_numpy(),
            merged["dist_sub_km"].to_numpy(),
            merged["low"].to_numpy(),
            merged["high"].to_numpy(),
            params_of(scen, sid),
        )
        ref = merged[col].to_numpy()
        rel = np.abs(got - ref) / np.abs(ref)
        worst[sid] = float(np.nanmax(rel))
    passed = max(worst.values()) <= 1e-6
    ok &= passed
    lines.append(
        f"{iso} {tech} action 3: {len(merged)} cell-members, largest relative difference "
        + ", ".join(f"{k} {v:.2e}" for k, v in worst.items())
        + (" PASS" if passed else " FAIL")
    )
    # action 4: median identity, cells with every member
    members = merged[merged["member"] != REFERENCE_MEMBER]
    counts = members.groupby("cell_id")["member"].nunique()
    full = counts[counts == counts.max()].index
    sub = members[members["cell_id"].isin(full)]
    med_lcoe = sub.groupby("cell_id")["lcoe_nominal"].median()
    cf_med = sub.groupby("cell_id")["CF"].median()
    info = cand.loc[med_lcoe.index]
    at_med = lcoe_reduced(
        cf_med.reindex(med_lcoe.index).to_numpy(),
        info["dist_sub_km"].to_numpy(),
        info["low"].to_numpy(),
        info["high"].to_numpy(),
        nominal,
    )
    d4 = float(np.max(np.abs(at_med - med_lcoe.to_numpy()) / med_lcoe.to_numpy()))
    p4 = d4 <= 1e-6
    ok &= p4
    lines.append(
        f"{iso} {tech} action 4: {len(full)} cells with {counts.max()} members, largest relative difference {d4:.2e}"
        + (" PASS" if p4 else " FAIL")
    )
    # action 5: supply curve from the bins against the curve of the cells
    for scenario in LAND_SCENARIOS:
        frame = scenario_cells(source, iso, tech, scenario, config)
        bins = json.loads((bundle / f"supply_bins_{iso}_{tech}.json").read_text(encoding="utf-8"))
        cols_b = bins["columns"]
        b = pd.DataFrame(bins["rows"], columns=cols_b)
        b = b[b["land_scenario"] == scenario]
        for member, cf in (
            ("m0", frame["cf_m0"].to_numpy()),
            ("median", frame["cf_median"].to_numpy()),
        ):
            usable = np.isfinite(cf) & (cf > 0)
            lc = lcoe_reduced(
                cf[usable],
                frame["dist_sub_km"].to_numpy()[usable],
                frame["degradation_low"].to_numpy()[usable],
                frame["degradation_high"].to_numpy()[usable],
                nominal,
            )
            e_ref = frame["p_mw"].to_numpy()[usable] * HOURS * cf[usable]
            bm = b[b["member"] == member]
            lb = lcoe_reduced(
                bm["cf"].to_numpy(),
                bm["dist_sub_km"].to_numpy(),
                bm["degradation_low"].to_numpy(),
                bm["degradation_high"].to_numpy(),
                nominal,
            )
            e_b = bm["capacity_mw"].to_numpy() * HOURS * bm["cf"].to_numpy()
            gap = curve_gap(e_ref, lc, e_b, lb)
            tot = abs(e_b.sum() - e_ref.sum()) / e_ref.sum()
            p5 = gap <= 0.01
            ok &= p5
            lines.append(
                f"{iso} {tech} action 5 {scenario} {member}: {len(bm)} bins for {usable.sum()} cells, largest gap of cumulative energy "
                f"{gap:.2%} of the national total, total energy differs {tot:.1e}"
                + (" PASS" if p5 else " FAIL")
            )
    # action 5b: the curve of F6 (central, m0)
    curve = source.table(iso, "lcoe_modeling", f"supply_curve_{tech}__0p05.parquet")
    curve["member"] = curve["member"].astype(str)
    c0 = curve[curve["member"] == REFERENCE_MEMBER].sort_values("rank")
    e_f6 = np.diff(np.concatenate([[0.0], c0["cum_E_TWh"].to_numpy()])) * 1e6
    frame = scenario_cells(source, iso, tech, "central", config)
    cf = frame["cf_m0"].to_numpy()
    usable = np.isfinite(cf) & (cf > 0)
    lc = lcoe_reduced(
        cf[usable],
        frame["dist_sub_km"].to_numpy()[usable],
        frame["degradation_low"].to_numpy()[usable],
        frame["degradation_high"].to_numpy()[usable],
        nominal,
    )
    bins = pd.DataFrame(
        json.loads((bundle / f"supply_bins_{iso}_{tech}.json").read_text(encoding="utf-8"))["rows"],
        columns=SUPPLY_COLS,
    )
    bm = bins[(bins["land_scenario"] == "central") & (bins["member"] == "m0")]
    lb = lcoe_reduced(
        bm["cf"].to_numpy(),
        bm["dist_sub_km"].to_numpy(),
        bm["degradation_low"].to_numpy(),
        bm["degradation_high"].to_numpy(),
        nominal,
    )
    e_b = bm["capacity_mw"].to_numpy() * HOURS * bm["cf"].to_numpy()
    gap = curve_gap(e_f6, c0["lcoe_nominal"].to_numpy(), e_b, lb)
    p5b = gap <= 0.01
    ok &= p5b
    lines.append(
        f"{iso} {tech} action 5 against the curve of F6 (central, m0): largest gap {gap:.2%} of the national total"
        + (" PASS" if p5b else " FAIL")
    )
    return ok


SUPPLY_COLS = [
    "land_scenario",
    "member",
    "cf",
    "dist_sub_km",
    "degradation_low",
    "degradation_high",
    "capacity_mw",
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--round", required=True, dest="round_id")
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    source = RoundSource(args.data_dir, args.round_id)
    lines: list[str] = []
    ok = True
    for iso in source.countries:
        for tech in ("solar", "wind"):
            ok &= check(source, iso, tech, args.bundle, lines)
            print(lines[-1], flush=True)
    lines.append("ALL CHECKS PASS" if ok else "SOME CHECK FAILED")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(lines[-1])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
