"""Design diagnostic of H1 and H2 (M1): false-positive rate and power on synthetic signals over the REAL FLEET STRUCTURE only.

Used from the data: number of plants, capacity, subnational region and 0.5-degree hydrological cell of the hydro plants with exact coordinates of
one country (read-only GEM canonical table). No `delta_dis`, no hydrology output and no empirical M1 result is read; the signals are simulated.
The rules are the ones registered in `config/fleet_risk.yaml`; this script never changes them. Seeds are fixed and written to the output.

    python scripts/synthetic/m1_power_analysis.py BRA <out_dir> [--reps 100]

Writes `scenarios.csv` (one row per scenario) and `summary.json` (structure, seeds, timing). It is a design diagnostic, not evidence for H1 or H2.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from geofrea.core import paths as core_paths
from geofrea.fleet_risk import hypotheses as HY
from geofrea.fleet_risk.config import load_config
from geofrea.fleet_risk.plants import load_hydro_plants, read_units

SEED = 20261209

# Historical cell-permutation p-value of the earlier H1 design (alpha, permutations and seed as registered in docs/evidence/m1_power/summary.json).
# The operational code no longer computes any p-value (DEC-116); this local copy only keeps the power analysis reproducible as evidence.
LEGACY_ALPHA, LEGACY_N_PERM, LEGACY_SEED = 0.05, 999, 20261209


def _legacy_cell_pvalues(p, s, region, cell) -> np.ndarray:
    """One-sided permutation p-value of the regional coherence `R` per combination, moving the signal of a hydrological cell to another cell."""
    ncomb = s.shape[0]
    _, cid = np.unique(np.asarray(cell).astype(str), return_inverse=True)
    ncell = int(cid.max()) + 1
    onehot = (region[:, None] == np.unique(region)[None, :]).astype(float)
    rng = np.random.default_rng(LEGACY_SEED)
    pv = np.full(ncomb, np.nan)
    for c in range(ncomb):
        coh = HY.regional_coherence(p, s[c], region)
        if not np.isfinite(coh):
            continue
        val = np.full(ncell, np.nan)
        val[cid] = s[c]
        fin = np.flatnonzero(np.isfinite(val))
        if fin.size < 2:
            continue
        perms = np.argsort(rng.random((LEGACY_N_PERM, fin.size)), axis=1)
        moved = np.tile(val, (LEGACY_N_PERM, 1))
        moved[:, fin] = val[fin][perms]
        sp = np.nan_to_num(moved[:, cid], nan=0.0)
        gross = (np.abs(sp) * p).sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            null = np.abs((sp * p) @ onehot).sum(axis=1) / gross
        null = null[np.isfinite(null)]
        pv[c] = (1 + np.sum(null >= coh)) / (1 + null.size)
    return pv


def _legacy_confirmatory(out: dict, pv: np.ndarray) -> bool:
    voted = np.isfinite(pv)
    share = float((pv[voted] < LEGACY_ALPHA).mean()) if voted.any() else float("nan")
    return bool(out["decision"] == "supported" and voted.any() and share >= HY.MIN_SIGN_AGREEMENT)

NCOMB = 45  # 3 hydrological models x 5 climate models x 3 SSPs; the combinations share the field (ensemble agreement, not independence)
MEMBER_SD = 0.03  # spread among combinations around the common signal
CELL_DEG = 0.5


def _gadm_regions(iso: str, plants: pd.DataFrame, raw: Path) -> pd.DataFrame:
    """Replace the region by the GADM level-1 unit of the point (the operational rule, DEC-117); a plant outside every polygon becomes `unknown`."""
    import yaml

    from geofrea.fleet_risk.regions import assign_regions, read_region_polygons

    repo = Path(__file__).resolve().parents[2]
    sha = yaml.safe_load((repo / "config" / "countries.yaml").read_text(encoding="utf-8"))[iso]["gadm_level0_sha256"]
    out = assign_regions(plants, read_region_polygons(iso, raw, 1, sha))
    return out.drop(columns=["region_gem", "region_gid", "region_status"])


def structure(iso: str, name: str, raw: Path) -> pd.DataFrame:
    units = read_units(raw / "gem_canonical_v2")
    plants, _ = load_hydro_plants(units, iso, name)
    plants = plants[plants["location_accuracy"].astype(str).str.lower().eq("exact")].copy()
    if os.environ.get("M1_REGION_SOURCE", "gem").lower() == "gadm":  # opt-in (DEC-117); the default stays the historical GEM label
        plants = _gadm_regions(iso, plants, raw)
    plants["region"] = plants["region"].fillna("unknown") if "region" in plants else "unknown"
    plants["cell"] = (
        np.floor(plants["lat"] / CELL_DEG).astype(int).astype(str)
        + "_"
        + np.floor(plants["lon"] / CELL_DEG).astype(int).astype(str)
    )
    return plants[["capacity_mw", "lat", "lon", "region", "cell"]].reset_index(drop=True)


def _grf(cells: pd.DataFrame, range_km: float, rng: np.random.Generator) -> np.ndarray:
    """Unit-variance Gaussian field with exponential covariance on the cell centres."""
    lat, lon = np.radians(cells["lat"].to_numpy()), np.radians(cells["lon"].to_numpy())
    d = 6371.0 * np.hypot(
        lat[:, None] - lat[None, :], np.cos(lat.mean()) * (lon[:, None] - lon[None, :])
    )
    cov = np.exp(-d / range_km) + 1e-8 * np.eye(len(cells))
    return np.linalg.cholesky(cov) @ rng.standard_normal(len(cells))


def _regional_signs(df: pd.DataFrame) -> dict:
    cap = df.groupby("region")["capacity_mw"].sum().sort_values(ascending=False)
    return {r: (1.0 if i % 2 == 0 else -1.0) for i, r in enumerate(cap.index)}


def h1_signal(df: pd.DataFrame, scenario: dict, rng: np.random.Generator) -> np.ndarray:
    """Combinations x plants. Cell-level signal: regional effect + spatial field + iid cell noise, then member spread."""
    cells = df.groupby("cell").agg(
        lat=("lat", "mean"), lon=("lon", "mean"), region=("region", "first")
    )
    sign = _regional_signs(df)
    base = np.array([scenario.get("h", 0.0) * sign[r] for r in cells["region"]])
    base = base + scenario.get("shift", 0.0)
    if scenario.get("spatial_sd", 0) > 0:
        base = base + scenario["spatial_sd"] * _grf(cells, scenario["range_km"], rng)
    base = base + scenario.get("cell_sd", 0.0) * rng.standard_normal(len(cells))
    field = pd.Series(base, index=cells.index)
    s_cell = field.reindex(df["cell"]).to_numpy()
    return s_cell[None, :] + MEMBER_SD * rng.standard_normal((NCOMB, len(df)))


def h2_signal(df: pd.DataFrame, scenario: dict, rng: np.random.Generator) -> np.ndarray:
    n = len(df)
    s = np.full(n, scenario.get("base", -0.10))
    if scenario.get("lognormal_sd"):  # broad but unorganised exposures: S = -exp(N(log 0.1, sd))
        s = -np.exp(np.log(0.10) + scenario["lognormal_sd"] * rng.standard_normal(n)).clip(max=0.95)
    k = round(scenario.get("hot_fraction", 0.0) * n)
    if k:
        s[rng.choice(n, k, replace=False)] = scenario["hot_s"]
    return s[None, :] + 0.02 * rng.standard_normal((NCOMB, n))


H1_SCENARIOS = {
    "null_iid_cells": {"cell_sd": 0.05},
    "null_spatial_300km": {"spatial_sd": 0.08, "range_km": 300},
    "null_spatial_1000km": {"spatial_sd": 0.08, "range_km": 1000},
    "null_global_decline": {"shift": -0.10, "cell_sd": 0.03},
    "regional_weak": {"h": 0.05, "cell_sd": 0.05},
    "regional_moderate": {"h": 0.10, "cell_sd": 0.05},
    "regional_strong": {"h": 0.20, "cell_sd": 0.05},
    "regional_strong_coverage25": {"h": 0.20, "cell_sd": 0.05, "coverage": 0.25},
    "regional_strong_coverage50": {"h": 0.20, "cell_sd": 0.05, "coverage": 0.50},
}
H2_SCENARIOS = {
    "null_equal_sensitivity": {},
    "null_equal_sensitivity_coverage25": {"coverage": 0.25},
    "null_lognormal_sd1": {"lognormal_sd": 1.0},
    "conc_weak": {"base": -0.05, "hot_fraction": 0.40, "hot_s": -0.15},
    "conc_moderate": {"base": -0.03, "hot_fraction": 0.20, "hot_s": -0.40},
    "conc_strong": {"base": -0.02, "hot_fraction": 0.05, "hot_s": -0.90},
    "conc_strong_coverage25": {
        "base": -0.02,
        "hot_fraction": 0.05,
        "hot_s": -0.90,
        "coverage": 0.25,
    },
}


def _subsample(df: pd.DataFrame, scenario: dict, rng: np.random.Generator) -> pd.DataFrame:
    cov = scenario.get("coverage", 1.0)
    if cov >= 1.0:
        return df
    return df.iloc[
        np.sort(rng.choice(len(df), max(2, round(cov * len(df))), replace=False))
    ].reset_index(drop=True)


def run(df: pd.DataFrame, rule1: HY.H1Rule, rule2: HY.H2Rule, reps: int) -> list[dict]:
    rows = []
    for idx, (name, sc) in enumerate(H1_SCENARIOS.items()):
        t0, tally = time.perf_counter(), {"supported": 0, "conf": 0, "sens": 0}
        for rep in range(reps):
            rng = np.random.default_rng([SEED, 1, idx, rep])
            d = _subsample(df, sc, rng)
            s = h1_signal(d, sc, rng)
            p, region, cell = (
                d["capacity_mw"].to_numpy(),
                d["region"].to_numpy(),
                d["cell"].to_numpy(),
            )
            out = HY.evaluate_h1(p, s, region, rule1)
            tally["supported"] += out["decision"] == "supported"
            tally["conf"] += _legacy_confirmatory(out, _legacy_cell_pvalues(p, s, region, cell))
            tally["sens"] += out["classification"] == "threshold_sensitive"
        rows.append(
            {
                "hypothesis": "H1",
                "scenario": name,
                "n_plants_mean": len(df) * sc.get("coverage", 1.0),
                "reps": reps,
                "rate_supported_descriptive_rule": tally["supported"] / reps,
                "rate_supported_with_p_value": tally["conf"] / reps,
                "rate_threshold_sensitive": tally["sens"] / reps,
                "seconds_per_rep": (time.perf_counter() - t0) / reps,
            }
        )
        print(rows[-1], flush=True)
    for idx, (name, sc) in enumerate(H2_SCENARIOS.items()):
        t0, tally = time.perf_counter(), {"supported": 0, "not_evaluable": 0, "sens": 0}
        for rep in range(reps):
            rng = np.random.default_rng([SEED, 2, idx, rep])
            d = _subsample(df, sc, rng)
            s = h2_signal(d, sc, rng)
            out = HY.evaluate_h2(d["capacity_mw"].to_numpy(), s, d["region"].to_numpy(), rule2)
            tally["supported"] += out["decision"] == "supported"
            tally["not_evaluable"] += out["decision"] == "not_evaluable"
            tally["sens"] += out["classification"] == "threshold_sensitive"
        rows.append(
            {
                "hypothesis": "H2",
                "scenario": name,
                "n_plants_mean": len(df) * sc.get("coverage", 1.0),
                "reps": reps,
                "rate_supported_descriptive_rule": tally["supported"] / reps,
                "rate_not_evaluable": tally["not_evaluable"] / reps,
                "rate_threshold_sensitive": tally["sens"] / reps,
                "seconds_per_rep": (time.perf_counter() - t0) / reps,
            }
        )
        print(rows[-1], flush=True)
    return rows


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("iso")
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--reps", type=int, default=100)
    ap.add_argument(
        "--name", default=None, help="GEM country name (default: read from config/countries.yaml)"
    )
    a = ap.parse_args(argv)
    repo = Path(__file__).resolve().parents[2]
    import yaml

    name = (
        a.name
        or yaml.safe_load((repo / "config" / "countries.yaml").read_text(encoding="utf-8"))[a.iso][
            "gem_country_name"
        ]
    )
    cfg = load_config(repo / "config" / "fleet_risk.yaml")
    raw = core_paths.fetched_raw("gem", "").parent
    df = structure(a.iso, name, raw)
    r1, r2 = HY.H1Rule(**cfg.h1.model_dump()), HY.H2Rule(**cfg.h2.model_dump())
    rows = run(df, r1, r2, a.reps)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(a.out_dir / "scenarios.csv", index=False)
    reg = df.groupby("region")["capacity_mw"].agg(["size", "sum"])
    summary = {
        "country": a.iso,
        "seed": SEED,
        "reps": a.reps,
        "combinations": NCOMB,
        "member_sd": MEMBER_SD,
        "cell_deg": CELL_DEG,
        "n_plants": len(df),
        "capacity_mw": float(df["capacity_mw"].sum()),
        "n_cells": int(df["cell"].nunique()),
        "plants_per_cell_max": int(df.groupby("cell").size().max()),
        "n_regions": len(reg),
        "regions_eligible_h1": int(
            (
                (reg["size"] >= r1.min_region_plants)
                & (reg["sum"] / reg["sum"].sum() >= r1.min_region_capacity_share)
            ).sum()
        ),
        "top20pct_capacity_share": float(
            df["capacity_mw"].nlargest(int(np.ceil(0.2 * len(df)))).sum() / df["capacity_mw"].sum()
        ),
        "rules": {"h1": cfg.h1.model_dump(), "h2": cfg.h2.model_dump()},
        "scenarios": {"h1": H1_SCENARIOS, "h2": H2_SCENARIOS},
        "data_used": "plants, capacity, region, 0.5 degree cell of the hydro plants with exact coordinates; no delta_dis",
    }
    (a.out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
