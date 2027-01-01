"""Reduced LCOE form of the Cost tab (plan section 4) and the degradation bounds of a cell (V3-06).

With the road cost and the transmission loss at zero, the land area of a cell cancels and only the capacity factor, the distance to the
substation and the degradation bounds vary by cell:

    LCOE = opex_var + [1000 capex (1 + opex_fixed A_o) + bay / P_ref + D_sub line tau / P_ref] / (8760 CF A_e(d)),   d = low + w (high - low)

`A_o` is the annuity of the fixed O&M and `A_e` the discounted energy of one MWh with degradation `d`. This is the form the browser repeats
(V3-13); `scripts/platform/check_cell_layers.py` compares it with the LCOE of F6 on the real cells.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np

HOURS = 8760.0
TOP_ZONE = 7  # hotter thermal zones take the bounds of zone 7 (as in F6)
NO_ZONE = 0


def annuity(rate: np.ndarray | float, years: np.ndarray | float) -> np.ndarray:
    """`sum_{t=1..n} (1 + r)^-t`."""
    r = np.asarray(rate, dtype="float64")
    n = np.asarray(years, dtype="float64")
    with np.errstate(divide="ignore", invalid="ignore"):
        value = -np.expm1(-n * np.log1p(r)) / r
    return np.where(r == 0.0, n, value)


def energy_annuity(
    rate: np.ndarray | float, degradation: np.ndarray | float, years: np.ndarray | float
) -> np.ndarray:
    """`sum_{t=1..n} (1 - d)^(t-1) (1 + r)^-t`, evaluated with `expm1` and `log1p` as in the kernel of F6."""
    r = np.asarray(rate, dtype="float64")
    d = np.asarray(degradation, dtype="float64")
    n = np.asarray(years, dtype="float64")
    log_q = np.log1p(-d) - np.log1p(r)
    with np.errstate(divide="ignore", invalid="ignore"):
        geometric = np.expm1(n * log_q) / np.expm1(log_q)
    return np.where(log_q == 0.0, n, geometric) / (1.0 + r)


def lcoe_reduced(
    cf: np.ndarray,
    dist_sub_km: np.ndarray,
    degradation_low: np.ndarray,
    degradation_high: np.ndarray,
    p: Mapping[str, float],
) -> np.ndarray:
    """LCOE in USD/MWh for the parameter set `p` (keys of the scenario table of F6). Infinite where the energy is zero."""
    cf = np.asarray(cf, dtype="float64")
    a_o = annuity(p["discount_rate"], p["lifetime_years"])
    degradation = degradation_low + p["degradation_weight"] * (degradation_high - degradation_low)
    a_e = energy_annuity(p["discount_rate"], degradation, p["lifetime_years"])
    ref = p["reference_project_mw"]
    capital = (
        1000.0 * p["capex_usd_per_kw"] * (1.0 + p["opex_fixed_frac"] * a_o)
        + p["bay_cost_usd"] / ref
    )
    numerator = capital + dist_sub_km * p["line_cost_usd_per_km"] * p["tortuosity_grid"] / ref
    with np.errstate(divide="ignore", invalid="ignore"):
        value = numerator / (HOURS * cf * a_e)
    return p["opex_var_usd_per_mwh"] + np.where(cf > 0, value, np.inf)


def degradation_bounds(
    zone: np.ndarray, zones: Mapping[str, Mapping[str, float]]
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """`(low, high, known)` per cell from the thermal zone: from the median up to the mean of the zone, never below the median.

    `zones` is the `zones` table of `config/parameters.json` (`T1` ... `T7`); a zone above `TOP_ZONE` takes zone `TOP_ZONE`; zone 0 has no bounds.
    """
    capped = np.where(np.asarray(zone) > TOP_ZONE, TOP_ZONE, np.asarray(zone)).astype(int)
    low = np.zeros(len(capped))
    high = np.zeros(len(capped))
    for z in range(1, TOP_ZONE + 1):
        entry = zones[f"T{z}"]
        at = capped == z
        low[at] = float(entry["median"])
        high[at] = max(float(entry["median"]), float(entry["mean"]))
    return low, high, capped != NO_ZONE
