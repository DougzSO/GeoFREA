"""Plant-to-river association classes of M1 (reliable / approximate / unassociated) and the calibration of the distance limit.

The limit is not chosen: it is the 95th percentile of the distance from plants with exact GEM coordinates to the nearest river reach, computed
from the plants themselves (`calibrate_max_distance`). That distribution measures the positional scatter of exact coordinates against the river
network; it is not an error against an independent truth, so the limit stays provisional until an independent verification set is registered.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

RELIABLE, APPROXIMATE, UNASSOCIATED = "reliable", "approximate", "unassociated"
CLASSES = (RELIABLE, APPROXIMATE, UNASSOCIATED)
EXACT = "exact"
CALIBRATION_QUANTILE = 0.95


class AssociationError(ValueError):
    pass


def calibrate_max_distance(
    dist_exact_m: np.ndarray, quantile: float = CALIBRATION_QUANTILE
) -> float:
    """Distance limit (m) = the `quantile` of the nearest-reach distances of the exact-coordinate plants."""
    d = np.asarray(dist_exact_m, dtype="float64")
    d = d[np.isfinite(d)]
    if d.size < 20:
        raise AssociationError(f"{d.size} exact plants: too few to calibrate a percentile")
    return float(np.quantile(d, quantile))


def classify(plants: pd.DataFrame, max_distance_m: float) -> pd.Series:
    """Class per plant. Required columns:

    - `location_accuracy`: 'exact' or anything else (approximate);
    - `dist_nearest_m`: distance to the nearest reach (NaN when there is no reach);
    - `n_basins_within_limit`: number of distinct basins among the reaches within `max_distance_m` (0 when none);
    - `n_basins_candidate`: for a plant without exact coordinates, number of distinct basins that its location tolerance may belong to.

    reliable: exact coordinate, a reach within the limit and one basin only. approximate: coordinate not exact and its candidate area falls in
    exactly one basin (basin level only, no cell is assigned). Anything else, including an exact plant with two basins within the limit, is unassociated.
    """
    need = {"location_accuracy", "dist_nearest_m", "n_basins_within_limit", "n_basins_candidate"}
    if need - set(plants.columns):
        raise AssociationError(f"missing columns {sorted(need - set(plants.columns))}")
    exact = plants["location_accuracy"].eq(EXACT)
    near = plants["dist_nearest_m"].le(max_distance_m)
    one_basin = plants["n_basins_within_limit"].eq(1)
    reliable = exact & near & one_basin
    approx = ~exact & plants["n_basins_candidate"].eq(1)
    out = pd.Series(UNASSOCIATED, index=plants.index)
    out[approx] = APPROXIMATE
    out[reliable] = RELIABLE
    return out


def coverage(plants: pd.DataFrame, klass: pd.Series, by: str = "country_iso3") -> pd.DataFrame:
    """Per group and class: plants, capacity and their shares of the group total (count and capacity, nothing hidden)."""
    df = plants.assign(_class=klass)
    g = (
        df.groupby([by, "_class"])
        .agg(n=("capacity_mw", "size"), capacity_mw=("capacity_mw", "sum"))
        .reset_index()
    )
    tot = (
        df.groupby(by)
        .agg(n_total=("capacity_mw", "size"), capacity_total_mw=("capacity_mw", "sum"))
        .reset_index()
    )
    out = g.merge(tot, on=by)
    out["share_n"] = out["n"] / out["n_total"]
    out["share_capacity"] = out["capacity_mw"] / out["capacity_total_mw"]
    full = pd.MultiIndex.from_product([sorted(df[by].unique()), CLASSES], names=[by, "_class"])
    return out.set_index([by, "_class"]).reindex(full).fillna(0).reset_index()
