"""F4 v2 as an opt-in path of the orchestrator (M-F4-01 option B, DEC-109): selection, forcing.parquet, member integrity, F5/F6 consumption.

Synthetic ISIMIP3b crops on a 4 x 3 native grid; no real data and no network.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr
import yaml

import main
from geofrea.climate_acquisition.manifest import Manifest, sha256_file
from geofrea.climate_forcing import pipeline as v1_pipeline
from geofrea.climate_forcing.figures import read_members
from geofrea.climate_forcing.forcing import ForcingContractError, assert_forcing_usable
from geofrea.climate_forcing.members import REFERENCE_MEMBER_ID, member_id
from geofrea.climate_forcing_v2 import pipeline as v2
from geofrea.climate_forcing_v2 import runner
from geofrea.climate_forcing_v2.contracts import MemberKey, Window
from geofrea.lcoe_modeling.inputs import read_member_ids
from geofrea.technical_potential.pipeline import _forcing_by_member

EXPERIMENTS = main.EXPERIMENTS_YAML
LAT, LON = np.arange(37.25, 39.0, 0.5), np.arange(-9.25, -7.5, 0.5)
CFG = {
    "gcms": ["gfdl-esm4", "ukesm1-0-ll"],
    "scenarios": ["ssp126", "ssp585"],
    "future_window": {"start": 2041, "end": 2044},
    "extra_future_windows": [{"start": 2045, "end": 2048}],
    "manifest_file": "m.json",
}
# (rsds, tas, wind) of the historical series, and the ratios / increase of each (model, ssp)
HIST = (200.0, 290.0, 4.0)
CHANGE = {("gfdl-esm4", "ssp126"): (1.05, 2.0, 0.75), ("gfdl-esm4", "ssp585"): (1.10, 3.0, 0.90),
          ("ukesm1-0-ll", "ssp126"): (1.02, 2.5, 1.10), ("ukesm1-0-ll", "ssp585"): (0.97, 4.0, 1.20)}


def _nc(path, variable, y0, y1, value):
    t = pd.date_range(f"{y0}-01-01", f"{y1}-12-31", freq="D")
    xr.Dataset({variable: (("time", "lat", "lon"), np.full((len(t), len(LAT), len(LON)), value, dtype="float32"))},
               coords={"time": t, "lat": LAT, "lon": LON}).to_netcdf(path)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A manifest of synthetic files for two models, the reference window and two future windows; the aligned mask and the cells are replaced."""
    man = Manifest(tmp_path / "m.json", tmp_path)

    def add(model, scen, var, y0, y1, value):
        f = tmp_path / f"{model}_{scen}_{var}_{y0}_{y1}.nc"
        _nc(f, var, y0, y1, value)
        man.add(f.name, {
            "sha256": sha256_file(f), "size_bytes": f.stat().st_size, "url": "u", "accessed_utc": "2026-12-07T00:00:00Z",
            "bbox": [-9.5, -7.0, 37.0, 39.0], "gcm": model, "ghm": None, "scenario": scen, "variable": var, "country": "PRT",
            "period": [y0, y1], "time_step": "daily", "spatial_resolution_deg": 0.5, "origin": "isimip_server",
            "effective_source": "t", "isimip_file": "x", "soc": None, "source_sha256": None})

    for model in CFG["gcms"]:
        for i, var in enumerate(("rsds", "tas", "sfcwind")):
            add(model, "historical", var, 1995, 2004, HIST[i])
            add(model, "historical", var, 2005, 2014, HIST[i])
            for scen in CFG["scenarios"]:
                c = CHANGE[(model, scen)]
                value = (HIST[0] * c[0], HIST[1] + c[1], HIST[2] * c[2])[i]
                add(model, scen, var, 2041, 2044, value)
                add(model, scen, var, 2045, 2048, value)
    cells = pd.DataFrame({"cell_id": np.arange(6, dtype="int64"), "lat_c": [37.6, 37.9, 38.2, 38.4, 38.1, 37.8],
                          "lon_c": [-8.9, -8.6, -8.4, -8.1, -8.8, -8.3]})
    monkeypatch.setattr(v2, "acquisition_manifest", lambda: (man, tmp_path, CFG))
    monkeypatch.setattr(v2, "country_cells", lambda _p: cells)
    monkeypatch.setattr(v2, "_aligned_mask", lambda iso: tmp_path / "unused.tif")
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(tmp_path / "data"))
    return tmp_path, man, cells


# ------------------------------------------------------------------------------------------------------------ selection (opt-in)
def test_v1_is_the_default_and_v2_must_be_chosen():
    assert main._parse_args([]).f4_version == "v1"
    assert main._parse_args(["PRT", "--f4-version", "v2"]).f4_version == "v2"
    with pytest.raises(SystemExit):
        main._parse_args(["--f4-version", "v3"])


def test_the_v2_path_runs_only_its_three_phases_in_order():
    assert runner.validate_phases(["climate_maps", "climate_forcing"]) == ["climate_forcing", "climate_maps"]
    with pytest.raises(ValueError, match="technical_potential"):
        runner.validate_phases(["climate_forcing", "technical_potential"])


def test_the_v2_root_is_not_the_historical_root(monkeypatch, tmp_path):
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(tmp_path))
    assert v2.outputs_root() == tmp_path / "outputs_f4v2"
    assert v2.data_dir("PRT", "climate_forcing") == tmp_path / "outputs_f4v2" / "PRT" / "climate_forcing" / "data"
    from geofrea.core import paths

    assert paths.outputs_dir() == tmp_path / "outputs"
    assert v2.v2_manifest_path("PRT").parent.parent == tmp_path / "outputs_f4v2"


def test_v1_forcing_builder_is_not_aware_of_v2():
    assert "climate_forcing_v2" not in Path(v1_pipeline.__file__).read_text(encoding="utf-8")


# ------------------------------------------------------------------------------------------------------------ member identity
def test_member_ids_of_the_two_chains_cannot_be_confused():
    v1 = member_id("gfdl_esm4", "SSP1-2.6", (2041, 2070))
    v2id = MemberKey("gfdl-esm4", "ssp126", Window(2041, 2070)).id
    assert v1 == "m_gfdl_esm4_ssp126_2041_2070" and v2id == "v2_gfdl-esm4_r1i1p1f1_ssp126_2041_2070"
    assert not re.match(r"^m_", v2id) and not v1.startswith("v2_")
    for key in (MemberKey(m, s, Window(2041, 2070)) for m in ("mpi-esm1-2-hr", "ukesm1-0-ll") for s in ("ssp126", "ssp370", "ssp585")):
        assert MemberKey.parse(key.id) == key and key.id.startswith("v2_")


# ------------------------------------------------------------------------------------------------------------ forcing.parquet
def test_forcing_is_generated_with_analytical_values_and_intact_members(world):
    tmp_path, _, cells = world
    summary = v2.build_forcing_v2("PRT", EXPERIMENTS, root=tmp_path / "out")
    core = summary["tables"]["core"]
    df = pd.read_parquet(core["forcing"])
    assert list(df.columns) == ["cell_id", "member", "delta_rsds", "dT", "delta_wind", "dT_isolated_native_cell"]
    assert df["member"].astype(str).iloc[0] == REFERENCE_MEMBER_ID
    members = list(dict.fromkeys(df["member"].astype(str)))
    assert members == [REFERENCE_MEMBER_ID] + [f"v2_{m}_{'r1i1p1f2' if m.startswith('ukesm') else 'r1i1p1f1'}_{s}_2041_2044" for m in CFG["gcms"] for s in CFG["scenarios"]]
    assert len(df) == len(cells) * len(members) and not df.isna().any().any()
    assert not df.duplicated(["cell_id", "member"]).any()
    for (model, ssp), (r, dt, w) in CHANGE.items():
        rows = df[df["member"].astype(str).str.contains(f"{model}_") & df["member"].astype(str).str.contains(f"_{ssp}_")]
        assert len(rows) == len(cells)
        assert np.allclose(rows["delta_rsds"], r, atol=1e-5) and np.allclose(rows["dT"], dt, atol=1e-5) and np.allclose(rows["delta_wind"], w, atol=1e-5)
    masked = pd.read_parquet(core["forcing_masked"])
    assert len(masked) == 0 and list(masked.columns) == ["cell_id", "member", "delta_wind", "reason"]


def test_the_sensitivity_window_goes_to_its_own_pair_and_never_into_the_core_table(world):
    tmp_path, _, cells = world
    summary = v2.build_forcing_v2("PRT", EXPERIMENTS, root=tmp_path / "out")
    sens = summary["tables"]["sensitivity_2071_2100"]
    df = pd.read_parquet(sens["forcing"])
    assert set(df["member"].astype(str)) and all(m.endswith("_2045_2048") for m in df["member"].astype(str).unique())
    assert REFERENCE_MEMBER_ID not in set(df["member"].astype(str)) and len(df) == len(cells) * 4
    core_members = set(pd.read_parquet(summary["tables"]["core"]["forcing"])["member"].astype(str))
    assert not any(m.endswith("_2045_2048") for m in core_members)


def test_a_cell_without_a_valid_factor_stops_the_build(world, monkeypatch):
    tmp_path, _, cells = world
    far = cells.copy()
    far.loc[0, "lat_c"] = 45.0  # outside the native crop: never extrapolated
    monkeypatch.setattr(v2, "country_cells", lambda _p: far)
    with pytest.raises(Exception, match="no valid change factor"):
        v2.build_forcing_v2("PRT", EXPERIMENTS, root=tmp_path / "out")


# ------------------------------------------------------------------------------------------------------------ F5, F6 and the maps read it
def test_f5_f6_and_the_figures_read_the_v2_tables(world):
    tmp_path, _, cells = world
    summary = v2.build_forcing_v2("PRT", EXPERIMENTS, root=tmp_path / "out")
    core = summary["tables"]["core"]
    forcing = pd.read_parquet(core["forcing"])
    masked = pd.read_parquet(core["forcing_masked"])
    doc = yaml.safe_load(Path(core["members"]).read_text(encoding="utf-8"))
    ids = [m["member"] for m in doc["members"]]
    assert doc["f4_version"] == "v2" and ids[0] == REFERENCE_MEMBER_ID and doc["n_members"] == 5
    # F6: member list by required channels
    assert read_member_ids(core["members"], ("resource_wind",)) == ids
    # F5: the member guard, the per-member view and the channel declarations
    assert_forcing_usable(forcing.assign(member=forcing["member"].astype(str)), masked, cells["cell_id"].to_numpy(), ids, ("resource_rsds", "resource_tas", "resource_wind"))
    by_member = _forcing_by_member(forcing, coded=True)
    assert set(by_member) == set(ids) and all(len(v) == len(cells) for v in by_member.values())
    channels = {m["member"]: m["channels"] for m in doc["members"]}
    assert channels["m0"]["hazard"] is False and all(channels[i]["resource_wind"] for i in ids)
    # a member the table does not hold fails the guard (integrity)
    with pytest.raises(ForcingContractError):
        assert_forcing_usable(forcing.assign(member=forcing["member"].astype(str)), masked, cells["cell_id"].to_numpy(), [*ids, "v2_unknown_r1i1p1f1_ssp126_2041_2044"], ("resource_wind",))
    # the figures read the same file
    info = read_members(core["members"])
    assert [i.member for i in info] == ids[1:] and {i.gcm for i in info} == {"GFDL-ESM4", "UKESM1-0-LL"} and info[0].lat_res_deg == 0.5


def test_members_yaml_records_the_sources_with_their_hashes(world):
    tmp_path, man, _ = world
    summary = v2.build_forcing_v2("PRT", EXPERIMENTS, root=tmp_path / "out")
    doc = yaml.safe_load(Path(summary["tables"]["core"]["members"]).read_text(encoding="utf-8"))
    entry = doc["members"][1]
    assert entry["realization"] == "r1i1p1f1" and entry["ssp"] == "SSP1-2.6" and entry["window"] == "2041-2044"
    assert entry["sources"] and all(s["sha256"] == man.entries[s["path"]]["sha256"] for s in entry["sources"])
    assert entry["wind_factor_diagnostic"]["fraction_outside_range"] == 0.0  # reported, never applied


# ------------------------------------------------------------------------------------------------------------ resumable run record
def test_plan_resumes_only_what_the_record_proves_intact(world):
    tmp_path, _, _ = world
    root = tmp_path / "out"
    assert runner.plan("PRT", list(runner.ORDER), [], root) == [(p, "execute") for p in runner.ORDER]
    f = root / "PRT" / "climate_forcing" / "data" / "x.parquet"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"abc")
    v2.record_phase("PRT", "climate_forcing", "success", [f], {"scale": "0p05deg"}, root)
    got = dict(runner.plan("PRT", list(runner.ORDER), [], root))
    assert got["climate_forcing"] == "resume" and got["hazard_context"] == "execute"
    assert dict(runner.plan("PRT", list(runner.ORDER), ["climate_forcing"], root))["climate_forcing"] == "execute"
    f.write_bytes(b"abd")  # same size, different content: the hash catches it
    assert dict(runner.plan("PRT", list(runner.ORDER), [], root))["climate_forcing"] == "execute"
    v2.record_phase("PRT", "climate_forcing", "failed", [], {"scale": "0p05deg"}, root)
    assert dict(runner.plan("PRT", list(runner.ORDER), [], root))["climate_forcing"] == "execute"


def test_the_historical_outputs_are_never_written(world):
    tmp_path, _, _ = world
    v2.build_forcing_v2("PRT", EXPERIMENTS, root=tmp_path / "out")
    assert not (tmp_path / "data" / "outputs").exists()


# ------------------------------------------------------------------------------------------------------------ hazard coverage
def test_hazard_channel_needs_every_file_of_the_model(tmp_path):
    from geofrea.data_acquisition.isimip3b_registry import Isimip3bRegistry, Isimip3bRegistryEntry

    reg = Isimip3bRegistry()
    for model in ("gfdl-esm4", "mpi-esm1-2-hr"):
        for scen in ("historical", "ssp126", "ssp370", "ssp585"):
            for var in ("tasmax", "pr"):
                if (model, scen, var) == ("mpi-esm1-2-hr", "ssp585", "pr"):
                    continue  # one missing file excludes the whole model: no partial channel
                p = tmp_path / f"{model}_{scen}_{var}.nc"
                p.write_bytes(b"x")
                reg.entries[f"isimip3b/{model}/{scen}/{var}/PRT"] = Isimip3bRegistryEntry(
                    gcm=model, scenario=scen, variable=var, country_code="PRT", path=str(p), source_sha256="0" * 64, size_bytes=1, copied_from="t")
    got = v2.hazard_models(reg, "PRT", ["gfdl-esm4", "mpi-esm1-2-hr", "ukesm1-0-ll"])
    assert got == {"gfdl-esm4": True, "mpi-esm1-2-hr": False, "ukesm1-0-ll": False}
