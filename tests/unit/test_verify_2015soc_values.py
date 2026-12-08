"""Synthetic tests of the value comparison of scripts/data/verify_2015soc_values.py (OQ-125). No ISIMIP data is read."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from geofrea.climate_acquisition.download import crop_netcdf

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "data" / "verify_2015soc_values.py"
spec = importlib.util.spec_from_file_location("verify_2015soc_values", SCRIPT)
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)

BBOX = (10.0, 11.0, -1.0, 0.5)  # west, east, south, north


def make_global(
    path: Path, nt: int = 250, calendar: str = "proleptic_gregorian", lat_desc: bool = True
) -> None:
    lat = np.arange(89.75, -90, -0.5) if lat_desc else np.arange(-89.75, 90, 0.5)
    lon = np.arange(-179.75, 180, 0.5)
    rng = np.random.default_rng(1)
    data = rng.random((nt, lat.size, lon.size), dtype="f4") * 100
    data[:, lat > 60, :] = np.nan  # a land/ocean style mask
    ds = xr.Dataset(
        {"dis": (("time", "lat", "lon"), data, {"units": "m3 s-1"})},
        coords={
            "time": (
                "time",
                np.arange(nt) * 30.4375,
                {"units": "days since 1601-01-01", "calendar": calendar},
            ),
            "lat": lat,
            "lon": lon,
        },
    )
    ds["dis"].encoding.update({"_FillValue": np.float32(1e20), "dtype": "float32"})
    ds.to_netcdf(path)


@pytest.fixture
def pair(tmp_path):
    g, loc = tmp_path / "g.nc", tmp_path / "l.nc"
    make_global(g)
    crop_netcdf(g, loc, BBOX)
    return g, loc


def test_a_true_cut_is_equal_in_every_month(pair):
    g, loc = pair
    r = v.compare(g, loc)
    assert (
        r["ok"]
        and r["n_time"] == 250
        and r["n_mismatch"] == 0
        and r["n_values"] > 0
        and r["max_abs_diff"] == 0.0
    )


def test_a_single_changed_value_is_found(pair, tmp_path):
    g, loc = pair
    with xr.open_dataset(loc) as ds:
        d = ds.load()
    d["dis"].values[200, 1, 1] += np.float32(1e-3)  # a month beyond the first chunk
    d["dis"].encoding.update({"_FillValue": np.float32(1e20), "dtype": "float32"})
    bad = tmp_path / "bad.nc"
    d.to_netcdf(bad)
    r = v.compare(g, bad)
    assert not r["ok"] and r["n_mismatch"] == 1 and r["max_abs_diff"] > 0


def test_a_changed_mask_is_found(pair, tmp_path):
    g, loc = pair
    with xr.open_dataset(loc) as ds:
        d = ds.load()
    d["dis"].values[5, 0, 0] = np.nan
    d["dis"].encoding.update({"_FillValue": np.float32(1e20), "dtype": "float32"})
    bad = tmp_path / "bad.nc"
    d.to_netcdf(bad)
    assert v.compare(g, bad)["n_mismatch"] == 1


def test_shifted_time_calendar_and_units_are_found(pair, tmp_path):
    g, loc = pair
    with xr.open_dataset(loc, decode_times=False) as ds:
        d = ds.load()
    d["time"] = d["time"] + 1.0
    d["dis"].encoding.update({"_FillValue": np.float32(1e20), "dtype": "float32"})
    d["time"].attrs["calendar"] = "365_day"
    d["dis"].attrs["units"] = "kg m-2 s-1"
    bad = tmp_path / "bad.nc"
    d.to_netcdf(bad)
    r = v.compare(g, bad)
    text = " ".join(r["problems"])
    assert not r["ok"] and "time axis" in text and "calendar" in text and "units" in text


def test_coordinates_off_the_global_grid_are_found(pair, tmp_path):
    g, loc = pair
    with xr.open_dataset(loc) as ds:
        d = ds.load()
    d = d.assign_coords(lon=d["lon"].values + 0.01)
    d["dis"].encoding.update({"_FillValue": np.float32(1e20), "dtype": "float32"})
    bad = tmp_path / "bad.nc"
    d.to_netcdf(bad)
    assert any("coordinates" in p for p in v.compare(g, bad)["problems"])


def test_ascending_latitude_global_is_also_handled(tmp_path):
    g, loc = tmp_path / "g.nc", tmp_path / "l.nc"
    make_global(g, nt=130, lat_desc=False, calendar="365_day")
    crop_netcdf(g, loc, BBOX)
    assert v.compare(g, loc)["ok"]


def test_groups_of_takes_dis_historical_only_and_three_countries_per_source():
    items = [
        {
            "variable": var,
            "scenario": sc,
            "global_path": f"p/{gcm}",
            "global_bytes": 5,
            "global_checksum": "c",
            "global_checksum_type": "sha512",
            "country": iso,
            "gcm": gcm,
            "ghm": "h08",
            "rel_path": f"{iso}/{gcm}/{var}",
        }
        for var in ("dis", "qtot")
        for sc in ("historical", "ssp126")
        for gcm in ("a", "b")
        for iso in ("BRA", "IND", "PRT")
    ]
    g = v.groups_of({"items": items})
    assert set(g) == {"p/a", "p/b"} and all(len(e["locals"]) == 3 for e in g.values())


def test_the_same_epoch_written_differently_is_equal_but_another_epoch_is_not():
    assert v._epoch("days since 1601-1-1 00:00:00") == v._epoch("days since 1601-01-01")
    assert v._epoch("days since 1601-01-01") != v._epoch("days since 1850-01-01")
    assert v._epoch("hours since 1601-01-01") != v._epoch("days since 1601-01-01")
