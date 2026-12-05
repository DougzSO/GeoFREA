"""Change factors of M-F4-03: `delta_rsds`, `delta_wind` and `dT` on the native 0.5 degree grid.

`delta_rsds` is the ratio of the annual means, `dT` their difference in K, `delta_wind` the ratio of the
`neighbourhood` x `neighbourhood` cell means (the OQ-042 option A semantics of the v1 chain). No validity mask is applied
here: whether a bound on `delta_wind` stays for ISIMIP3b data is an open author verdict (see `diagnostics`).
"""

from __future__ import annotations

import xarray as xr


def neighbourhood_mean(field: xr.DataArray, n: int) -> xr.DataArray:
    if n < 1 or n % 2 == 0:
        raise ValueError("neighbourhood must be a positive odd number")
    return field.rolling(lat=n, lon=n, center=True, min_periods=1).mean()


def change_factors(ref: dict[str, xr.DataArray], fut: dict[str, xr.DataArray], neighbourhood: int = 3) -> xr.Dataset:
    """`ref` and `fut` map `rsds`, `tas`, `sfcwind` to their annual-mean fields; the grids must be identical."""
    for k in ("rsds", "tas", "sfcwind"):
        if k not in ref or k not in fut:
            raise KeyError(f"missing annual-mean field: {k}")
        if ref[k].shape != fut[k].shape or not (ref[k]["lat"].equals(fut[k]["lat"]) and ref[k]["lon"].equals(fut[k]["lon"])):
            raise ValueError(f"reference and future grids differ for {k}")
    if (ref["rsds"] <= 0).any():
        raise ValueError("reference rsds has non-positive cells; the ratio is undefined")
    wind_ref = neighbourhood_mean(ref["sfcwind"], neighbourhood)
    if (wind_ref <= 0).any():
        raise ValueError("reference neighbourhood wind is non-positive; the ratio is undefined")
    return xr.Dataset({
        "delta_rsds": fut["rsds"] / ref["rsds"],
        "delta_wind": neighbourhood_mean(fut["sfcwind"], neighbourhood) / wind_ref,
        "dT": fut["tas"] - ref["tas"],
    })