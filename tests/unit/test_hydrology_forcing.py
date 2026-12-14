"""Synthetic tests of the `hydrology_forcing` phase (M-F4-03): analytical cases, CF calendars, missing values, zero reference, soc selection."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from geofrea.climate_acquisition.integrity import IntegrityError
from geofrea.climate_acquisition.manifest import ENTRY_FIELDS, Manifest, sha256_file
from geofrea.hydrology_forcing import contracts as C
from geofrea.hydrology_forcing.pipeline import (
    HydrologyForcingError,
    build_hydrology_forcing,
    member_frame,
    select_file,
)
from geofrea.hydrology_forcing.series import SeriesError, open_dis, window_mean

LAT = np.array([10.25, 10.75])
LON = np.array([20.25, 20.75, 21.25])


def write_nc(path, start, end, calendar, value, *, fill=None, units="days since 1601-01-01"):
    """Monthly series with `value(year, month)` -> (lat, lon) array, in `calendar`."""
    months = [(y, m) for y in range(start, end + 1) for m in range(1, 13)]
    import cftime

    times = [cftime.datetime(y, m, 16, calendar=calendar) for y, m in months]
    data = np.stack([value(y, m) for y, m in months]).astype("float32")
    if fill is not None:
        data = fill(data, months)
    da = xr.DataArray(
        data,
        dims=("time", "lat", "lon"),
        coords={"time": times, "lat": LAT, "lon": LON},
        name="dis",
        attrs={"units": "m3 s-1"},
    )
    ds = da.to_dataset()
    ds["time"].encoding.update(units=units, calendar=calendar)
    ds["dis"].encoding.update(_FillValue=np.float32(1e20), dtype="float32")
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(path)
    return path


def const(v):
    return lambda y, m: np.full((2, 3), v, dtype="float64")


def register(raw, m, rel, **e):
    base = {k: None for k in ENTRY_FIELDS}
    base.update({"variable": "dis", "soc": C.SOC})
    base.update(e)
    m.add(rel, base | {"size_bytes": (raw / rel).stat().st_size, "sha256": sha256_file(raw / rel)})


@pytest.fixture
def raw(tmp_path):
    return tmp_path / "raw"


def entry_kwargs(iso, ghm, gcm, scen, soc=C.SOC):
    return {"country": iso, "ghm": ghm, "gcm": gcm, "scenario": scen, "soc": soc}


def make_member(raw, hm, fm, ghm, gcm, ssp, hist_v, fut_v, cal="365_day", iso="ZZZ"):
    h = f"water/{iso}/{ghm}/{gcm}/historical/dis/h.nc"
    f = f"water/{iso}/{ghm}/{gcm}/{ssp}/dis/f.nc"
    write_nc(raw / h, 1850, 2014, cal, hist_v)
    write_nc(raw / f, 2015, 2100, cal, fut_v)
    register(raw, hm, h, **entry_kwargs(iso, ghm, gcm, "historical"))
    register(raw, fm, f, **entry_kwargs(iso, ghm, gcm, ssp))
    return raw / h, raw / f


def test_constant_ratio_is_the_delta_and_units_are_kept(raw):
    h, f = make_member(
        raw,
        Manifest(raw / "hm.json", raw),
        Manifest(raw / "fm.json", raw),
        "h08",
        "gfdl-esm4",
        "ssp126",
        const(100.0),
        const(80.0),
    )
    df = member_frame("ZZZ", "h08", "gfdl-esm4", "ssp126", h, f)
    assert len(df) == 6 and df["valid"].all() and (df["flag"] == C.FLAG_OK).all()
    assert (
        np.allclose(df["delta_dis"], 0.8)
        and np.allclose(df["dis_ref_m3s"], 100.0)
        and np.allclose(df["dis_fut_m3s"], 80.0)
    )
    assert (df["n_steps_ref"] == 240).all() and (df["n_steps_fut"] == 360).all()


@pytest.mark.parametrize("cal", ["365_day", "proleptic_gregorian", "standard"])
def test_time_weighting_uses_the_days_of_the_calendar_of_the_file(raw, cal):
    # value 1 in the 31-day months, 0 elsewhere: the weighted mean is the share of days of those months in the calendar
    p = write_nc(
        raw / f"{cal}.nc",
        1995,
        2014,
        cal,
        lambda y, m: np.full((2, 3), 1.0 if m in (1, 3, 5, 7, 8, 10, 12) else 0.0),
    )
    with open_dis(p) as da:
        mean, n = window_mean(da, C.REFERENCE)
    if cal == "365_day":
        assert np.allclose(mean, 217 / 365)
    else:
        days31 = sum(
            pd.Period(f"{y}-{m:02d}").days_in_month
            for y in range(1995, 2015)
            for m in (1, 3, 5, 7, 8, 10, 12)
        )
        total = sum(
            pd.Period(f"{y}-{m:02d}").days_in_month for y in range(1995, 2015) for m in range(1, 13)
        )
        assert np.allclose(mean, days31 / total)
    assert (n == 240).all()


def test_unweighted_mean_would_differ(raw):
    p = write_nc(
        raw / "a.nc", 1995, 2014, "365_day", lambda y, m: np.full((2, 3), 1.0 if m == 2 else 0.0)
    )
    with open_dis(p) as da:
        mean, _ = window_mean(da, C.REFERENCE)
    assert np.allclose(mean, 28 / 365) and not np.allclose(mean, 1 / 12)


def test_seasonal_pattern_ratio_is_mean_of_future_over_mean_of_reference(raw):
    hv = lambda y, m: np.full((2, 3), 10.0 + m)
    fv = lambda y, m: np.full((2, 3), 2 * (10.0 + m))
    h, f = make_member(
        raw,
        Manifest(raw / "hm.json", raw),
        Manifest(raw / "fm.json", raw),
        "h08",
        "gfdl-esm4",
        "ssp370",
        hv,
        fv,
        cal="proleptic_gregorian",
    )
    df = member_frame("ZZZ", "h08", "gfdl-esm4", "ssp370", h, f)

    def wmean(a, b):  # independent day-weighted mean of the monthly pattern 10 + month, Gregorian
        d = [
            (pd.Period(f"{y}-{m:02d}").days_in_month, 10.0 + m)
            for y in range(a, b + 1)
            for m in range(1, 13)
        ]
        return sum(w * v for w, v in d) / sum(w for w, _ in d)

    expected = 2 * wmean(2041, 2070) / wmean(1995, 2014)
    assert np.allclose(df["delta_dis"], expected, rtol=1e-12)
    assert expected != 2.0  # leap years differ between the windows, so time weighting is visible


def test_missing_step_makes_the_cell_incomplete_and_never_a_partial_mean(raw):
    def holes(data, months):
        i = months.index((2050, 6))
        data[i, 0, 0] = 1e20  # decoded to NaN
        return data

    hp, fp = raw / "h.nc", raw / "f.nc"
    write_nc(hp, 1850, 2014, "365_day", const(10.0))
    write_nc(fp, 2015, 2100, "365_day", const(10.0), fill=holes)
    df = member_frame("ZZZ", "h08", "gfdl-esm4", "ssp126", hp, fp).set_index(["lat", "lon"])
    bad = df.loc[(10.25, 20.25)]
    assert (
        bad["flag"] == C.FLAG_INCOMPLETE
        and not bad["valid"]
        and np.isnan(bad["delta_dis"])
        and np.isnan(bad["dis_fut_m3s"])
    )
    assert bad["n_steps_fut"] == 359
    assert df["valid"].sum() == 5


def test_all_missing_cell_is_no_data_and_zero_reference_is_flagged(raw):
    def sea_and_dry(y, m):
        a = np.full((2, 3), 5.0)
        a[0, 0] = 1e20  # sea
        a[0, 1] = 0.0  # dry in the reference
        return a

    hp, fp = raw / "h.nc", raw / "f.nc"
    write_nc(hp, 1850, 2014, "365_day", sea_and_dry)
    write_nc(
        fp,
        2015,
        2100,
        "365_day",
        lambda y, m: np.where(sea_and_dry(y, m) == 0, 3.0, sea_and_dry(y, m)),
    )
    df = member_frame("ZZZ", "h08", "gfdl-esm4", "ssp126", hp, fp).set_index(["lat", "lon"])
    assert df.loc[(10.25, 20.25), "flag"] == C.FLAG_NO_DATA
    z = df.loc[(10.25, 20.75)]
    assert (
        z["flag"] == C.FLAG_REF_ZERO
        and np.isnan(z["delta_dis"])
        and z["dis_ref_m3s"] == 0
        and not z["valid"]
    )
    assert np.isfinite(df["delta_dis"]).sum() == 4  # no inf anywhere


def test_window_not_covered_raises(raw):
    p = write_nc(raw / "short.nc", 2000, 2014, "365_day", const(1.0))
    with open_dis(p) as da, pytest.raises(SeriesError, match="expected 240"):
        window_mean(da, C.REFERENCE)


def test_grids_must_match(raw):
    hp = write_nc(raw / "h.nc", 1850, 2014, "365_day", const(1.0))
    fp = raw / "f.nc"
    write_nc(fp, 2015, 2100, "365_day", const(1.0))
    ds = xr.open_dataset(fp).load()
    ds.close()
    ds = ds.assign_coords(lat=ds["lat"] + 0.5)
    fp.unlink()
    ds.to_netcdf(fp)
    with pytest.raises(HydrologyForcingError, match="different grids"):
        member_frame("ZZZ", "h08", "g", "ssp126", hp, fp)


def test_select_file_takes_only_2015soc_and_one_file(raw):
    hm, fm = Manifest(raw / "hm.json", raw), Manifest(raw / "fm.json", raw)
    h = "water/ZZZ/h08/g/historical/dis/h2015.nc"
    hs = "water/ZZZ/h08/g/historical/dis/hhist.nc"
    for rel in (h, hs):
        write_nc(raw / rel, 1850, 1851, "365_day", const(1.0))
    register(raw, hm, h, **entry_kwargs("ZZZ", "h08", "g", "historical"))
    register(raw, hm, hs, **entry_kwargs("ZZZ", "h08", "g", "historical", soc="histsoc"))
    assert (
        select_file([hm, fm], raw, country="ZZZ", ghm="h08", gcm="g", scenario="historical")
        == raw / h
    )
    with pytest.raises(HydrologyForcingError, match="expected exactly 1"):
        select_file([hm, fm], raw, country="ZZZ", ghm="cwatm", gcm="g", scenario="historical")
    (raw / (h + "2")).write_bytes(b"x")
    register(raw, hm, h + "2", **entry_kwargs("ZZZ", "h08", "g", "historical"))
    with pytest.raises(HydrologyForcingError, match="expected exactly 1"):
        select_file([hm, fm], raw, country="ZZZ", ghm="h08", gcm="g", scenario="historical")


def test_select_file_rejects_a_file_that_is_not_intact(raw):
    hm = Manifest(raw / "hm.json", raw)
    rel = "water/ZZZ/h08/g/historical/dis/h.nc"
    write_nc(raw / rel, 1850, 1851, "365_day", const(1.0))
    register(raw, hm, rel, **entry_kwargs("ZZZ", "h08", "g", "historical"))
    (raw / rel).write_bytes(b"truncated")
    with pytest.raises(HydrologyForcingError, match="not intact"):
        select_file([hm], raw, country="ZZZ", ghm="h08", gcm="g", scenario="historical")


def test_build_writes_the_table_with_all_members_and_the_contract(raw, tmp_path):
    hm, fm = Manifest(raw / C.HIST_MANIFEST, raw), Manifest(raw / C.FUT_MANIFEST, raw)
    ghms, gcms, ssps = ("h08", "watergap2-2e"), ("gfdl-esm4",), ("ssp126", "ssp585")
    for ghm in ghms:
        for gcm in gcms:
            for ssp in ssps:
                make_member(
                    raw, hm, fm, ghm, gcm, ssp, const(10.0), const(5.0 if ghm == "h08" else 20.0)
                )
    out = tmp_path / "outputs"
    s = build_hydrology_forcing("ZZZ", root=out, raw_root=raw, ghms=ghms, gcms=gcms, ssps=ssps)
    assert s.n_members == 4 and s.n_rows == 24 and s.n_valid == 24 and s.flag_counts == {"ok": 24}
    t = pd.read_parquet(s.hydrology_forcing)
    assert list(t.columns) == list(C.HydrologyForcingRow.model_fields)
    assert set(t.groupby("ghm")["delta_dis"].mean().round(6)) == {0.5, 2.0}
    assert s.hydrology_forcing.parent == out / "ZZZ" / "hydrology_forcing" / "data"


def test_a_dis_file_altered_at_the_same_size_stops_the_build(raw, tmp_path):
    hm, fm = Manifest(raw / C.HIST_MANIFEST, raw), Manifest(raw / C.FUT_MANIFEST, raw)
    h, _ = make_member(raw, hm, fm, "h08", "gfdl-esm4", "ssp126", const(10.0), const(5.0))
    data = bytearray(h.read_bytes())
    data[-1] ^= 0xFF
    h.write_bytes(bytes(data))
    with pytest.raises(IntegrityError, match="sha256 differs"):
        build_hydrology_forcing("ZZZ", root=tmp_path / "outputs", raw_root=raw, ghms=("h08",), gcms=("gfdl-esm4",), ssps=("ssp126",))
    assert not (tmp_path / "outputs").exists()


def test_ensemble_constants_follow_the_methodology():
    assert C.GHMS == ("h08", "miroc-integ-land", "watergap2-2e") and "cwatm" not in C.GHMS  # L-270
    assert len(C.GCMS) == 5 and C.SSPS == ("ssp126", "ssp370", "ssp585")
    assert (C.REFERENCE.start, C.REFERENCE.end, C.FUTURE.start, C.FUTURE.end) == (
        1995,
        2014,
        2041,
        2070,
    )
