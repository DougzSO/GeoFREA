"""OQ-128 development pilot of the spatial-null variants (synthetic only; controlled replications; results written, never overwritten).

    python scripts/synthetic/m1_spatial_null_pilot.py dev  <ISO> <out_dir> [--reps 300] [--alt-reps 100] [--b 499]
    python scripts/synthetic/m1_spatial_null_pilot.py val  <ISO> <out_dir> --variants a,b [--reps 200]   # out-of-sample generators, fresh seeds
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import beta

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m1_spatial_null as N

VARIANTS = ["gaussian", "msr", "msr_lin", "msr_quad", "msr_lin_scale", "msr_quad_scale"]
KINDS = ("signs", "aligned", "mixed")  # independent of the trend, collinear with it, half and half
MAGS = (0.25, 0.5, 1.0)  # weak, moderate, strong, in units of the background SD
DEGREE = {"msr_lin": 1, "msr_lin_scale": 1, "msr_quad": 2, "msr_quad_scale": 2}


def cp(k: int, n: int) -> tuple[float, float]:
    """Exact (Clopper-Pearson) 95% interval."""
    return (0.0 if k == 0 else float(beta.ppf(0.025, k, n - k + 1)), 1.0 if k == n else float(beta.ppf(0.975, k + 1, n - k)))


def main(a: argparse.Namespace) -> None:
    stage = N.STAGE["dev"] if a.mode == "dev" else N.STAGE["val"]
    roles = "dev" if a.mode == "dev" else "val"
    variants = a.variants.split(",") if a.variants else VARIANTS
    scen = {k: v for k, v in N.NULL_SCENARIOS.items() if v[0] == roles}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows, alts = [], []
    for meth in variants:
        for idx, (nm, (_, kw)) in enumerate(scen.items()):
            g = N.load_geometry(a.iso, kw.get("missing", 0.0))
            t0 = time.perf_counter()
            ps = np.array([N.one_null_rep(g, kw, meth, a.b, np.random.default_rng([N.SEED, stage, idx, r]))[0] for r in range(a.reps)])
            k = int((ps < 0.05).sum())
            lo, hi = cp(k, a.reps)
            rows.append(dict(country=a.iso, mode=a.mode, method=meth, scenario=nm, reps=a.reps, B=a.b, rejections=k, rate=k / a.reps, ci_lo=lo, ci_hi=hi,
                             p_mean=float(ps.mean()), sec_per_rep=(time.perf_counter() - t0) / a.reps))
            print(rows[-1], flush=True)
        if a.mode == "dev":
            for bg in ("A_stationary_iso", "C_nonstationary"):
                kw = N.NULL_SCENARIOS[bg][1]
                g = N.load_geometry(a.iso)
                for kind in KINDS:
                    for mag in MAGS:
                        ps, cap = [], []
                        for r in range(a.alt_reps):
                            rng = np.random.default_rng([N.SEED, stage, 500 + hash((bg, kind, mag)) % 1000, r])
                            ps.append(N.one_alt_rep(g, kw, mag, kind, meth, a.b, rng)[0])
                        eff = N.regional_effect(g, mag, None, kind)
                        k = int((np.array(ps) < 0.05).sum())
                        lo, hi = cp(k, a.alt_reps)
                        alts.append(dict(country=a.iso, method=meth, background=bg, effect_kind=kind, effect_sd=mag, reps=a.alt_reps, power=k / a.alt_reps,
                                         ci_lo=lo, ci_hi=hi, trend_share_removed=(N.trend_capture(g, eff, DEGREE[meth]) if meth in DEGREE else 0.0)))
                print(meth, "alternatives done", flush=True)
    stamp = f"{a.mode}_{a.iso}"
    pd.DataFrame(rows).to_csv(out / f"null_{stamp}.csv", index=False)
    if alts:
        pd.DataFrame(alts).to_csv(out / f"alt_{stamp}.csv", index=False)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["dev", "val"])
    ap.add_argument("iso")
    ap.add_argument("out")
    ap.add_argument("--reps", type=int, default=300)
    ap.add_argument("--alt-reps", type=int, default=100)
    ap.add_argument("--b", type=int, default=499)
    ap.add_argument("--variants", default="")
    main(ap.parse_args())
