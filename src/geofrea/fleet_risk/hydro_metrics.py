"""Dimensionless, capacity-based hydro metrics of M1 (METHODOLOGY M-M1-02, OQ-119 option A).

`S_i = delta_dis_i - 1` is the proportional sensitivity of discharge at the plant (`sensitivity_proportional_discharge`). It is a hydrological
sensitivity, not a simulation of the operation of the plant and not a forecast of its generation. `L_i = P_i max(0, -S_i)` is a capacity-weighted
exposure indicator, never MW or MWh of generation lost. With `P_i` in MW it has the unit of capacity (MW of capacity-equivalent exposure), so it is
not dimensionless; the dimensionless form is `l_i = w_i max(0, -S_i)` with the capacity share `w_i = P_i / sum(P)` (`normalized_exposure`).
No reference generation enters any of them.
"""

from __future__ import annotations

import numpy as np

MIN_SIGN_AGREEMENT = (
    2 / 3
)  # U-09 (IPCC AR6 Atlas convention); the unit of agreement is the combination (climate model, hydrological model, SSP)


class MetricError(ValueError):
    """Inputs that do not define the metric (nothing is filled)."""


def sensitivity(delta_dis: np.ndarray) -> np.ndarray:
    """`S = delta_dis - 1`. NaN stays NaN; a negative ratio is not a discharge ratio and raises."""
    d = np.asarray(delta_dis, dtype="float64")
    if np.any(d[np.isfinite(d)] < 0):
        raise MetricError("delta_dis must not be negative")
    return d - 1.0


def exposure(p_mw: np.ndarray, s: np.ndarray) -> np.ndarray:
    """`L_i = P_i max(0, -S_i)`: MW of capacity-equivalent exposure to a discharge reduction (an exposure, not a loss of generation)."""
    return np.asarray(p_mw, dtype="float64") * np.maximum(0.0, -np.asarray(s, dtype="float64"))


def normalized_exposure(p_mw: np.ndarray, s: np.ndarray) -> np.ndarray:
    """Dimensionless `l_i = w_i max(0, -S_i)` with `w_i = P_i / sum(P)` over the plants given (the sum of the capacity share is 1)."""
    p = np.asarray(p_mw, dtype="float64")
    tot = p.sum()
    if tot <= 0:
        raise MetricError("the total capacity must be positive")
    return exposure(p / tot, s)


def weighted_index(p_mw: np.ndarray, s: np.ndarray) -> float:
    """`S_region = sum(P_i S_i) / sum(P_i)` over the plants with a defined S; NaN when there is none."""
    p, s = np.asarray(p_mw, dtype="float64"), np.asarray(s, dtype="float64")
    if p.shape != s.shape:
        raise MetricError("capacity and sensitivity differ in shape")
    if np.any(p < 0):
        raise MetricError("capacity must not be negative")
    ok = np.isfinite(s) & np.isfinite(p)
    if not ok.any() or p[ok].sum() == 0:
        return float("nan")
    return float((p[ok] * s[ok]).sum() / p[ok].sum())


def sign_agreement(
    s_by_combination: np.ndarray, min_share: float = MIN_SIGN_AGREEMENT
) -> tuple[np.ndarray, np.ndarray]:
    """Per plant (column): the sign shared by at least `min_share` of the combinations (rows), or 0 when no sign reaches it.

    Returns (sign, share_of_that_sign). A combination with NaN does not vote; the share is over the combinations that voted.
    """
    s = np.asarray(s_by_combination, dtype="float64")
    if s.ndim != 2:
        raise MetricError("expected a 2-D array (combinations x plants)")
    voted = np.isfinite(s)
    n = voted.sum(axis=0)
    neg = ((s < 0) & voted).sum(axis=0)
    pos = ((s > 0) & voted).sum(axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        sh_neg, sh_pos = neg / n, pos / n
    sign = np.where(sh_neg >= min_share, -1, np.where(sh_pos >= min_share, 1, 0))
    share = np.where(sign == -1, sh_neg, np.where(sign == 1, sh_pos, np.maximum(sh_neg, sh_pos)))
    sign = np.where(n == 0, 0, sign)
    return sign.astype(int), share


def cancellation_index(p_mw: np.ndarray, s: np.ndarray, region: np.ndarray) -> float:
    """H1: `1 - |sum_r P_r S_r| / sum_r |P_r S_r|` over the regions (`P_r S_r = sum_i P_i S_i` of the region): 0 when all regions move the same way,
    towards 1 when regional gains and losses offset each other. No threshold is set here."""
    p, s, r = np.asarray(p_mw, dtype="float64"), np.asarray(s, dtype="float64"), np.asarray(region)
    ok = np.isfinite(s)
    terms = np.array([(p[ok & (r == k)] * s[ok & (r == k)]).sum() for k in np.unique(r[ok])])
    gross = np.abs(terms).sum()
    return float("nan") if gross == 0 else float(1.0 - abs(terms.sum()) / gross)


def gini(x: np.ndarray) -> float:
    """Gini coefficient of non-negative values (H2 concentration); NaN for an empty or all-zero input."""
    v = np.sort(np.asarray(x, dtype="float64"))
    if v.size == 0 or np.any(v < 0):
        raise MetricError("gini needs a non-empty, non-negative input")
    tot = v.sum()
    if tot == 0:
        return float("nan")
    n = v.size
    return float((2 * np.arange(1, n + 1) - n - 1).dot(v) / (n * tot))


def top_share(x: np.ndarray, fraction: float) -> float:
    """Share of the total carried by the largest `ceil(fraction * n)` values (H2). `fraction` has no default: its value is pre-registered (M-F7-14)."""
    if not 0 < fraction <= 1:
        raise MetricError("fraction must be in (0, 1]")
    v = np.sort(np.asarray(x, dtype="float64"))[::-1]
    tot = v.sum()
    if v.size == 0 or tot == 0:
        return float("nan")
    return float(v[: int(np.ceil(fraction * v.size))].sum() / tot)


def exposure_interval(
    p_mw: np.ndarray, s_low: np.ndarray, s_high: np.ndarray
) -> tuple[float, float]:
    """Interval of `sum(P_i max(0, -S_i))` for plants located only at basin level: each plant takes the lowest and the highest S of the candidate
    cells of its basin. No point location is assigned."""
    p = np.asarray(p_mw, dtype="float64")
    lo, hi = np.asarray(s_low, dtype="float64"), np.asarray(s_high, dtype="float64")
    if np.any(lo > hi):
        raise MetricError("lower sensitivity above the upper one")
    return float(exposure(p, hi).sum()), float(exposure(p, lo).sum())
