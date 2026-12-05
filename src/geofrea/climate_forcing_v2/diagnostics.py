"""Wind diagnostics for the open verdict on the validity range of `delta_wind` (reported, never applied)."""

from __future__ import annotations

import numpy as np
import xarray as xr

PERCENTILES = (0.1, 1, 5, 50, 95, 99, 99.9)


def wind_report(delta_wind: xr.DataArray, candidate_ranges: list[tuple[float, float]]) -> dict:
    """Distribution of `delta_wind` and, per candidate range, the share of cells it would mask. Nothing is masked."""
    v = np.asarray(delta_wind.values, dtype=float).ravel()
    finite = v[np.isfinite(v)]
    out: dict = {"cells": int(v.size), "nan": int(v.size - finite.size), "min": float(finite.min()), "max": float(finite.max()),
                 "percentiles": {str(p): float(np.percentile(finite, p)) for p in PERCENTILES}, "masked_share": {}}
    for lo, hi in candidate_ranges:
        out["masked_share"][f"{lo}-{hi}"] = float(((finite < lo) | (finite > hi)).mean())
    return out