"""Pure kernels of M2 (`supply_gap`): reference energy, energy variation, aggregates, robust regional class, gap coverage and cost ratio.

`E_ref,i = P_i CF_m0,i H` (MWh/yr, `P_i` in MW, `H = 8760` h) is a modelled annual energy of a static counterfactual unit, not an observed or forecast generation.
`dE_i,m = E_ref,i S_i,m` is the equivalent energy variation under member `m`: the sensitivity `S_i` of M1 applied to the reference energy. The kernels fill nothing:
an input that is missing or out of range gives NaN, and a sum states how many units had a value.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from geofrea.fleet_risk.hydro_metrics import MIN_SIGN_AGREEMENT, sign_agreement, weighted_index

from .contracts import CLASS_ADVERSE, CLASS_FAVOURABLE, CLASS_INDETERMINATE

MWH_PER_TWH = 1.0e6


class KernelError(ValueError):
    """Inputs that do not define the quantity (nothing is filled)."""


def to_twh(mwh: float) -> float:
    """MWh -> TWh."""
    return float(mwh) / MWH_PER_TWH


def reference_energy_mwh(p_mw: np.ndarray, cf: np.ndarray, hours: float) -> np.ndarray:
    """`E_ref = P CF H` in MWh/yr. A capacity factor that is not finite or lies outside [0, 1] gives NaN (the unit has no reference energy); a negative
    capacity or a non-positive number of hours raises."""
    p = np.asarray(p_mw, dtype="float64")
    c = np.asarray(cf, dtype="float64")
    if p.shape != c.shape:
        raise KernelError("capacity and capacity factor differ in shape")
    if not hours > 0:
        raise KernelError("hours per year must be positive")
    if np.any(p[np.isfinite(p)] < 0):
        raise KernelError("capacity must not be negative")
    valid = np.isfinite(c) & (c >= 0.0) & (c <= 1.0) & np.isfinite(p)
    return np.where(valid, p * c * hours, np.nan)


def energy_variation_mwh(e_ref_mwh: np.ndarray, s: np.ndarray) -> np.ndarray:
    """`dE = E_ref S`. NaN where either is NaN. `S < -1` is not a physical relative change of a non-negative quantity and raises."""
    e = np.asarray(e_ref_mwh, dtype="float64")
    s_ = np.asarray(s, dtype="float64")
    if e.shape != s_.shape:
        raise KernelError("reference energy and sensitivity differ in shape")
    if np.any(s_[np.isfinite(s_)] < -1.0 - 1e-12):
        raise KernelError("a relative change below -1 is not defined for a non-negative quantity")
    return e * s_


def gross_split(delta_e: np.ndarray) -> tuple[float, float, float, int]:
    """`(gross_loss, gross_gain, net, n)` of the defined values: `loss = sum(max(0, -dE))`, `gain = sum(max(0, dE))`, `net = gain - loss`. Losses and gains
    are non-negative magnitudes and are never netted before they are reported."""
    d = np.asarray(delta_e, dtype="float64")
    d = d[np.isfinite(d)]
    loss = float(np.maximum(0.0, -d).sum())
    gain = float(np.maximum(0.0, d).sum())
    return loss, gain, gain - loss, int(d.size)


def deficit(delta_e_net: float) -> float:
    """`max(0, -dE_net)`: the deficit of an aggregate whose net change is `delta_e_net`. NaN stays NaN."""
    return float("nan") if not math.isfinite(delta_e_net) else max(0.0, -float(delta_e_net))


def region_class(s_region_by_member: np.ndarray) -> tuple[str, float, float]:
    """Class of a region from its capacity-weighted index over the members (U-09, DEC-128): `favourable` when at least 2/3 of the members that voted are
    positive, `adverse` when at least 2/3 are negative, else `indeterminate` (no robust sign). Returns (class, share_negative, share_positive). A region with
    no member that voted is `indeterminate` and never `low risk`."""
    s = np.asarray(s_region_by_member, dtype="float64").reshape(-1, 1)
    sign, _ = sign_agreement(s, MIN_SIGN_AGREEMENT)
    voted = np.isfinite(s[:, 0])
    n = int(voted.sum())
    neg = float(((s[:, 0] < 0) & voted).sum() / n) if n else float("nan")
    pos = float(((s[:, 0] > 0) & voted).sum() / n) if n else float("nan")
    label = {-1: CLASS_ADVERSE, 1: CLASS_FAVOURABLE, 0: CLASS_INDETERMINATE}[int(sign[0])]
    return label, neg, pos


def robust_sign(net_by_member: np.ndarray) -> tuple[int, float, float]:
    """`(sign, share_negative, share_positive)` of the net national change over the members (U-09)."""
    d = np.asarray(net_by_member, dtype="float64").reshape(-1, 1)
    sign, _ = sign_agreement(d, MIN_SIGN_AGREEMENT)
    voted = np.isfinite(d[:, 0])
    n = int(voted.sum())
    neg = float(((d[:, 0] < 0) & voted).sum() / n) if n else float("nan")
    pos = float(((d[:, 0] > 0) & voted).sum() / n) if n else float("nan")
    return int(sign[0]), neg, pos


def s_region_index(p_mw: np.ndarray, s: np.ndarray) -> float:
    """`S_region = sum(P_i S_i) / sum(P_i)` of M-M1-02 (the function of M1, reused: one definition)."""
    return weighted_index(p_mw, s)


def coverage_ratio(potential_favourable_mwh: float, gap_mwh: float) -> tuple[float | None, str]:
    """`C = E_potential,favourable / Gap` (H3 sufficiency is `C >= 1` where the gap is positive). With a zero gap the ratio is `not_applicable_zero_gap`, never
    infinity; a missing potential or gap is `potential_not_provided`. The ratio is not a verdict: no threshold is applied here."""
    if not math.isfinite(gap_mwh) or gap_mwh < 0:
        raise KernelError("the gap must be finite and non-negative")
    if potential_favourable_mwh is None or not math.isfinite(potential_favourable_mwh):
        return None, "potential_not_provided"
    if potential_favourable_mwh < 0:
        raise KernelError("the potential must be non-negative")
    if gap_mwh == 0.0:
        return None, "not_applicable_zero_gap"
    return float(potential_favourable_mwh / gap_mwh), "evaluated"


def cost_ratio(cost_restricted: float, cost_least_cost: float) -> dict[str, object]:
    """`rho = Cost_restricted / Cost_least-cost`, reported continuously. No threshold of acceptance applies ("slightly above" is an open question, OQ-135).
    A value below 1 is not a result: it raises the flag `comparability_audit_required`, because a restricted portfolio that solves the same problem cannot cost
    less than the least-cost one (it is a prompt to audit the comparability and the implementation, never to clip the value)."""
    for v in (cost_restricted, cost_least_cost):
        if not math.isfinite(v) or v < 0:
            raise KernelError("costs must be finite and non-negative")
    if cost_least_cost == 0.0:
        return {
            "rho": None,
            "status": "undefined_zero_least_cost",
            "comparability_audit_required": False,
        }
    rho = float(cost_restricted / cost_least_cost)
    return {
        "rho": rho,
        "status": "evaluated",
        "comparability_audit_required": bool(rho < 1.0),
    }


def dedupe_units(units: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """Deduplicate by the stable unit id (`gem_unit_id`) without removing distinct generating units. Returns `(clean, conflicts, n_collapsed)`.

    Rows that repeat an id with identical technology, status, capacity and coordinates are one unit (the extra rows are counted in `n_collapsed`). An id that
    appears with different technology, status, capacity or coordinates is a conflict: every row of it leaves `clean` and is returned in `conflicts` (reported,
    never resolved by a guess). Units with distinct ids are never merged, whatever their name or position.
    """
    key = ["technology", "status", "capacity_mw", "lat", "lon"]
    if units["gem_unit_id"].isna().any():
        raise KernelError("a unit without an id cannot be deduplicated")
    sig = units[key].astype(str).agg("|".join, axis=1)
    n_sig = sig.groupby(units["gem_unit_id"]).nunique()
    conflict_ids = set(n_sig[n_sig > 1].index)
    is_conflict = units["gem_unit_id"].isin(conflict_ids)
    conflicts = units[is_conflict].copy()
    rest = units[~is_conflict]
    clean = rest.drop_duplicates("gem_unit_id", keep="first").reset_index(drop=True)
    return clean, conflicts.reset_index(drop=True), int(len(rest) - len(clean))


def in_scenario(status: pd.Series, statuses: list[str], inferred_marker: str) -> pd.Series:
    """Units whose status (lower case, stripped) is one of `statuses`. A status that contains the inferred marker is never in a scenario."""
    s = status.astype("string").str.strip().str.lower()
    inferred = s.str.contains(inferred_marker.lower(), regex=False).fillna(False)
    return s.isin([x.lower() for x in statuses]) & ~inferred
