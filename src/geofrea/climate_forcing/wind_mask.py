"""The wind-factor mask as a sensitivity variant of the forcing (METHODOLOGY M-F4-07, OQ-043; owner decision 2026-12-06).

The main result keeps every wind factor as computed: `wind_factor_diagnostic_range` only reports. This module builds, from that forcing, the
variant that the former rule produced: a `delta_wind` outside the interval of a member that has a wind channel becomes NaN, the row stays (solar
never loses a cell-member), and the rejected value goes to a `forcing_masked` frame. The variant is for the sensitivity analysis only; it is never
written to the official outputs and never replaces the main forcing.
"""

from __future__ import annotations

from collections.abc import Collection

import numpy as np
import pandas as pd

REASON = "delta_wind outside wind_factor_diagnostic_range (sensitivity variant, OQ-043)"


def masked_variant(
    forcing: pd.DataFrame,
    diagnostic_range: tuple[float, float],
    wind_members: Collection[str],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The forcing with the wind factors outside `diagnostic_range` set to NaN, and the frame of the rejected values.

    Args:
        forcing: `forcing.parquet` content (`cell_id`, `member`, `delta_wind`, ...), not modified.
        diagnostic_range: `(low, high)`; a factor `< low` or `> high` is outside (the bounds themselves are inside).
        wind_members: Members that read the wind ratio (the others carry NaN by declaration and are never masked).

    Returns:
        `(forcing_variant, forcing_masked)`; `forcing_masked` has the columns `cell_id`, `member`, `delta_wind` (the rejected value) and
        `reason`, in the order of `forcing`.
    """
    low, high = diagnostic_range
    member = forcing["member"].astype(str)
    wind = forcing["delta_wind"].to_numpy(dtype="float64")
    outside = (
        np.isfinite(wind)
        & ((wind < low) | (wind > high))
        & member.isin(set(wind_members)).to_numpy()
    )
    variant = forcing.copy()
    variant.loc[outside, "delta_wind"] = np.nan
    rejected = pd.DataFrame(
        {
            "cell_id": forcing.loc[outside, "cell_id"].to_numpy(dtype="int64"),
            "member": member[outside].to_numpy(dtype=object),
            "delta_wind": forcing.loc[outside, "delta_wind"].to_numpy(dtype="float32"),
            "reason": REASON,
        }
    )
    return variant, rejected
