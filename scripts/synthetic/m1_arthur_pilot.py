"""Screening pilot of Arthur's constant-Moran's-I null for H1 (synthetic fields over the real fleet geometry; NOT a validation of type I error).

    python scripts/synthetic/m1_arthur_pilot.py <ISO> <out_dir> [--reps 50] [--b 199] [--only name1,name2] [--weights queen]

Appends one row per scenario to `arthur_null_<ISO>_<weights>.csv` (checkpoint: scenarios already present are skipped), `arthur_alt_...csv` (power) and
`arthur_diag_...csv` (spatial diagnostics of the first replicate). Fixed seeds, stream `arthur`.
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
import m1_arthur_null as A
import m1_spatial_null as N

STREAM = 4  # independent of the dev / calib / val / final streams
LEVELS = {  # autocorrelation series (exponential covariance; realised Moran's I is reported, nothing is tuned afterwards)
    "L1_range50": ("pilot", dict(family="exp", range_km=50)),
    "L2_range150": ("pilot", dict(family="exp", range_km=150)),
    "L3_range600": ("pilot", dict(family="exp", range_km=600)),
    "L4_range3000": ("pilot", dict(family="exp", range_km=3000)),
}
CORE = [
    "A_stationary_iso",
    "B_anisotropic",
    "C1_trend_only",
    "C_nonstationary",
    "D_multiscale_strong",
    "E_mask_missing",
]
BANDS = (0, 150, 300, 600, 1200, 2400)


def cp(k: int, n: int) -> tuple[float, float]:
    return (
        0.0 if k == 0 else float(beta.ppf(0.025, k, n - k + 1)),
        1.0 if k == n else float(beta.ppf(0.975, k + 1, n - k)),
    )


def semivar(g: N.Geometry, x: np.ndarray) -> dict:
    """Directional semivariances by lag band: 'ns' (|dy| > 2|dx|), 'ew' (|dx| > 2|dy|) and omnidirectional."""
    xy = g.xy[g.valid]
    dy, dx = xy[:, None, 0] - xy[None, :, 0], xy[:, None, 1] - xy[None, :, 1]
    h, gam = np.hypot(dx, dy), 0.5 * (x[:, None] - x[None, :]) ** 2
    iu = np.triu_indices(len(x), 1)
    h, gam, dx, dy = h[iu], gam[iu], np.abs(dx[iu]), np.abs(dy[iu])
    out = {}
    for lo, hi in zip(BANDS[:-1], BANDS[1:], strict=True):
        m = (h >= lo) & (h < hi)
        for nm, sel in (("all", m), ("ns", m & (dy > 2 * dx)), ("ew", m & (dx > 2 * dy))):
            out[f"{nm}_{lo}_{hi}"] = float(gam[sel].mean()) if sel.sum() >= 5 else float("nan")
    return out


def diagnostics(g: N.Geometry, x_obs: np.ndarray, info: dict) -> dict:
    obs = semivar(g, x_obs)
    sur = [semivar(g, s) for s in info["surrogates"]]
    d = {
        "i_target": info["i_target"],
        "i_gap_max_abs": float(np.max(np.abs(info["i_gap"]))),
        "frac_converged": info["frac_converged"],
        "proposals_mean": info["proposals"] / len(info["i_gap"]),
        "marginal_exact": bool(
            all(np.allclose(np.sort(s), np.sort(x_obs)) for s in info["surrogates"])
        ),
        "R_surrogate_mean": float(info["tstar"].mean()),
        "R_surrogate_sd": float(info["tstar"].std()),
    }
    rel, aniso_o, aniso_s = [], [], []
    for k, v in obs.items():
        sv = np.nanmean([s[k] for s in sur])
        if np.isfinite(v) and np.isfinite(sv) and v > 0:
            rel.append(abs(sv - v) / v)
            d[f"sv_rel_diff_{k}"] = float((sv - v) / v)
    d["semivariogram_mean_abs_rel_diff"] = float(np.mean(rel)) if rel else float("nan")
    for lo, hi in ((150, 300), (300, 600), (600, 1200)):
        k1, k2 = f"ew_{lo}_{hi}", f"ns_{lo}_{hi}"
        if np.isfinite(obs[k1]) and np.isfinite(obs[k2]) and obs[k2] > 0:
            aniso_o.append(obs[k1] / obs[k2])
            aniso_s.append(
                np.nanmean([s[k1] for s in sur]) / np.nanmean([s[k2] for s in sur])
            )
    d["anisotropy_ratio_ew_ns_observed"] = float(np.mean(aniso_o)) if aniso_o else float("nan")
    d["anisotropy_ratio_ew_ns_surrogate"] = float(np.mean(aniso_s)) if aniso_s else float("nan")
    return d


def _append(path: Path, row: dict) -> None:
    pd.DataFrame([row]).to_csv(path, mode="a", header=not path.exists(), index=False)


def main(a: argparse.Namespace) -> None:
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tag = f"{a.iso}_{a.weights}"
    files = {k: out / f"arthur_{k}_{tag}.csv" for k in ("null", "alt", "diag")}
    scen = {k: N.NULL_SCENARIOS[k] for k in CORE} | LEVELS
    if a.only:
        scen = {k: v for k, v in scen.items() if k in a.only.split(",")}
    done = set(pd.read_csv(files["null"])["scenario"]) if files["null"].exists() else set()
    for idx, (nm, (_, kw)) in enumerate(scen.items()):
        if nm in done:
            continue
        g = N.load_geometry(a.iso, kw.get("missing", 0.0))
        w, wd = A.grid_weights(g, a.weights)
        reps = a.reps if nm in CORE else a.level_reps
        t0 = time.perf_counter()
        ps, its, conv, gaps, diag, stab = [], [], [], [], None, []
        for r in range(reps):
            rng = np.random.default_rng([N.SEED, STREAM, idx, r])
            x = N.background(g, kw, rng).mean(0)
            p, _, info = A.arthur_p(g, w, x, a.b, rng)
            ps.append(p)
            its.append(info["i_target"])
            conv.append(info["frac_converged"])
            gaps.append(float(np.max(np.abs(info["i_gap"]))))
            if r == 0:
                diag = diagnostics(g, x[g.valid], info)
            if r < 5:  # p-value stability: a second independent set of surrogates for the same data
                p2 = A.arthur_p(g, w, x, a.b, np.random.default_rng([N.SEED, STREAM, 900 + idx, r]))[0]
                stab.append(abs(p - p2))
        ps = np.array(ps)
        k = int((ps < 0.05).sum())
        lo, hi = cp(k, reps)
        row = dict(
            country=a.iso, weights=a.weights, scenario=nm, reps=reps, B=a.b, rejections=k,
            rate=k / reps, ci_lo=lo, ci_hi=hi, p_mean=float(ps.mean()),
            i_target_mean=float(np.mean(its)), i_target_min=float(np.min(its)),
            i_target_max=float(np.max(its)), frac_converged_mean=float(np.mean(conv)),
            max_abs_i_gap=float(np.max(gaps)), p_stability_mean_abs_diff=float(np.mean(stab)),
            sec_per_rep=(time.perf_counter() - t0) / reps,
            **{f"w_{k2}": v for k2, v in wd.items() if k2 != "kind"},
        )
        _append(files["null"], row)
        _append(files["diag"], dict(country=a.iso, weights=a.weights, scenario=nm, **diag))
        print(
            f"{a.iso} {a.weights} {nm}: rate={k}/{reps} I={np.mean(its):.2f} "
            f"conv={np.mean(conv):.2f} sec/rep={row['sec_per_rep']:.1f}",
            flush=True,
        )
        if nm == "A_stationary_iso" and a.power:
            g0 = N.load_geometry(a.iso)
            w0, _ = A.grid_weights(g0, a.weights)
            for mag in (0.5, 1.0):
                pw = []
                for r in range(a.reps):
                    rng = np.random.default_rng([N.SEED, STREAM, 500 + int(mag * 10), r])
                    x = N.background(g0, kw, rng)
                    eff = N.regional_effect(g0, mag, rng, "signs") * x[:, g0.valid].std()
                    pw.append(A.arthur_p(g0, w0, x.mean(0) + eff, a.b, rng)[0])
                k = int((np.array(pw) < 0.05).sum())
                lo, hi = cp(k, a.reps)
                _append(
                    files["alt"],
                    dict(country=a.iso, weights=a.weights, background=nm, effect_kind="signs",
                         effect_sd=mag, reps=a.reps, B=a.b, power=k / a.reps, ci_lo=lo, ci_hi=hi),
                )
                print(f"{a.iso} power signs {mag} SD: {k}/{a.reps}", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("iso")
    ap.add_argument("out")
    ap.add_argument("--reps", type=int, default=50)
    ap.add_argument("--level-reps", type=int, default=20)
    ap.add_argument("--b", type=int, default=199)
    ap.add_argument("--only", default="")
    ap.add_argument("--weights", default="queen")
    ap.add_argument("--no-power", dest="power", action="store_false")
    main(ap.parse_args())
