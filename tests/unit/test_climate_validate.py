"""Scientific validation of staged ISIMIP3b NetCDF files (OQ-118, DEC-106): small synthetic files, no network."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from geofrea.climate_acquisition.config import Requirement
from geofrea.climate_acquisition.validate import (
    check_grid,
    check_time,
    expected_steps,
    validate_netcdf,
)

BBOX = (-9.5, -6.0, 37.0, 42.0)


def _req(variable="tas", start=2071, end=2072, time_step="daily", family="atmosphere"):
    return Requirement(family, variable, "gfdl-esm4", None, "ssp126", "PRT", BBOX, "x/f.nc", 1, None, None, time_step, start, end)


def _write(path, variable="tas", units="K", start="2071-01-01", end="2072-12-31", lat=None, lon=None,
           value=290.0, calendar=None, dates=None):
    t = dates if dates is not None else pd.date_range(start, end, freq="D")
    lat = np.arange(37.25, 42.0, 0.5) if lat is None else lat
    lon = np.arange(-9.25, -6.0, 0.5) if lon is None else lon
    data = np.full((len(t), len(lat), len(lon)), value, dtype="float32")
    ds = xr.Dataset({variable: (("time", "lat", "lon"), data, {"units": units})}, coords={"time": t, "lat": lat, "lon": lon})
    ds.to_netcdf(path)
    return path


def test_a_valid_file_has_no_problems(tmp_path):
    assert validate_netcdf(_write(tmp_path / "a.nc"), _req()) == []


def test_expected_steps_follow_the_calendar():
    assert expected_steps("daily", "proleptic_gregorian", 2071, 2072) == 365 + 366
    assert expected_steps("daily", "noleap", 2071, 2072) == 730
    assert expected_steps("monthly", "standard", 2071, 2080) == 120


@pytest.mark.parametrize("kwargs, code", [
    ({"units": "degC"}, "units"),
    ({"variable": "pr", "units": "K"}, "variable"),
    ({"value": 900.0}, "values_range"),
    ({"value": float("nan")}, "values_missing"),
    ({"end": "2072-12-30"}, "time_end"),
    ({"start": "2071-01-02"}, "time_start"),
])
def test_a_bad_file_is_reported_with_its_code(tmp_path, kwargs, code):
    problems = validate_netcdf(_write(tmp_path / "b.nc", **kwargs), _req())
    assert any(p.startswith(code) for p in problems), problems


def test_truncated_and_empty_files_are_not_valid(tmp_path):
    good = _write(tmp_path / "g.nc").read_bytes()
    cut = tmp_path / "cut.nc"
    cut.write_bytes(good[: len(good) // 3])
    assert validate_netcdf(cut, _req())[0].startswith("open")
    empty = tmp_path / "e.nc"
    empty.write_bytes(b"")
    assert validate_netcdf(empty, _req()) == ["file: missing or empty"]


def test_duplicate_dates_and_gaps_are_found():
    days = list(pd.date_range("2071-01-01", "2072-12-31", freq="D"))
    dup = pd.DatetimeIndex(days[:10] + [days[9]] + days[10:])
    assert any(p.startswith("time_duplicates") for p in check_time(dup, "proleptic_gregorian", "daily", 2071, 2072))
    gap = pd.DatetimeIndex(days[:10] + days[12:])
    assert any(p.startswith("time_gaps") for p in check_time(gap, "proleptic_gregorian", "daily", 2071, 2072))


def test_overlapping_period_is_a_count_error(tmp_path):
    # a file that holds 2071-2080 where the name says 2071-2072 overlaps the next block and has too many steps
    p = _write(tmp_path / "o.nc", end="2073-12-31")
    problems = validate_netcdf(p, _req())
    assert any(x.startswith("time_end") for x in problems) and any(x.startswith("time_count") for x in problems)


def test_a_non_isimip_calendar_is_refused():
    idx = pd.date_range("2071-01-01", "2071-12-31", freq="D")
    assert any(p.startswith("calendar") for p in check_time(idx, "noleap", "daily", 2071, 2071))


def test_incompatible_grid_is_found(tmp_path):
    coarse = _write(tmp_path / "c.nc", lat=np.arange(37.0, 42.0, 1.0))
    assert any(p.startswith("grid_lat") for p in validate_netcdf(coarse, _req()))
    outside = check_grid(np.array([50.25, 50.75]), np.array([-9.25, -8.75]), BBOX)
    assert any(p.startswith("grid_lat") for p in outside)


def test_the_file_must_match_the_accepted_file_of_its_series(tmp_path):
    ref = _write(tmp_path / "ref.nc", start="2061-01-01", end="2062-12-31")
    shifted = _write(tmp_path / "s.nc", lat=np.arange(37.5, 42.0, 0.5))
    assert any(p.startswith("series_grid") for p in validate_netcdf(shifted, _req(), ref))
    kelvin_ref = validate_netcdf(_write(tmp_path / "ok.nc"), _req(), ref)
    assert kelvin_ref == []


def test_missing_variable_rules_are_reported(tmp_path):
    assert validate_netcdf(_write(tmp_path / "x.nc"), _req(variable="foo"))[0].startswith("variable")


def _water(path, mask_const=True, calendar="noleap"):
    t = xr.date_range("2015-01-16", periods=24, freq="MS", calendar=calendar, use_cftime=True)
    data = np.full((24, len(LAT_W), len(LON_W)), 5.0)
    data[:, 0, :] = np.nan  # an ocean row, missing at every step
    if not mask_const:
        data[3, 2, 2] = np.nan  # a cell that is missing at one step only
    xr.Dataset({"dis": (("time", "lat", "lon"), data, {"units": "m3 s-1"})}, coords={"time": t, "lat": LAT_W, "lon": LON_W}).to_netcdf(path)
    return path


LAT_W, LON_W = np.arange(37.25, 40.0, 0.5), np.arange(-9.25, -6.0, 0.5)


def _wreq():
    return Requirement("water", "dis", "gfdl-esm4", "cwatm", "ssp126", "PRT", BBOX, "x/w.nc", 1, None, None, "monthly", 0, 0, "2015soc")


def test_water_files_accept_the_365_day_calendar_and_a_constant_ocean_mask(tmp_path):
    assert validate_netcdf(_water(tmp_path / "w.nc"), _wreq()) == []


def test_water_cells_missing_at_some_steps_only_are_a_defect(tmp_path):
    problems = validate_netcdf(_water(tmp_path / "w2.nc", mask_const=False), _wreq())
    assert any(p.startswith("values_missing") and "some time steps" in p for p in problems)


def test_the_365_day_calendar_is_still_refused_for_the_atmosphere(tmp_path):
    idx = pd.date_range("2071-01-01", "2071-12-31", freq="D")
    assert any(p.startswith("calendar") for p in check_time(idx, "365_day", "daily", 2071, 2071))
