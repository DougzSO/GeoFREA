"""Scientific validation of an ISIMIP3b NetCDF cut-out before it is promoted to the raw tree (OQ-118, DEC-106).

A file that opens is not a valid file. This module reads a staged file completely and checks, against what its
requirement (`Requirement`) says it is: the variable, its unit, the calendar and the daily or monthly sequence of dates
(first date, last date, number of steps, no gap, no duplicate), the grid (0.5 degree, inside the country box), the
share of missing and of physically impossible values, and, when a file of the same series is already accepted, the
same grid and variable attributes. It returns the problems as `code: text` strings; an empty list is a valid file.
"""

from __future__ import annotations

import datetime as dt
from itertools import pairwise
from pathlib import Path

import numpy as np

from .config import ATMOSPHERE, WATER, Requirement

# Variable name inside the file, unit and the physical range of a daily or monthly value (a bound, never a correction).
SPECS: dict[str, dict] = {
    "tas": {"name": "tas", "units": {"K"}, "range": (170.0, 345.0)},
    "rsds": {"name": "rsds", "units": {"W m-2", "W/m2", "W m**-2"}, "range": (0.0, 1500.0)},
    "sfcwind": {"name": "sfcwind", "units": {"m s-1", "m/s", "m s**-1"}, "range": (0.0, 80.0)},
    "dis": {"name": "dis", "units": {"m3 s-1", "m3/s", "m**3 s**-1"}, "range": (0.0, 1.0e7)},
    "qtot": {"name": "qtot", "units": {"kg m-2 s-1", "kg m**-2 s**-1"}, "range": (0.0, 1.0)},
}
GRID_STEP = 0.5
GRID_TOLERANCE = 1e-6
MAX_MISSING_FRACTION = 0.5  # ocean and non-modelled cells are missing in water files; atmosphere files have none (checked below)
BOX_MARGIN = 0.26  # half a cell: the server cut keeps the cells whose centre is inside the box


def _calendar_days(calendar: str, year: int) -> int:
    if calendar in ("noleap", "365_day"):
        return 365
    if calendar in ("360_day",):
        return 360
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    return 366 if leap else 365


def expected_steps(time_step: str, calendar: str, start_year: int, end_year: int) -> int:
    """Number of time steps of a file that holds the years `start_year` to `end_year` complete."""
    if time_step == "monthly":
        return 12 * (end_year - start_year + 1)
    return sum(_calendar_days(calendar, y) for y in range(start_year, end_year + 1))


def _dates(index) -> list[dt.date]:
    return [dt.date(int(t.year), int(t.month), int(t.day)) for t in index]


ATMOSPHERE_CALENDARS = ("proleptic_gregorian", "standard", "gregorian")
WATER_CALENDARS = (*ATMOSPHERE_CALENDARS, "365_day", "noleap")  # the hydrological outputs of ISIMIP3b use a 365-day calendar


def check_time(index, calendar: str, time_step: str, start_year: int, end_year: int, calendars=ATMOSPHERE_CALENDARS) -> list[str]:
    """Problems of the time axis: calendar, first and last date, count, duplicates, gaps, order."""
    problems: list[str] = []
    n = len(index)
    if n == 0:
        return ["time_empty: the file has no time steps"]
    if calendar not in calendars:
        problems.append(f"calendar: {calendar!r} is not an accepted calendar {calendars}")
    days = _dates(index)
    if len(set(days)) != n:
        problems.append(f"time_duplicates: {n - len(set(days))} repeated dates")
    if any(b <= a for a, b in pairwise(days)):
        problems.append("time_order: dates are not strictly increasing")
    if time_step == "daily":
        gaps = sum(1 for a, b in pairwise(days) if (b - a).days > 1)
        if gaps:
            problems.append(f"time_gaps: {gaps} jumps of more than one day")
        want_first, want_last = (dt.date(start_year, 1, 1), dt.date(end_year, 12, 31)) if start_year > 0 else (None, None)
    else:
        gaps = sum(1 for a, b in pairwise(days) if (b.year * 12 + b.month) - (a.year * 12 + a.month) > 1)
        if gaps:
            problems.append(f"time_gaps: {gaps} missing months")
        want_first, want_last = (dt.date(start_year, 1, days[0].day), dt.date(end_year, 12, days[-1].day)) if start_year > 0 else (None, None)
    if start_year <= 0:  # a file whose name carries no years (water files): only the sequence is checked
        return problems
    if (days[0].year, days[0].month) != (want_first.year, want_first.month) or (days[0].day != want_first.day and time_step == "daily"):
        problems.append(f"time_start: first date {days[0]} but the file name says {want_first}")
    if (days[-1].year, days[-1].month) != (want_last.year, want_last.month) or (days[-1].day != want_last.day and time_step == "daily"):
        problems.append(f"time_end: last date {days[-1]} but the file name says {want_last}")
    want_n = expected_steps(time_step, calendar if calendar in ("noleap", "365_day", "360_day") else "proleptic_gregorian", start_year, end_year)
    if n != want_n:
        problems.append(f"time_count: {n} steps, expected {want_n}")
    return problems


def check_grid(lat: np.ndarray, lon: np.ndarray, bbox) -> list[str]:
    """Problems of the grid: 0.5 degree regular spacing and cell centres inside the country box."""
    west, east, south, north = (float(v) for v in bbox)
    problems: list[str] = []
    for name, axis in (("lat", lat), ("lon", lon)):
        if axis.size < 2:
            problems.append(f"grid_{name}: fewer than two cells")
            continue
        step = np.abs(np.diff(axis))
        if not np.allclose(step, GRID_STEP, atol=GRID_TOLERANCE):
            problems.append(f"grid_{name}: spacing is not {GRID_STEP} degree (min {step.min():.4f}, max {step.max():.4f})")
    if lat.size and (lat.min() < south - BOX_MARGIN or lat.max() > north + BOX_MARGIN):
        problems.append(f"grid_lat: cells {lat.min()}..{lat.max()} outside the box {south}..{north}")
    if lon.size and (lon.min() < west - BOX_MARGIN or lon.max() > east + BOX_MARGIN):
        problems.append(f"grid_lon: cells {lon.min()}..{lon.max()} outside the box {west}..{east}")
    return problems


def check_values(values: np.ndarray, variable: str, family: str) -> list[str]:
    """Problems of the values: missing share and values outside the physical bounds."""
    problems: list[str] = []
    finite = np.isfinite(values)
    missing = 1.0 - float(finite.mean()) if values.size else 1.0
    if family == ATMOSPHERE:
        if missing > 0.0:
            problems.append(f"values_missing: {missing:.4f} of the values are missing (limit 0.0)")
    elif values.ndim == 3 and values.size:
        # water: ocean and non-modelled cells are missing at every step; a cell missing at some steps only is a defect
        per_cell = finite.mean(axis=0)
        partial = int(((per_cell > 0) & (per_cell < 1)).sum())
        if partial:
            problems.append(f"values_missing: {partial} cells are missing at some time steps only")
        if not finite.any():
            problems.append("values_missing: every value is missing")
    elif missing > MAX_MISSING_FRACTION:
        problems.append(f"values_missing: {missing:.4f} of the values are missing (limit {MAX_MISSING_FRACTION})")
    if finite.any():
        lo, hi = SPECS[variable]["range"]
        vmin, vmax = float(values[finite].min()), float(values[finite].max())
        if vmin < lo or vmax > hi:
            problems.append(f"values_range: {vmin:.4g}..{vmax:.4g} outside the physical bounds {lo}..{hi}")
    return problems


def validate_netcdf(path: Path, req: Requirement, reference: Path | None = None) -> list[str]:
    """Every problem found in the file at `path` as the requirement `req`; `reference` is an accepted file of the same series."""
    import xarray as xr

    if req.variable not in SPECS:
        return [f"variable: no validation rules for {req.variable!r}"]
    spec = SPECS[req.variable]
    problems: list[str] = []
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        return ["file: missing or empty"]
    try:
        ds = xr.open_dataset(path, decode_times=True)
    except Exception as exc:  # noqa: BLE001 - any reader error is a finding about the file
        return [f"open: {type(exc).__name__}: {exc}"]
    with ds:
        if spec["name"] not in ds.data_vars:
            return [f"variable: {spec['name']!r} not in the file (has {sorted(ds.data_vars)})"]
        da = ds[spec["name"]]
        for dim in ("time", "lat", "lon"):
            if dim not in da.dims:
                problems.append(f"dims: {dim!r} missing from {da.dims}")
        if problems:
            return problems
        units = str(da.attrs.get("units", ""))
        if units not in spec["units"]:
            problems.append(f"units: {units!r}, expected one of {sorted(spec['units'])}")
        calendar = str(ds["time"].encoding.get("calendar") or ds["time"].attrs.get("calendar") or getattr(ds.indexes["time"], "calendar", "standard"))
        problems += check_time(ds.indexes["time"], calendar, req.time_step, req.start_year, req.end_year,
                               WATER_CALENDARS if req.family == WATER else ATMOSPHERE_CALENDARS)
        lat, lon = np.asarray(ds["lat"].values, dtype=float), np.asarray(ds["lon"].values, dtype=float)
        problems += check_grid(lat, lon, req.bbox)
        problems += check_values(np.asarray(da.values, dtype=np.float64), req.variable, req.family)
        if reference is not None and Path(reference).is_file():
            try:
                with xr.open_dataset(reference) as ref:
                    same = ref["lat"].shape == lat.shape and ref["lon"].shape == lon.shape and np.allclose(
                        ref["lat"].values, lat) and np.allclose(ref["lon"].values, lon)
                    if not same:
                        problems.append("series_grid: the grid differs from the accepted file of the same series")
                    if spec["name"] in ref and str(ref[spec["name"]].attrs.get("units", "")) != units:
                        problems.append("series_units: the unit differs from the accepted file of the same series")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"series_reference: {type(exc).__name__}: {exc}")
    return problems


def validate_requirement(req: Requirement, staged: Path, root: Path, layout: dict, manifest) -> list[str]:
    """Validate a staged file; the reference is another accepted file of the same (family, country, gcm, scenario, variable)."""
    ref = None
    rel_dir = req.rel_dir(layout)
    for rel, entry in sorted(manifest.entries.items()):
        if rel.startswith(rel_dir + "/") and tuple(entry.get("period", ())) != (req.start_year, req.end_year):
            ref = root / rel
            break
    return validate_netcdf(staged, req, ref)


__all__ = ["ATMOSPHERE", "WATER", "check_grid", "check_time", "check_values", "expected_steps", "validate_netcdf", "validate_requirement"]
