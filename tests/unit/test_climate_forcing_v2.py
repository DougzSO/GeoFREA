"""F4 v2 modules (ISIMIP3b chain): synthetic series, independence from the orchestrator, F5, F6 and the CMIP6 chain."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from geofrea.climate_acquisition.manifest import Manifest, sha256_file
from geofrea.climate_forcing_v2.contracts import FACTOR_COLUMNS, MemberKey, Window
from geofrea.climate_forcing_v2.diagnostics import wind_report
from geofrea.climate_forcing_v2.factors import change_factors, neighbourhood_mean
from geofrea.climate_forcing_v2.inputs import SelectionError, select_files
from geofrea.climate_forcing_v2.products import write_member
from geofrea.climate_forcing_v2.series import SeriesError, annual_mean, load_series

SRC = Path(__file__).resolve().parents[2] / "src" / "geofrea"
LAT, LON = np.arange(37.25, 39.0, 0.5), np.arange(-9.25, -7.5, 0.5)


def _block(path, variable, y0, y1, value, units="K"):
    t = pd.date_range(f"{y0}-01-01", f"{y1}-12-31", freq="D")
    data = np.full((len(t), len(LAT), len(LON)), value, dtype="float64")
    xr.Dataset({variable: (("time", "lat", "lon"), data, {"units": units})}, coords={"time": t, "lat": LAT, "lon": LON}).to_netcdf(path)
    return path


def _series(tmp_path, tag, y0, value, variable="tas"):
    a = _block(tmp_path / f"{tag}_{variable}_a.nc", variable, y0, y0 + 1, value)
    b = _block(tmp_path / f"{tag}_{variable}_b.nc", variable, y0 + 2, y0 + 3, value)
    return [a, b]


def test_member_key_keeps_the_ensemble_label_and_round_trips():
    k = MemberKey("ukesm1-0-ll", "ssp126", Window(2041, 2070))
    assert k.ensemble == "r1i1p1f2" and k.id == "v2_ukesm1-0-ll_r1i1p1f2_ssp126_2041_2070"
    assert MemberKey.parse(k.id) == k
    other = MemberKey("ukesm1-0-ll", "ssp126", Window(2041, 2070), "r2i1p1f2")
    assert other.id != k.id  # two ensemble members of one model never collide
    assert MemberKey("gfdl-esm4", "ssp126", Window(2071, 2100)).id.endswith("_2071_2100")
    with pytest.raises(ValueError):
        MemberKey.parse("m_gfdl_esm4_ssp126_2041_2070")  # a v1 id is not a v2 id
    with pytest.raises(ValueError):
        Window(2070, 2041)


def test_series_reads_blocks_and_reduces_to_the_annual_mean(tmp_path):
    da = load_series(_series(tmp_path, "f", 2041, 290.0), "tas", Window(2041, 2044))
    assert da.sizes["time"] == 1461
    assert float(annual_mean(da).mean()) == pytest.approx(290.0)


def test_incomplete_overlapping_or_duplicated_series_are_refused(tmp_path):
    files = _series(tmp_path, "f", 2041, 290.0)
    with pytest.raises(SeriesError, match="years missing"):
        load_series(files[:1], "tas", Window(2041, 2044))
    dup = _block(tmp_path / "dup.nc", "tas", 2042, 2043, 290.0)
    with pytest.raises(SeriesError, match="duplicate"):
        load_series([*files, dup], "tas", Window(2041, 2044))
    short = _block(tmp_path / "short.nc", "tas", 2041, 2041, 290.0)
    with xr.open_dataset(short) as d0:
        ds = d0.isel(time=slice(0, 300)).load()
    short.unlink()
    ds.to_netcdf(short)
    with pytest.raises(SeriesError, match="fewer than 365"):
        load_series([short, *files[1:]], "tas", Window(2041, 2041))
    with pytest.raises(SeriesError, match="no files"):
        load_series([], "tas", Window(2041, 2044))


def _annual(tmp_path, tag, rsds, tas, wind):
    out = {}
    for var, val in (("rsds", rsds), ("tas", tas), ("sfcwind", wind)):
        out[var] = annual_mean(load_series(_series(tmp_path, f"{tag}{var}", 2041, val, var), var, Window(2041, 2044)))
    return out


def test_change_factors_on_an_analytical_case(tmp_path):
    f = change_factors(_annual(tmp_path, "r", 200.0, 290.0, 4.0), _annual(tmp_path, "f", 210.0, 292.5, 3.0))
    assert np.allclose(f["delta_rsds"], 1.05) and np.allclose(f["dT"], 2.5) and np.allclose(f["delta_wind"], 0.75)


def test_change_factors_refuse_undefined_ratios_and_mismatched_grids(tmp_path):
    ok = _annual(tmp_path, "a", 200.0, 290.0, 4.0)
    zero = _annual(tmp_path, "z", 0.0, 290.0, 4.0)
    with pytest.raises(ValueError, match="rsds"):
        change_factors(zero, ok)
    shifted = {k: v.isel(lat=slice(0, 2)) for k, v in ok.items()}
    with pytest.raises(ValueError, match="grids differ"):
        change_factors(ok, shifted)
    with pytest.raises(KeyError):
        change_factors({"rsds": ok["rsds"]}, ok)
    with pytest.raises(ValueError):
        neighbourhood_mean(ok["tas"], 2)


def test_neighbourhood_mean_damps_a_single_low_cell():
    f = xr.DataArray(np.full((5, 5), 4.0), coords={"lat": np.arange(5) * 0.5, "lon": np.arange(5) * 0.5}, dims=("lat", "lon"))
    f[2, 2] = 0.01
    assert float(neighbourhood_mean(f, 3)[2, 2]) > 3.0  # the ratio cannot explode on one near-zero cell


def test_wind_report_counts_but_masks_nothing():
    v = xr.DataArray(np.array([0.4, 0.8, 1.0, 1.2, 1.6]))
    rep = wind_report(v, [(0.5, 1.5), (0.7, 1.3)])
    assert rep["masked_share"] == {"0.5-1.5": pytest.approx(0.4), "0.7-1.3": pytest.approx(0.4)} and rep["cells"] == 5
    assert v.size == 5 and float(v.min()) == 0.4  # the input is unchanged


def _manifest(tmp_path, files, country="PRT", model="gfdl-esm4", scen="ssp126", var="tas", periods=None):
    man = Manifest(tmp_path / "m.json", tmp_path)
    for f, per in zip(files, periods, strict=True):
        man.add(f.name, {
            "sha256": sha256_file(f), "size_bytes": f.stat().st_size, "url": "u", "accessed_utc": "2026-12-05T00:00:00Z",
            "bbox": [-9.5, -7.0, 37.0, 39.0], "gcm": model, "ghm": None, "scenario": scen, "variable": var, "country": country,
            "period": per, "time_step": "daily", "spatial_resolution_deg": 0.5, "origin": "isimip_server",
            "effective_source": "t", "isimip_file": "x", "soc": None, "source_sha256": None})
    return man


def test_selection_requires_a_gap_free_cover_of_intact_files(tmp_path):
    files = _series(tmp_path, "s", 2041, 290.0)
    man = _manifest(tmp_path, files, periods=[[2041, 2042], [2043, 2044]])
    got = select_files(man, tmp_path, country="PRT", model="gfdl-esm4", scenario="ssp126", variable="tas", window=Window(2041, 2044))
    assert got == [tmp_path / f.name for f in files]
    with pytest.raises(SelectionError, match="do not cover"):
        select_files(man, tmp_path, country="PRT", model="gfdl-esm4", scenario="ssp126", variable="tas", window=Window(2041, 2046))
    with pytest.raises(SelectionError, match="no file"):
        select_files(man, tmp_path, country="BRA", model="gfdl-esm4", scenario="ssp126", variable="tas", window=Window(2041, 2044))
    gap = _manifest(tmp_path, files, periods=[[2041, 2042], [2044, 2045]])
    with pytest.raises(SelectionError, match="gap"):
        select_files(gap, tmp_path, country="PRT", model="gfdl-esm4", scenario="ssp126", variable="tas", window=Window(2041, 2045))
    files[0].write_bytes(b"corrupt")
    with pytest.raises(SelectionError, match="not intact"):
        select_files(man, tmp_path, country="PRT", model="gfdl-esm4", scenario="ssp126", variable="tas", window=Window(2041, 2044))


def test_products_are_atomic_idempotent_and_resume_after_a_crash(tmp_path, monkeypatch):
    inputs = _series(tmp_path, "p", 2041, 290.0)
    f = change_factors(_annual(tmp_path, "r", 200.0, 290.0, 4.0), _annual(tmp_path, "f", 210.0, 292.0, 4.0))
    key, out = MemberKey("gfdl-esm4", "ssp126", Window(2041, 2044)), tmp_path / "out"
    assert write_member(out, key, f, inputs) == "written"
    table = out / f"{key.id}.parquet"
    df = pd.read_parquet(table)
    assert list(df.columns) == list(FACTOR_COLUMNS) and df["member"].eq(key.id).all() and len(df) == len(LAT) * len(LON)
    stamp = (table.read_bytes(), table.stat().st_mtime_ns)
    assert write_member(out, key, f, inputs) == "cached"
    assert (table.read_bytes(), table.stat().st_mtime_ns) == stamp  # an intact member is not rewritten
    # an input that changes invalidates the member
    inputs[0].write_bytes(inputs[0].read_bytes() + b"x")
    assert write_member(out, key, f, inputs) == "written"
    # a crash between the table and the manifest leaves no manifest, and the rerun completes
    (out / f"{key.id}.manifest.json").unlink()
    assert write_member(out, key, f, inputs) == "written"
    assert json.loads((out / f"{key.id}.manifest.json").read_text(encoding="utf-8"))["rows"] == len(df)
    assert not list(out.glob("*.part"))


def test_a_table_with_nan_is_never_published(tmp_path):
    inputs = _series(tmp_path, "p", 2041, 290.0)
    f = change_factors(_annual(tmp_path, "r", 200.0, 290.0, 4.0), _annual(tmp_path, "f", 210.0, 292.0, 4.0))
    f["dT"][0, 0] = np.nan
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="NaN"):
        write_member(out, MemberKey("gfdl-esm4", "ssp126", Window(2041, 2044)), f, inputs)
    assert not list(out.glob("*"))


# ---------------------------------------------------------------- independence and regression
def _imports(path: Path) -> set[str]:
    return set(re.findall(r"^\s*(?:from|import)\s+([\w.]+)", path.read_text(encoding="utf-8"), flags=re.MULTILINE))


INTEGRATION_LAYER = {"pipeline.py", "__init__.py"}  # the only files that may import the shared chain (wiring of the orchestrator, DEC-109, DEC-111)
# the presentation module (DEC-146) is not part of that layer: it imports exactly these modules of the shared code, and no v2 module imports it
MAPS_SHARED_IMPORTS = {"geofrea.climate_forcing.figures", "geofrea.core", "geofrea.core.scale", "geofrea.viz.context"}


def test_v2_core_modules_import_nothing_from_the_cmip6_chain_f5_f6_or_the_orchestrator():
    banned = ("geofrea.climate_forcing", "geofrea.technical_potential", "geofrea.lcoe_modeling", "geofrea.core", "main")
    for p in (SRC / "climate_forcing_v2").glob("*.py"):
        if p.name in INTEGRATION_LAYER:
            continue
        if p.name == "maps.py":
            assert {mod for mod in _imports(p) if mod.startswith(("geofrea", "main"))} == MAPS_SHARED_IMPORTS
            continue
        for mod in _imports(p):
            assert not any(mod == b or mod.startswith(b + ".") for b in banned), f"{p.name} imports {mod}"


def test_no_v2_module_imports_the_maps_module():
    pattern = r"^\s*(?:from\s+(?:\.|geofrea\.climate_forcing_v2\.)maps\b|from\s+(?:\.|geofrea\.climate_forcing_v2)\s+import[^\n]*\bmaps\b)"
    for p in (SRC / "climate_forcing_v2").glob("*.py"):
        assert not re.search(pattern, p.read_text(encoding="utf-8"), flags=re.MULTILINE), p.name


def test_only_main_reads_the_v2_package_and_only_through_its_pipeline_and_its_maps():
    for p in SRC.rglob("*.py"):
        if "climate_forcing_v2" in p.parts:
            continue
        if p == SRC / "core" / "code_fingerprint.py":  # names the package in the fingerprint roots and imports none of it (DEC-146)
            assert not any("climate_forcing_v2" in mod for mod in _imports(p))
            continue
        assert "climate_forcing_v2" not in p.read_text(encoding="utf-8"), p  # no phase, F5 or F6 module imports v2
    main = (SRC.parents[1] / "main.py").read_text(encoding="utf-8")
    assert set(re.findall(r"geofrea\.climate_forcing_v2(?:\.\w+)?", main)) <= {"geofrea.climate_forcing_v2", "geofrea.climate_forcing_v2.pipeline"}  # `maps` is imported as `from ... import maps`
    assert not re.search(r"climate_forcing_v2 import (?!pipeline|maps)", main)
    assert set(re.findall(r"\bv2_maps\.(\w+)", main)) == {"build_maps_v2"}  # main takes nothing else from the maps module


def test_the_cmip6_member_ids_are_unchanged():
    from geofrea.climate_forcing.members import member_id

    assert member_id("gfdl_esm4", "SSP1-2.6", (2041, 2070)) == "m_gfdl_esm4_ssp126_2041_2070"
