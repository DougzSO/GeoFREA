"""Read validated ISIMIP3b blocks as one series and reduce them to annual-mean fields."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import numpy as np
import xarray as xr

from .contracts import Window


class SeriesError(ValueError):
    """The files do not form a usable series for the window."""


def load_series(paths: Sequence[Path], variable: str, window: Window) -> xr.DataArray:
    """Concatenate the blocks, check the window is covered once and without gaps, and cut it to the window.

    Raises `SeriesError` for an overlap or duplicate dates, a missing year, a different grid between blocks, or a year with
    too few days. Nothing is interpolated or filled.
    """
    if not paths:
        raise SeriesError("no files")
    parts = []
    for p in paths:
        with xr.open_dataset(p) as ds:
            parts.append(ds[variable].load())
    parts.sort(key=lambda d: d.indexes["time"][0])  # chronological, whatever the file names
    ref = parts[0]
    for other in parts[1:]:
        if other.shape[1:] != ref.shape[1:] or not (np.allclose(other["lat"], ref["lat"]) and np.allclose(other["lon"], ref["lon"])):
            raise SeriesError("blocks have different grids")
    da = xr.concat(parts, dim="time")
    time = da.indexes["time"]
    if time.has_duplicates:
        raise SeriesError(f"{int(time.duplicated().sum())} duplicate or overlapping dates")
    da = da.sel(time=slice(f"{window.start}-01-01", f"{window.end}-12-31"))
    counts = da.groupby("time.year").count("time").isel(lat=0, lon=0) if da.sizes["time"] else None
    years = set() if counts is None else {int(y) for y in counts["year"]}
    missing = [y for y in window.years if y not in years]
    if missing:
        raise SeriesError(f"years missing from the series: {missing[:5]}")
    days = da.groupby("time.year").count("time").isel(lat=0, lon=0)
    short = [int(y) for y, n in zip(days["year"].values, days.values, strict=True) if n < 365]
    if short:
        raise SeriesError(f"years with fewer than 365 days: {short[:5]}")
    return da


def annual_mean(da: xr.DataArray) -> xr.DataArray:
    """Mean of the yearly means per cell (each year weighs the same), accumulated in float64: a float32 mean of daily values near 290 K is off by up to 1e-4 K, which
    a change of temperature (a difference of two such means) would inherit."""
    return da.groupby("time.year").mean("time", dtype="float64").mean("year")