"""Time-weighted window means of a monthly `dis` series with its own CF calendar."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import xarray as xr

from .contracts import Window


class SeriesError(ValueError):
    """The file does not form a usable monthly series for the window."""


def open_dis(path: Path, variable: str = "dis") -> xr.DataArray:
    """The variable with its time axis decoded in the calendar of the file (365_day, standard, proleptic_gregorian...). Fill values decode to NaN."""
    ds = xr.open_dataset(path, use_cftime=None)
    if variable not in ds:
        raise SeriesError(f"{path.name} has no variable {variable!r}")
    da = ds[variable]
    if da.dims != ("time", "lat", "lon"):
        raise SeriesError(f"{path.name}: dims {da.dims}, expected ('time', 'lat', 'lon')")
    return da


def window_mean(da: xr.DataArray, window: Window) -> tuple[np.ndarray, np.ndarray]:
    """Mean over the window and the number of valid steps, per cell.

    Months are weighted by their length in days in the calendar of the file, so a 365_day and a Gregorian series give the means of their own
    calendars. The window must be covered by exactly `12 x n_years` monthly steps, one per (year, month), or `SeriesError` is raised. A
    cell with a missing step gets NaN (never a mean of fewer steps): the caller flags it from the returned count. Accumulated in float64.
    """
    year = da["time"].dt.year.values
    month = da["time"].dt.month.values
    sel = (year >= window.start) & (year <= window.end)
    if int(sel.sum()) != window.n_months:
        raise SeriesError(
            f"{int(sel.sum())} monthly steps in {window.start}-{window.end}, expected {window.n_months}"
        )
    keys = set(zip(year[sel].tolist(), month[sel].tolist(), strict=True))
    if len(keys) != window.n_months:
        raise SeriesError(f"duplicate or missing months in {window.start}-{window.end}")
    w = da["time"].dt.days_in_month.values[sel].astype("float64")
    x = da.isel(time=np.flatnonzero(sel)).values.astype("float64")
    valid = np.isfinite(x)
    n = valid.sum(axis=0)
    full = n == window.n_months
    num = np.where(valid, x * w[:, None, None], 0.0).sum(axis=0)
    mean = np.where(full, num / w.sum(), np.nan)
    return mean, n.astype("int64")
