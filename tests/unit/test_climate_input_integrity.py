"""M-F4-08: an F4 build re-hashes every file it consumes, and on a real country refuses a manifest that is not the pinned one."""

from __future__ import annotations

import json
import os
import shutil

import pytest
import yaml

from geofrea.climate_acquisition import integrity
from geofrea.climate_acquisition.integrity import (
    IntegrityError,
    check_pinned_manifest,
    verify_files,
)
from geofrea.climate_acquisition.manifest import Manifest, sha256_file
from geofrea.climate_forcing_v2 import pipeline as v2
from geofrea.core import preregistration as prereg
from tests.unit.test_climate_forcing_v2_wiring import EXPERIMENTS, world  # noqa: F401  (fixture)


def _flip_last_byte(path):
    """Change the content and keep the size and the modification time."""
    stat = path.stat()
    data = bytearray(path.read_bytes())
    data[-1] ^= 0xFF
    path.write_bytes(bytes(data))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert path.stat().st_size == stat.st_size


@pytest.mark.parametrize("name", ["gfdl-esm4_historical_rsds_1995_2004.nc", "ukesm1-0-ll_ssp585_sfcwind_2045_2048.nc"])
def test_a_consumed_file_altered_at_the_same_size_stops_the_build_before_any_product(world, name):  # noqa: F811
    tmp_path, _, _ = world
    _flip_last_byte(tmp_path / name)
    with pytest.raises(IntegrityError, match="sha256 differs"):
        v2.build_forcing_v2("PRT", EXPERIMENTS, root=tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_a_consumed_file_without_a_recorded_hash_is_refused(world):  # noqa: F811
    tmp_path, man, _ = world
    man.entries["gfdl-esm4_ssp126_tas_2041_2044.nc"]["sha256"] = None
    with pytest.raises(IntegrityError, match="no recorded sha256"):
        v2.build_forcing_v2("PRT", EXPERIMENTS, root=tmp_path / "out")


def test_only_the_consumed_files_are_hashed(world):  # noqa: F811
    tmp_path, man, _ = world
    n = v2.verify_forcing_inputs("PRT", v2.acquisition_manifest()[2], man, tmp_path)
    # 2 models x 3 variables x (2 reference blocks + 2 scenarios x 2 future windows)
    assert n == len(man.entries) == 36
    (tmp_path / "unrelated.nc").write_bytes(b"x")
    man.entries["unrelated.nc"] = {**next(iter(man.entries.values())), "country": "IND"}
    assert v2.verify_forcing_inputs("PRT", v2.acquisition_manifest()[2], man, tmp_path) == 36


def test_an_absent_file_is_named(tmp_path):
    with pytest.raises(IntegrityError, match="absent"):
        verify_files({tmp_path / "gone.nc": "0" * 64})


def test_the_pin_binds_a_real_country_and_not_a_synthetic_one(tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.mkdir()
    repo_config = integrity.CONFIG_PATH.parent
    shutil.copy(repo_config / "parameters.json", config / "parameters.json")
    manifest = tmp_path / "m.json"
    manifest.write_text(json.dumps({"schema_version": 1, "entries": {"a.nc": {"sha256": "1" * 64, "size_bytes": 1}}}), encoding="utf-8")
    acquisition = yaml.safe_load((repo_config / "climate_acquisition.yaml").read_text(encoding="utf-8"))
    acquisition["manifest_pin"] = prereg.manifest_identity(manifest)
    (config / "climate_acquisition.yaml").write_text(yaml.safe_dump(acquisition), encoding="utf-8")
    monkeypatch.setattr(integrity, "CONFIG_PATH", config / "climate_acquisition.yaml")

    check_pinned_manifest("PRT", manifest)
    manifest.write_text(manifest.read_text(encoding="utf-8").replace("1" * 64, "2" * 64), encoding="utf-8")
    with pytest.raises(IntegrityError, match="not the pinned one"):
        check_pinned_manifest("PRT", manifest)
    check_pinned_manifest("ZZZ", manifest)


def test_a_hazard_crop_altered_at_the_same_size_stops_the_hazard_context(world, monkeypatch):  # noqa: F811
    from geofrea.data_acquisition.isimip3b_registry import Isimip3bRegistry, Isimip3bRegistryEntry

    tmp_path, _, _ = world
    registry = Isimip3bRegistry()
    for model in ("gfdl-esm4", "ukesm1-0-ll"):
        for experiment in ("historical", "ssp126", "ssp585"):
            for variable in ("tasmax", "pr"):
                path = tmp_path / f"hz_{model}_{experiment}_{variable}.nc"
                path.write_bytes(b"crop")
                registry.entries[f"isimip3b/{model}/{experiment}/{variable}/PRT"] = Isimip3bRegistryEntry(
                    gcm=model, scenario=experiment, variable=variable, country_code="PRT", path=str(path),
                    source_sha256=sha256_file(path), size_bytes=4, copied_from="t")
    cfg = {**v2.acquisition_manifest()[2]}
    monkeypatch.setattr(v2, "acquisition_manifest", lambda: (Manifest(tmp_path / "m.json", tmp_path), tmp_path, cfg))
    monkeypatch.setattr(v2.Isimip3bRegistry, "load", classmethod(lambda cls, _p: registry))
    monkeypatch.setattr(v2, "hazard_models", lambda *_a: {"gfdl-esm4": True, "ukesm1-0-ll": True})
    _flip_last_byte(tmp_path / "hz_ukesm1-0-ll_ssp585_pr.nc")
    with pytest.raises(IntegrityError, match="hz_ukesm1-0-ll_ssp585_pr.nc: sha256 differs"):
        v2.build_hazard_context_v2("PRT", EXPERIMENTS, root=tmp_path / "out")
