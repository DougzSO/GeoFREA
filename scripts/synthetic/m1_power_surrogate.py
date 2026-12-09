"""Alternative null for H1 (design diagnostic, proposal only): spatial surrogates with the autocorrelation of the observed field.

The approved test moves the hydrological signal among cells, which a spatially autocorrelated field violates. Here the null for the regional coherence
`R` of the ensemble-mean signal is a Gaussian field with an exponential covariance whose range, sill and nugget are fitted to the empirical
semivariogram of the observed cell values (no regional structure beyond what that covariance carries). Same fleet structure and scenarios as
`m1_power_analysis.py`; fixed seeds; no `delta_dis`. It changes nothing in `config/fleet_risk.yaml`.

    python scripts/synthetic/m1_power_surrogate.py BRA <out_dir> [--reps 40]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m1_power_analysis as PA

from geofrea.core import paths as core_paths
from geofrea.fleet_risk import hypotheses as HY

RANGES_KM = (100, 200, 400, 800, 1600, 3200)
N_SUR = 499
ALPHA = 0.05


def _dist(cells: pd.DataFrame) -> np.ndarray:
    lat, lon = np.radians(cells["lat"].to_numpy()), np.radians(cells["lon"].to_numpy())
    return 6371.0 * np.hypot(
        lat[:, None] - lat[None, :], np.cos(lat.mean()) * (lon[:, None] - lon[None, :])
    )


def fit_covariance(d: np.ndarray, v: np.ndarray) -> tuple[float, float, float]:
    """(range_km, sill, nugget) by least squares of the exponential semivariogram on the binned empirical one."""
    iu = np.triu_indices(len(v), 1)
    h, g = d[iu], 0.5 * (v[:, None] - v[None, :])[iu] ** 2
    edges = np.quantile(h, np.linspace(0, 1, 13))
    idx = np.clip(np.digitize(h, edges[1:-1]), 0, 11)
    hb = np.array([h[idx == k].mean() for k in range(12)])
    gb = np.array([g[idx == k].mean() for k in range(12)])
    best = (np.inf, 400.0, float(v.var()), 0.0)
    for r in RANGES_KM:
        x = 1 - np.exp(-hb / r)
        a = np.vstack([x, np.ones_like(x)]).T  # gamma = nugget + sill * x
        coef, *_ = np.linalg.lstsq(a, gb, rcond=None)
        sill, nug = max(coef[0], 1e-9), max(coef[1], 0.0)
        err = float(((a @ np.array([sill, nug]) - gb) ** 2).sum())
        if err < best[0]:
            best = (err, float(r), float(sill), float(nug))
    return best[1], best[2], best[3]


def surrogate_p(p, s_cell_plants, region, cid, cells, rng) -> float:
    """One-sided p of `R` against the fitted spatial surrogates. `s_cell_plants` is the signal of each plant (its cell's value)."""
    val = np.zeros(len(cells))
    val[cid] = s_cell_plants
    d = _dist(cells)
    rng_km, sill, nug = fit_covariance(d, val)
    cov = sill * np.exp(-d / rng_km) + 1e-8 * np.eye(len(cells))
    chol = np.linalg.cholesky(cov)
    obs = HY.regional_coherence(p, s_cell_plants, region)
    null = np.empty(N_SUR)
    for k in range(N_SUR):
        f = (
            val.mean()
            + chol @ rng.standard_normal(len(cells))
            + np.sqrt(nug) * rng.standard_normal(len(cells))
        )
        null[k] = HY.regional_coherence(p, f[cid], region)
    return float((1 + np.sum(null >= obs)) / (1 + N_SUR))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("iso")
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--reps", type=int, default=40)
    a = ap.parse_args(argv)
    import yaml

    repo = Path(__file__).resolve().parents[2]
    name = yaml.safe_load((repo / "config" / "countries.yaml").read_text(encoding="utf-8"))[a.iso][
        "gem_country_name"
    ]
    df = PA.structure(a.iso, name, core_paths.fetched_raw("gem", "").parent)
    rows = []
    for idx, scn in enumerate(
        (
            "null_iid_cells",
            "null_spatial_300km",
            "null_spatial_1000km",
            "null_global_decline",
            "regional_weak",
            "regional_moderate",
            "regional_strong",
        )
    ):
        sc = PA.H1_SCENARIOS[scn]
        rej = 0
        for rep in range(a.reps):
            rng = np.random.default_rng([PA.SEED, 3, idx, rep])
            s = PA.h1_signal(df, sc, rng).mean(axis=0)  # ensemble-mean signal, one value per plant
            cell_codes, cid_plant = np.unique(df["cell"].to_numpy(), return_inverse=True)
            cells = (
                df.groupby("cell").agg(lat=("lat", "mean"), lon=("lon", "mean")).reindex(cell_codes)
            )
            pv = surrogate_p(
                df["capacity_mw"].to_numpy(), s, df["region"].to_numpy(), cid_plant, cells, rng
            )
            rej += pv < ALPHA
        rows.append(
            {
                "scenario": scn,
                "reps": a.reps,
                "n_surrogates": N_SUR,
                "alpha": ALPHA,
                "rate_p_below_alpha": rej / a.reps,
            }
        )
        print(rows[-1], flush=True)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(a.out_dir / "surrogate_null.csv", index=False)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
