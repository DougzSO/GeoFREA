"""Evaluation of H1 and H2 (METHODOLOGY M-F7-14) with rules passed in as parameters.

The statistics are fixed by the methodology; the numbers of a rule (`H1Rule`, `H2Rule`) have no default, because they are pre-registered in `prereg-v2`
and are never set after a result is seen. Without a rule the phase reports the statistics and no decision.

Dimensions. `S_i` is dimensionless; `L_i = P_i max(0, -S_i)` is MW of capacity-equivalent exposure (not dimensionless, not generation lost);
the dimensionless form is `l_i = w_i max(0, -S_i)` with `w_i = P_i / sum(P)`. Both are exposure indicators.

H1 uses the cancellation index and the regional coherence `R` (see `regional_coherence`). The permutation null moves the hydrological signal among
hydrological cells (all plants of a cell stay together, because they share one `delta_dis`); capacities and regions stay with the plants. The
p-value is reported, and it decides H1 only when `P_VALUE_CONFIRMATORY` is true (see its comment). H2 is deterministic: a permutation of S among
plants cannot tell concentration of the exposure from concentration of the capacity, so the benchmark is the capacity of the same plants.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, replace

import numpy as np

from .hydro_metrics import (
    MIN_SIGN_AGREEMENT,
    cancellation_index,
    exposure,
    gini,
    sign_agreement,
    weighted_index,
)

# Whether the permutation p-value is part of the H1 decision. The null exchanges the signal among cells, which a spatially autocorrelated field
# violates, so the test rejects far more often than `alpha` on a field with no regional organisation of the kind H1 claims (design diagnostic:
# `docs/evidence/m1_power/`). While that holds the p-value is a descriptive statistic and `R` is reported as such.
P_VALUE_CONFIRMATORY = False

H1_ALTERNATIVES = {
    "min_region_plants": (3, 5),
    "min_region_capacity_share": (0.05, 0.10),
    "min_cancellation": (0.10, 0.20),
}
H2_ALTERNATIVES = {
    "top_fraction": (0.10, 0.20),
    "min_plants": (10, 20),
    "min_top_share": (0.50, 0.60),
    "min_excess_over_capacity": (0.10, 0.20),
}


@dataclass(frozen=True)
class H1Rule:
    """Regions count only with `min_region_plants` plants and `min_region_capacity_share` of the capacity of the reliable plants of the country. H1
    is supported when a region has a robust negative and another a robust positive sign (2/3 of the combinations agree, U-09), the cancellation index
    is at least `min_cancellation` in 2/3 of the combinations and, when the p-value is confirmatory, the coherence beats the cell-permutation null
    (one-sided p below `alpha`) in 2/3 of the combinations. The combinations share models: the 2/3 rule is an ensemble agreement rule, not a count of
    independent observations."""

    min_region_plants: int
    min_region_capacity_share: float
    min_cancellation: float
    alpha: float
    n_perm: int
    seed: int


@dataclass(frozen=True)
class H2Rule:
    """Population: plants with a robust negative sign and a reliable association, at least `min_plants` of them. The `ceil(top_fraction * N)` plants
    with the largest `L_i` carry at least `min_top_share` of the exposure and their share of the capacity of the population is lower by at least
    `min_excess_over_capacity`, in 2/3 of the combinations (U-09). Fewer plants than `min_plants`, or no exposure, is `not_evaluable`."""

    top_fraction: float
    min_plants: int
    min_top_share: float
    min_excess_over_capacity: float


def _validate(rule: H1Rule) -> None:
    if not 0 < rule.alpha < 1 or rule.n_perm < 1:
        raise ValueError("alpha must be in (0, 1) and n_perm positive")


def region_matrix(
    p: np.ndarray, s: np.ndarray, region: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """(regions, matrix combinations x regions of `S_region`)."""
    regs = np.unique(region)
    m = np.array(
        [
            [weighted_index(p[region == r], s[c][region == r]) for r in regs]
            for c in range(s.shape[0])
        ]
    )
    return regs, m


def regional_coherence(p: np.ndarray, s: np.ndarray, region: np.ndarray) -> float:
    """`R = sum_r |sum_{i in r} P_i S_i| / sum_i P_i |S_i|` in [0, 1]: 1 when every region moves one way, lower when the plants of a region offset
    each other. The cancellation index is `1 - |sum_r T_r| / sum_r |T_r|` with `T_r = sum_{i in r} P_i S_i`: 0 when all regions move the same way,
    towards 1 when regional gains and losses offset each other."""
    p, s, region = np.asarray(p, float), np.asarray(s, float), np.asarray(region)
    ok = np.isfinite(s)
    gross = (p[ok] * np.abs(s[ok])).sum()
    if gross == 0:
        return float("nan")
    return float(
        sum(
            abs((p[ok & (region == r)] * s[ok & (region == r)]).sum())
            for r in np.unique(region[ok])
        )
        / gross
    )


def _p_upper(obs: float, null: np.ndarray) -> float:
    """One-sided permutation p-value with the +1 correction (never exactly zero)."""
    return float((1 + np.sum(null >= obs)) / (1 + null.size))


def _cell_index(cell: np.ndarray | None, n: int) -> tuple[np.ndarray, int]:
    """Integer id of the hydrological cell of each plant; with no cell given every plant is its own cell."""
    if cell is None:
        return np.arange(n), n
    _, inv = np.unique(np.asarray(cell).astype(str), return_inverse=True)
    return inv, int(inv.max()) + 1 if n else 0


def cell_permutation_pvalues(
    p: np.ndarray,
    s: np.ndarray,
    region: np.ndarray,
    cell: np.ndarray | None,
    n_perm: int,
    seed: int,
) -> np.ndarray:
    """One-sided p-value of `R` per combination under the null that moves the signal of a cell to another cell. Plants of a cell keep the same value
    (they share one `delta_dis`); cells without a defined value do not move."""
    p, s, region = np.asarray(p, float), np.asarray(s, float), np.asarray(region)
    ncomb, n = s.shape
    cid, ncell = _cell_index(cell, n)
    onehot = (region[:, None] == np.unique(region)[None, :]).astype(float)  # plants x regions
    rng = np.random.default_rng(seed)
    pv = np.full(ncomb, np.nan)
    for c in range(ncomb):
        coh = regional_coherence(p, s[c], region)
        if not np.isfinite(coh):
            continue
        val = np.full(ncell, np.nan)
        val[cid] = s[c]  # plants of one cell hold one value
        fin = np.flatnonzero(np.isfinite(val))
        if fin.size < 2:
            continue
        perms = np.argsort(rng.random((n_perm, fin.size)), axis=1)  # one permutation per row
        moved = np.tile(val, (n_perm, 1))
        moved[:, fin] = val[fin][perms]
        sp = np.nan_to_num(moved[:, cid], nan=0.0)  # plants of a cell without value carry nothing
        gross = (np.abs(sp) * p).sum(axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            null = np.abs((sp * p) @ onehot).sum(axis=1) / gross
        pv[c] = _p_upper(coh, null[np.isfinite(null)])
    return pv


def _h1_decide(st: dict, rule: H1Rule, confirmatory: bool) -> dict:
    elig = (st["n_in"] >= rule.min_region_plants) & (
        st["capacity_share"] >= rule.min_region_capacity_share
    )
    sign = sign_agreement(st["s_region"][:, elig])[0] if elig.any() else np.zeros(0, int)
    has_neg, has_pos = bool((sign == -1).any()), bool((sign == 1).any())
    pv = st["p_values"]
    voted = np.isfinite(pv)
    share = float((pv[voted] < rule.alpha).mean()) if voted.any() else float("nan")
    c_obs = st["cancellation"]
    c_ok = np.isfinite(c_obs)
    share_c = float((c_obs[c_ok] >= rule.min_cancellation).mean()) if c_ok.any() else float("nan")
    p_ok = (voted.any() and share >= MIN_SIGN_AGREEMENT) if confirmatory else True
    supported = bool(
        has_neg and has_pos and share_c >= MIN_SIGN_AGREEMENT and p_ok
    )  # NaN share_c compares False
    return {
        "eligible_regions": st["regs"][elig],
        "robust_sign": dict(zip(st["regs"][elig].tolist(), sign.tolist(), strict=True)),
        "share_combinations_significant": share,
        "share_combinations_cancellation": share_c,
        "robust_negative_and_positive": has_neg and has_pos,
        "decision": "supported" if supported else "not_supported",
    }


def h1_statistics(
    p: np.ndarray, s: np.ndarray, region: np.ndarray, cell: np.ndarray | None, rule: H1Rule | None
) -> dict:
    p, s, region = np.asarray(p, float), np.asarray(s, float), np.asarray(region)
    regs, rm = region_matrix(p, s, region)
    st = {
        "regs": regs,
        "s_region": rm,
        "cancellation": np.array([cancellation_index(p, s[c], region) for c in range(s.shape[0])]),
        "coherence": np.array([regional_coherence(p, s[c], region) for c in range(s.shape[0])]),
        "capacity_share": np.array([p[region == r].sum() for r in regs]) / p.sum(),
        "n_in": np.array([(region == r).sum() for r in regs]),
    }
    if rule is not None:
        _validate(rule)
        st["p_values"] = cell_permutation_pvalues(p, s, region, cell, rule.n_perm, rule.seed)
    return st


def evaluate_h1(
    p: np.ndarray,
    s: np.ndarray,
    region: np.ndarray,
    rule: H1Rule | None,
    cell: np.ndarray | None = None,
    confirmatory: bool | None = None,
) -> dict:
    """H1 statistics per combination and, with a rule, the decision and its sensitivity to the alternative thresholds. `s` is combinations x plants."""
    conf = P_VALUE_CONFIRMATORY if confirmatory is None else confirmatory
    st = h1_statistics(p, s, region, cell, rule)
    out: dict = {
        "regions": st["regs"],
        "s_region": st["s_region"],
        "cancellation": st["cancellation"],
        "coherence": st["coherence"],
        "capacity_share": st["capacity_share"],
    }
    if rule is None:
        return {**out, "decision": "not_evaluated"}
    main = _h1_decide(st, rule, conf)
    alts = {}
    for n, sh, ca in itertools.product(*H1_ALTERNATIVES.values()):
        r = replace(rule, min_region_plants=n, min_region_capacity_share=sh, min_cancellation=ca)
        alts[f"plants={n};share={sh};cancellation={ca}"] = _h1_decide(st, r, conf)["decision"]
    verdicts = set(alts.values()) | {main["decision"]}
    return {
        **out,
        **main,
        "p_values": st["p_values"],
        "p_value_role": "confirmatory" if conf else "descriptive",
        "evidential_status": "confirmatory" if conf else "descriptive_not_confirmatory",
        "alternatives": alts,
        "classification": _classify(verdicts, main["decision"]),
    }


def _classify(verdicts: set[str], main: str) -> str:
    if len(verdicts) > 1:
        return "threshold_sensitive"
    return f"robust_{main}"


def _h2_core(p: np.ndarray, s: np.ndarray, neg: np.ndarray, rule: H2Rule) -> dict:
    """Per combination: share of exposure and of capacity of the top plants of the negative population (NaN when the exposure is zero)."""
    ncomb = s.shape[0]
    ts, tc = np.full(ncomb, np.nan), np.full(ncomb, np.nan)
    for c in range(ncomb):
        ex = exposure(p[neg], s[c][neg])
        ok = np.isfinite(ex)
        if not ok.any() or ex[ok].sum() == 0:
            continue
        e, cap = ex[ok], p[neg][ok]
        k = int(np.ceil(rule.top_fraction * e.size))
        top = np.argsort(-e, kind="stable")[:k]
        ts[c], tc[c] = e[top].sum() / e.sum(), cap[top].sum() / cap.sum()
    return {"ts": ts, "tc": tc}


def _h2_decide(p: np.ndarray, s: np.ndarray, neg: np.ndarray, rule: H2Rule) -> dict:
    if not 0 < rule.top_fraction <= 1:
        raise ValueError("top_fraction must be in (0, 1]")
    if neg.size < rule.min_plants:
        return {"decision": "not_evaluable", "reason": "too_few_robust_negative_plants"}
    core = _h2_core(p, s, neg, rule)
    ts, tc = core["ts"], core["tc"]
    voted = np.isfinite(ts)
    if not voted.any():
        return {"decision": "not_evaluable", "reason": "no_exposure", **core}
    holds = (ts >= rule.min_top_share) & (ts - tc >= rule.min_excess_over_capacity)
    share = float(holds[voted].mean())
    return {
        **core,
        "share_combinations_holding": share,
        "decision": "supported" if share >= MIN_SIGN_AGREEMENT else "not_supported",
    }


def evaluate_h2(p: np.ndarray, s: np.ndarray, region: np.ndarray, rule: H2Rule | None) -> dict:
    """H2 statistics and, with a rule, the decision and its sensitivity. Among the plants with a robust negative sign: Gini of `L_i`, Gini of `L`
    by region and, for a fraction `f`, the share of `L` carried by the top `f` of the plants (ranked by `L_i`) and the share of the capacity of the
    population carried by those same plants."""
    p, s, region = np.asarray(p, float), np.asarray(s, float), np.asarray(region)
    sign, _ = sign_agreement(s)
    neg = np.flatnonzero(sign == -1)
    ncomb = s.shape[0]
    nan = np.full(ncomb, np.nan)
    gp, gr = nan.copy(), nan.copy()
    for c in range(ncomb if neg.size else 0):
        ex = exposure(p[neg], s[c][neg])
        ok = np.isfinite(ex)
        if not ok.any():
            continue
        gp[c] = gini(ex[ok])
        by_region = [ex[ok][region[neg][ok] == r].sum() for r in np.unique(region[neg][ok])]
        gr[c] = gini(np.array(by_region))
    out: dict = {
        "n_robust_negative": int(neg.size),
        "robust_negative_index": neg,
        "gini_plants": gp,
        "gini_regions": gr,
        "top_share_exposure": nan.copy(),
        "top_share_capacity": nan.copy(),
    }
    if rule is None:
        return {**out, "decision": "not_evaluated"}
    main = _h2_decide(p, s, neg, rule)
    if "ts" in main:
        out["top_share_exposure"], out["top_share_capacity"] = main.pop("ts"), main.pop("tc")
    alts = {}
    for f, n, sh, ex_ in itertools.product(*H2_ALTERNATIVES.values()):
        r = H2Rule(f, n, sh, ex_)
        d = _h2_decide(p, s, neg, r)["decision"]
        alts[f"fraction={f};plants={n};share={sh};excess={ex_}"] = d
    verdicts = set(alts.values()) | {main["decision"]}
    return {
        **out,
        **main,
        "alternatives": alts,
        "classification": _classify(verdicts, main["decision"]),
    }
