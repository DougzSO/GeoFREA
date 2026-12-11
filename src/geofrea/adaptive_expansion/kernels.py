"""Pure kernels of M3: no I/O, no randomness, no solver (DEC-130 to DEC-142).

B0 is a fractional knapsack with one coverage constraint: sort the candidate atoms by (LCOE, atom id) and fill up to the target energy. Rule I is the same
fill on the subset of atoms of favourable regions. At the same covered energy a subset can never be cheaper, so rho >= 1 is a theorem, not a finding.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .contracts import (
    CLASS_ADVERSE,
    CLASS_FAVOURABLE,
    CLASS_INDETERMINATE,
    CLASS_NO_SUPPORT,
    CLASS_UNAVAILABLE,
    H4_NOT_COMPARABLE,
    H4_OK,
    H4_UNCOVERABLE,
    H4_ZERO_GAP,
    NATIVE_NCOLS,
    NATIVE_NROWS,
    NATIVE_STEP_DEG,
    OV_GROSS,
    OV_NET_NOT_EVALUABLE,
    OV_NET_VERIFIED,
    OV_OVERLAP,
    RHO_AUDIT,
    RHO_NOT_APPLICABLE,
    RHO_NOT_EVALUABLE,
    RHO_OK,
    ST_FULL,
    ST_NOT_EVALUABLE,
    ST_PARTIAL,
    ST_UNCOVERABLE,
    ST_ZERO_GAP,
    SUPPORT_OK,
    SUPPORT_OUTSIDE,
)

# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# Atoms and fractional fill
# ---------------------------------------------------------------------------------------------------------------------------------------------------------


def atom_id(technology: str, cell_id: int) -> str:
    """Deterministic atom identifier; the zero padding makes the string order equal the numeric order of the cell id."""
    return f"{technology}:{int(cell_id):012d}"


def eligible_mask(energy: np.ndarray, lcoe: np.ndarray) -> np.ndarray:
    """An atom is a candidate only with positive finite energy and a finite LCOE (F6 writes +inf where the energy is zero)."""
    energy = np.asarray(energy, dtype=float)
    lcoe = np.asarray(lcoe, dtype=float)
    return np.isfinite(energy) & (energy > 0.0) & np.isfinite(lcoe)


def sort_order(lcoe: np.ndarray, keys: np.ndarray) -> np.ndarray:
    """Indices that sort by ascending LCOE and, on ties, by ascending key (the atom identifier): the order is total and deterministic."""
    lcoe = np.asarray(lcoe, dtype=float)
    keys = np.asarray(keys)
    return np.lexsort((keys, lcoe))


@dataclass(frozen=True)
class Fill:
    x: np.ndarray  # fraction of each atom used, input order
    covered: float
    cost: float
    n_used: int
    n_saturated: int
    reachable: float


def fill_fractional(energy, lcoe, keys, target: float, mask=None) -> Fill:
    """Fill the target energy in ascending (LCOE, key) order; the last atom used is taken fractionally.

    `mask` restricts the candidates (rule I). Atoms that are not eligible get x = 0. A target above the reachable energy is filled to the reachable energy.
    """
    energy = np.asarray(energy, dtype=float)
    lcoe = np.asarray(lcoe, dtype=float)
    keys = np.asarray(keys)
    ok = eligible_mask(energy, lcoe)
    if mask is not None:
        ok &= np.asarray(mask, dtype=bool)
    x = np.zeros(energy.shape[0], dtype=float)
    idx = np.flatnonzero(ok)
    reach = float(energy[idx].sum()) if idx.size else 0.0
    tgt = max(0.0, min(float(target), reach))
    if idx.size == 0 or tgt <= 0.0:
        return Fill(x, 0.0, 0.0, 0, 0, reach)
    order = idx[sort_order(lcoe[idx], keys[idx])]
    e = energy[order]
    prev = np.concatenate(([0.0], np.cumsum(e)[:-1]))
    frac = np.clip((tgt - prev) / e, 0.0, 1.0)
    x[order] = frac
    used = energy * x
    cost = float(np.sum(used * np.where(np.isfinite(lcoe), lcoe, 0.0)))
    return Fill(x, float(used.sum()), cost, int((x > 0).sum()), int((x >= 1.0).sum()), reach)


def lexicographic_target(gap: float | None, reachable: float) -> float | None:
    """First maximise the covered energy up to min(gap, reachable); the cost is minimised afterwards by the fill (D8)."""
    if gap is None or not math.isfinite(gap):
        return None
    return max(0.0, min(float(gap), float(reachable)))


def coverage_status(
    gap: float | None, covered: float | None, reachable: float | None, tol: float = 1e-9
) -> str:
    if gap is None or covered is None or reachable is None or not math.isfinite(gap):
        return ST_NOT_EVALUABLE
    if gap <= 0.0:
        return ST_ZERO_GAP
    scale = max(1.0, abs(gap))
    if covered >= gap - tol * scale:
        return ST_FULL
    if covered <= tol * scale:
        return ST_UNCOVERABLE
    return ST_PARTIAL


@dataclass(frozen=True)
class Solution:
    gap: float | None
    target: float | None
    covered: float | None
    uncovered: float | None
    reachable: float | None
    cost: float | None
    n_used: int
    n_saturated: int
    status: str
    x: np.ndarray


def solve(energy, lcoe, keys, gap: float | None, mask=None, tol: float = 1e-9) -> Solution:
    """One solution: lexicographic target, fractional fill, status. The gap may be None (not evaluable)."""
    energy = np.asarray(energy, dtype=float)
    n = energy.shape[0]
    if gap is None or not math.isfinite(gap):
        return Solution(None, None, None, None, None, None, 0, 0, ST_NOT_EVALUABLE, np.zeros(n))
    probe = fill_fractional(energy, lcoe, keys, 0.0, mask)
    target = lexicographic_target(gap, probe.reachable)
    f = fill_fractional(energy, lcoe, keys, target, mask)
    covered = f.covered
    unc = max(0.0, float(gap) - covered)
    return Solution(
        float(gap),
        target,
        covered,
        unc,
        f.reachable,
        f.cost,
        f.n_used,
        f.n_saturated,
        coverage_status(gap, covered, f.reachable, tol),
        f.x,
    )


def cost_at_energy(energy, lcoe, keys, target: float, mask=None) -> tuple[float, float]:
    """B0 cost and covered energy for exactly `target` (capped at the reachable energy)."""
    f = fill_fractional(energy, lcoe, keys, target, mask)
    return f.cost, f.covered


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# Regions, classes and pooling
# ---------------------------------------------------------------------------------------------------------------------------------------------------------


def resolve_region_class(assigned: bool, m2_has_row: bool, m2_class: str | None) -> str:
    """Class of a region for one technology and fleet scenario (D6, D16): never `low risk`, never inferred.

    No M2 row means no eligible plant there (`no_fleet_support`); a row without a class, or a cell outside every region, is `class_unavailable`.
    """
    if not assigned:
        return CLASS_UNAVAILABLE
    if not m2_has_row:
        return CLASS_NO_SUPPORT
    if m2_class in (CLASS_FAVOURABLE, CLASS_ADVERSE, CLASS_INDETERMINATE):
        return m2_class
    return CLASS_UNAVAILABLE


def favourable_mask(region_classes) -> np.ndarray:
    """Rule I admits only atoms whose region is `favourable`; every other class, including the two M3 adds, is excluded (D1, D6)."""
    return np.asarray([c == CLASS_FAVOURABLE for c in region_classes], dtype=bool)


def solve_p0(energy, lcoe, keys, regions, region_gaps: dict, mask=None, tol: float = 1e-9) -> dict:
    """P0: each region covers its own deficit with its own atoms. Returns {region: Solution (indices local to the full arrays)}."""
    energy = np.asarray(energy, dtype=float)
    regions = np.asarray(regions, dtype=object)
    out = {}
    for r, gap in region_gaps.items():
        sel = regions == r
        if mask is not None:
            sel = sel & np.asarray(mask, dtype=bool)
        idx = np.flatnonzero(sel)
        sol = solve(energy[idx], np.asarray(lcoe)[idx], np.asarray(keys)[idx], gap, None, tol)
        x = np.zeros(energy.shape[0])
        x[idx] = sol.x
        out[r] = Solution(
            sol.gap,
            sol.target,
            sol.covered,
            sol.uncovered,
            sol.reachable,
            sol.cost,
            sol.n_used,
            sol.n_saturated,
            sol.status,
            x,
        )
    return out


def solve_p1(
    energy, lcoe, keys, national_gap: float | None, mask=None, tol: float = 1e-9
) -> Solution:
    """P1: national pooling, a copper-plate hypothesis; the whole country is one pool."""
    return solve(energy, lcoe, keys, national_gap, mask, tol)


def implied_transfers(supply: dict, demand: dict) -> list[tuple[str, str, float]]:
    """Diagnostic of the pooled solution: proportional allocation of regional surpluses to regional shortfalls.

    T(r -> s) = surplus_r * shortfall_s / sum(shortfall) with surplus_r = max(0, supply_r - demand_r) and shortfall_s = max(0, demand_s - supply_s).
    It is a convention, not a physical flow. The transferred energy is min(total surplus, total shortfall); the remainder stays unallocated.
    """
    keys = sorted(set(supply) | set(demand))
    sur = {r: max(0.0, supply.get(r, 0.0) - demand.get(r, 0.0)) for r in keys}
    short = {r: max(0.0, demand.get(r, 0.0) - supply.get(r, 0.0)) for r in keys}
    tot_s, tot_d = sum(sur.values()), sum(short.values())
    if tot_s <= 0.0 or tot_d <= 0.0:
        return []
    moved = min(tot_s, tot_d)
    rows = []
    for r in keys:
        if sur[r] <= 0.0:
            continue
        for s in keys:
            if short[s] <= 0.0:
                continue
            rows.append((r, s, moved * (sur[r] / tot_s) * (short[s] / tot_d)))
    return rows


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# rho and H4-B
# ---------------------------------------------------------------------------------------------------------------------------------------------------------


def rho_values(
    cost_i: float | None, cost_b0_same: float | None, covered_i: float | None, tol: float = 1e-9
) -> tuple[float | None, str]:
    """rho = Cost_I / Cost_B0 at the same covered energy. No coverage: not applicable, never infinite. rho < 1 is an implementation error flag."""
    if cost_i is None or cost_b0_same is None or covered_i is None:
        return None, RHO_NOT_EVALUABLE
    if covered_i <= 0.0 or cost_b0_same <= 0.0:
        return None, RHO_NOT_APPLICABLE
    rho = cost_i / cost_b0_same
    if rho < 1.0 - tol:
        return rho, RHO_AUDIT
    return rho, RHO_OK


def share_at_least(values, delta: float) -> float | None:
    """Share of the finite members with rho - 1 >= delta (descriptive grid; no chosen delta)."""
    v = np.asarray([x for x in values if x is not None and math.isfinite(x)], dtype=float)
    if v.size == 0:
        return None
    return float(np.mean(v - 1.0 >= delta))


def h4b_decomposition(
    c_mm: float | None,
    c_mr: float | None,
    c_rm: float | None,
    c_rr: float | None,
    gap: float | None,
    tol: float = 1e-9,
) -> dict:
    """H4-B at equal gap. C(e, c): cost of the same gap with potential e and LCOE c; m is the future member, r the reference m0.

    effect_potential = C(m, r) - C(r, r); effect_cost = C(r, m) - C(r, r); total = C(m, m) - C(r, r); residual = total - both.
    Comparable only when all four combinations cover the gap; a zero gap leaves no unit cost to compare.
    """
    empty = {
        "effect_potential": None,
        "effect_cost": None,
        "interaction_residual": None,
        "total_difference": None,
    }
    if gap is None or not math.isfinite(gap):
        return {"status": H4_NOT_COMPARABLE, **empty}
    if gap <= 0.0:
        return {"status": H4_ZERO_GAP, **empty}
    parts = (c_mm, c_mr, c_rm, c_rr)
    if any(p is None or not math.isfinite(p) for p in parts):
        # the reference (or one combination) cannot cover the gap
        return {"status": H4_UNCOVERABLE if c_mm is None else H4_NOT_COMPARABLE, **empty}
    ep = c_mr - c_rr
    ec = c_rm - c_rr
    tot = c_mm - c_rr
    return {
        "status": H4_OK,
        "effect_potential": ep,
        "effect_cost": ec,
        "interaction_residual": tot - ep - ec,
        "total_difference": tot,
    }


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# Native climate support (D3)
# ---------------------------------------------------------------------------------------------------------------------------------------------------------


def native_support(
    lat: float, lon: float
) -> tuple[tuple[int, ...], tuple[float, ...], str, str | None]:
    """Native 0.5 degree cells (centres at quarter offsets) and bilinear weights behind a 0.05 degree point; ids are row * 720 + col.

    Outside the lattice no extrapolation is made. Returns (ids, weights, status, support_id); the support id joins the sorted ids with nonzero weight.
    """
    fi = (89.75 - float(lat)) / NATIVE_STEP_DEG
    fj = (float(lon) + 179.75) / NATIVE_STEP_DEG
    eps = 1e-9
    if not (-eps <= fi <= NATIVE_NROWS - 1 + eps and -eps <= fj <= NATIVE_NCOLS - 1 + eps):
        return (), (), SUPPORT_OUTSIDE, None
    fi = min(max(fi, 0.0), NATIVE_NROWS - 1.0)
    fj = min(max(fj, 0.0), NATIVE_NCOLS - 1.0)
    i0 = min(math.floor(fi), NATIVE_NROWS - 2)
    j0 = min(math.floor(fj), NATIVE_NCOLS - 2)
    wi, wj = fi - i0, fj - j0
    cand = {
        i0 * NATIVE_NCOLS + j0: (1 - wi) * (1 - wj),
        i0 * NATIVE_NCOLS + j0 + 1: (1 - wi) * wj,
        (i0 + 1) * NATIVE_NCOLS + j0: wi * (1 - wj),
        (i0 + 1) * NATIVE_NCOLS + j0 + 1: wi * wj,
    }
    pairs = sorted((k, w) for k, w in cand.items() if w > 1e-12)
    ids = tuple(k for k, _ in pairs)
    ws = tuple(w for _, w in pairs)
    return ids, ws, SUPPORT_OK, "n" + "-".join(str(k) for k in ids)


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# Fleet versus potential overlap (D5)
# ---------------------------------------------------------------------------------------------------------------------------------------------------------


def overlap_state(
    audit_available: bool, fleet_units_in_cell: int, country_has_unlocated_fleet: bool
) -> str:
    """State of one cell. The potential is always gross; MW are never subtracted from MWh and a point plant never fills a whole cell (D5).

    - audit input missing: `gross_potential`;
    - located units in the cell: `overlap_identified`;
    - no located unit and no unlocated fleet capacity in the country: `net_new_potential_verified`;
    - otherwise the cell may hold capacity that is not located: `net_new_potential_not_evaluable`.
    """
    if not audit_available:
        return OV_GROSS
    if fleet_units_in_cell > 0:
        return OV_OVERLAP
    if country_has_unlocated_fleet:
        return OV_NET_NOT_EVALUABLE
    return OV_NET_VERIFIED


# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# H5 channels (D14)
# ---------------------------------------------------------------------------------------------------------------------------------------------------------


def log_shares(factors: dict) -> tuple[dict, bool]:
    """Exact shares of ln(product of factors) per factor. Returns (shares, positive_domain). Outside the positive domain nothing is decomposed."""
    vals = {k: float(v) for k, v in factors.items()}
    if any((not math.isfinite(v)) or v <= 0.0 for v in vals.values()):
        return {k: float("nan") for k in vals}, False
    logs = {k: math.log(v) for k, v in vals.items()}
    total = sum(logs.values())
    if abs(total) < 1e-15:
        return {k: 0.0 for k in vals}, True
    return {k: v / total for k, v in logs.items()}, True


def isolated_effects(total: float, only_a: float, only_b: float) -> dict:
    """Isolated effects of two drivers plus the interaction residual (relative changes with respect to the reference)."""
    return {"a": only_a, "b": only_b, "interaction": total - only_a - only_b}


def dominant_channel(values: dict) -> str | None:
    """Channel with the largest finite magnitude; ties go to the alphabetically first key (deterministic)."""
    best, best_v = None, -1.0
    for k in sorted(values):
        v = values[k]
        if v is None or not math.isfinite(v):
            continue
        if abs(v) > best_v:
            best, best_v = k, abs(v)
    return best
