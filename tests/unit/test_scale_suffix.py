"""The scale suffix of the file names (`__0p05`, `__0p1`) and the central path functions (M-F3-06, V-07, A-08).

Each point where a reader or a validator would fail without a message has one test here: the glob of the F3 cell tables, the name check and
the index of the figures, the F3 files `main.py` registers, and the scripts that open phase files by name.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest
import rasterio
from PIL import Image
from rasterio.transform import from_origin

import main
from geofrea.core import paths as core_paths
from geofrea.core.content_hash import content_hash
from geofrea.core.deferred_check import CountryCheck, DeferredCheck
from geofrea.core.reference_store import ReferenceStore, StoreConfig
from geofrea.core.scale import SCALE_SUFFIX, SCALES, scaled_name, unscaled_name, use_scale
from geofrea.land_eligibility.cells import eligible_fraction_file
from geofrea.land_eligibility.figures import read_cell_tables
from geofrea.viz import figure_table, mapstyle

REPO = Path(__file__).resolve().parents[2]
SUFFIXES = (("0p05deg", "__0p05"), ("0p1deg", "__0p1"))


def test_every_registered_scale_has_a_suffix():
    assert dict(SUFFIXES) == SCALE_SUFFIX
    assert set(SCALE_SUFFIX) == set(SCALES)


@pytest.mark.parametrize(("scale", "suffix"), SUFFIXES)
def test_the_suffix_goes_before_the_last_extension_of_a_scale_dependent_phase_only(scale, suffix):
    with use_scale(scale):
        assert scaled_name("technical_potential", "potential_wind__central.parquet") == f"potential_wind__central{suffix}.parquet"
        assert scaled_name("lcoe_modeling", "lcoe_nominal_solar__SSP3-7.0.tif") == f"lcoe_nominal_solar__SSP3-7.0{suffix}.tif"
        for phase in ("data_acquisition", "data_quality_audit", "grid_alignment", "siting_layers", "external_inputs", "results_synthesis"):
            assert scaled_name(phase, "poi_counts.json") == "poi_counts.json"


def test_a_name_that_already_has_a_suffix_is_refused():
    with pytest.raises(ValueError, match="already"):
        scaled_name("land_eligibility", "admin1_units__0p05.parquet")


@pytest.mark.parametrize(("_scale", "suffix"), SUFFIXES)
def test_unscaled_name_removes_a_registered_suffix_and_nothing_else(_scale, suffix):
    assert unscaled_name(f"cells_wind__central{suffix}.parquet") == "cells_wind__central.parquet"
    assert unscaled_name("cells_wind__central.parquet") == "cells_wind__central.parquet"


@pytest.mark.parametrize(("scale", "suffix"), SUFFIXES)
def test_output_path_is_the_current_folder_with_the_suffixed_name(tmp_path, monkeypatch, scale, suffix):
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(tmp_path))
    directory = "lcoe_modeling" if scale == "0p05deg" else f"lcoe_modeling__{scale}"
    outputs = tmp_path / "outputs" / "PRT"
    with use_scale(scale):
        assert core_paths.output_dir("PRT", "lcoe_modeling", "data") == outputs / directory / "artifacts"
        assert core_paths.output_dir("PRT", "lcoe_modeling", "maps", sub="members") == outputs / directory / "figures" / "members"
        assert core_paths.output_path("PRT", "lcoe_modeling", "data", "supply_curve_wind.parquet") == (
            outputs / directory / "artifacts" / f"supply_curve_wind{suffix}.parquet"
        )
        assert core_paths.output_path("PRT", "grid_alignment", "data", "PRT_grid_aligned.tif") == (
            outputs / "grid_alignment" / "artifacts" / "PRT_grid_aligned.tif"
        )
        assert core_paths.output_path("PRT", "overview", "tables", "PRT_overview.md", outputs=tmp_path / "o").parts[-5] == "o"


def test_an_unknown_kind_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(tmp_path))
    with pytest.raises(ValueError, match="kind"):
        core_paths.output_dir("PRT", "lcoe_modeling", "artifacts")


@pytest.mark.parametrize(("scale", "suffix"), SUFFIXES)
def test_the_cell_tables_of_the_active_scale_are_read_and_no_other(tmp_path, scale, suffix):
    other = next(s for _, s in SUFFIXES if s != suffix)
    frame = pd.DataFrame({"cell_id": [1]})
    for name in (
        f"cells_wind__central{suffix}.parquet",
        f"cells_solar__central{suffix}.parquet",
        f"cells_0p1deg_wind{suffix}.parquet",
        f"cells_hydro__central{other}.parquet",
        "cells_old__central.parquet",
    ):
        frame.to_parquet(tmp_path / name)
    with use_scale(scale):
        assert sorted(read_cell_tables(tmp_path)) == ["solar", "wind"]


@pytest.mark.parametrize(("scale", "suffix"), SUFFIXES)
def test_the_f3_files_main_registers_carry_the_suffix(scale, suffix):
    with use_scale(scale):
        files = main.eligibility_artifact_files(("solar", "wind"), default_scale=scale == "0p05deg")
        assert all(name.endswith((f"{suffix}.parquet", f"{suffix}.tif")) for name in files.values()), files
        assert files["eligibility/eligible_fraction_wind"] == eligible_fraction_file("wind", "central")
        assert files["eligibility/cells_wind__central"] == f"cells_wind__central{suffix}.parquet"


@pytest.mark.parametrize(("scale", "suffix"), SUFFIXES)
def test_a_figure_name_with_the_suffix_follows_the_standard_and_its_path_carries_it(tmp_path, scale, suffix):
    name = mapstyle.figure_filename("PRT", "F4", "hazard-context")
    assert mapstyle.validate_filename(name.replace(".png", f"{suffix}.png"))
    with use_scale(scale):
        assert figure_table.figure_path("PRT", "overview", name, tmp_path) == tmp_path / f"PRT_F4_hazard-context{suffix}.png"


@pytest.mark.parametrize("name", ["PRT_F4_hazard-context__0p2.png", "PRT_F4__hazard-context__0p05.png", "PRT_F4_x__0p05__0p05.png"])
def test_any_other_double_underscore_is_still_refused(name):
    with pytest.raises(ValueError):
        mapstyle.validate_filename(name)


@pytest.mark.parametrize(("scale", "suffix"), SUFFIXES)
def test_the_index_of_a_phase_folder_holds_the_figures_of_the_active_scale_only(tmp_path, scale, suffix):
    other = next(s for _, s in SUFFIXES if s != suffix)
    names = [f"PRT_F4_hazard-context{suffix}.png", f"PRT_F4_hazard-context{other}.png", "PRT_F2a_land-cover.png"]
    for name in names:
        Image.new("RGB", (4, 4)).save(tmp_path / name)
    with use_scale(scale):
        out = mapstyle.write_figures_index(tmp_path, phase="overview")
    assert out.name == f"figures_index{suffix}.json"
    index = json.loads(out.read_text(encoding="utf-8"))
    assert [e["file"] for e in index["figures"]] == [names[0]]
    assert index["nonconforming"] == ["PRT_F2a_land-cover.png"]  # a figure with no scale is reported, not listed as a figure


@pytest.mark.parametrize("script", ["synthetic/validate_zzz_by_hand.py", "audit/audit_potential.py", "audit/f2b_sanity_report.py"])
def test_the_scripts_open_the_files_of_the_scale_phases_by_their_suffixed_names(script):
    """A script that keeps an old name stops the hand validation job, or reports a file as missing."""
    text = (REPO / "scripts" / script).read_text(encoding="utf-8")
    prefixes = ("cells_", "candidates_", "eligible_fraction_", "forcing", "members.yaml", "potential_", "lcoe_summary_", "design_matrix_")
    literals = re.findall(r'(scaled_name\(\s*"[a-z_]+",\s*)?f?"(?:[^"\n]*/)?([^"/\n]+\.(?:parquet|tif|yaml))"', text)
    opened = [(wrapped, name) for wrapped, name in literals if name.startswith(prefixes)]
    assert opened, "the test no longer finds the names this script opens"
    bare = [name for wrapped, name in opened if not wrapped and not re.search(r"(?:__0p05|\{SFX\})\.\w+$", name)]
    assert not bare, bare


def _check_against_unsuffixed_reference(tmp_path, key, old_file, new_file):
    """The deferred check of one artifact of F5: the reference round keeps `old_file`, the run wrote `new_file`; the report entry of the phase."""
    store = ReferenceStore(tmp_path / "references", StoreConfig(raster_phases=("technical_potential",)))
    old_entry = {"phase": "technical_potential", "content_sha256": content_hash(old_file), "sha256": "old"}
    phases = {"technical_potential": {"config_fingerprint": "same"}}
    store.publish_files(
        "ZZZ", "r1", {f"outputs/ZZZ/{old_file.name}": (old_file, None, {})}, manifest_data={"artifacts": {key: old_entry}, "phases": phases}
    )
    manifest = SimpleNamespace(
        artifacts={
            key: SimpleNamespace(
                phase="technical_potential", content_sha256=content_hash(new_file), sha256="new", path=SimpleNamespace(resolve=lambda: new_file)
            )
        },
        phases={"technical_potential": SimpleNamespace(config_fingerprint="same", code_fingerprint="code")},
    )
    check = CountryCheck(iso="ZZZ", baseline=None, baseline_label="references/latest", phases=("technical_potential",))
    DeferredCheck(check, tmp_path / "report.json", store).after_phase(manifest, "technical_potential")
    entry = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["phases"]["technical_potential"]
    assert entry["n_artifacts"] == 1  # the check compared the artifact: it did not pass on an empty set
    return entry


def _summary(folder, name, path, capacity_gw):
    folder.mkdir()
    file = folder / name
    file.write_text(json.dumps({"technologies": {"wind": {"path": path, "capacity_gw": capacity_gw}}}), encoding="utf-8")
    return file


OLD_PATH = "data:outputs/ZZZ/technical_potential/artifacts/potential_wind__central.parquet"


@pytest.mark.parametrize(
    ("old_path", "new_path", "new_value", "verdict"),
    [
        (OLD_PATH, OLD_PATH.replace(".parquet", "__0p05.parquet"), 1.5, "EQUIVALENTE"),  # only the suffix is new
        (OLD_PATH, OLD_PATH.replace(".parquet", "__0p05.parquet"), 1.5000001, "DIFERENTE"),  # a result changed
        (OLD_PATH, OLD_PATH.replace("central", "permissive").replace(".parquet", "__0p05.parquet"), 1.5, "DIFERENTE"),  # another file
        (OLD_PATH.replace(".parquet", "__0p05.parquet"), OLD_PATH.replace(".parquet", "__0p1.parquet"), 1.5, "DIFERENTE"),  # another scale
    ],
)
def test_the_deferred_check_accepts_a_summary_that_differs_from_an_unsuffixed_reference_by_the_suffix_only(
    tmp_path, old_path, new_path, new_value, verdict
):
    old = _summary(tmp_path / "old", "technical_potential.json", old_path, 1.5)
    new = _summary(tmp_path / "new", "technical_potential.json", new_path, new_value)
    assert _check_against_unsuffixed_reference(tmp_path, "technical_potential", old, new)["verdict"] == verdict


@pytest.mark.parametrize(("scale", "suffix"), SUFFIXES)
@pytest.mark.parametrize("active", [True, False])
def test_the_deferred_check_removes_the_suffix_of_the_active_scale_and_no_other(tmp_path, scale, suffix, active):
    written = suffix if active else next(s for _, s in SUFFIXES if s != suffix)
    old = _summary(tmp_path / "old", "technical_potential.json", OLD_PATH, 1.5)
    new = _summary(tmp_path / "new", "technical_potential.json", OLD_PATH.replace(".parquet", f"{written}.parquet"), 1.5)
    with use_scale(scale):
        entry = _check_against_unsuffixed_reference(tmp_path, "technical_potential", old, new)
    assert entry["verdict"] == ("EQUIVALENTE" if active else "DIFERENTE")


@pytest.mark.parametrize(
    ("old_text", "new_text"),
    [
        ("central", "central__0p05"),  # a label, not a file name
        ("run.central", "run.central__0p05"),
        ("wrote potential_wind.parquet", "wrote potential_wind__0p05.parquet"),  # a sentence that ends in a file name
    ],
)
def test_the_deferred_check_removes_the_suffix_of_file_names_only(tmp_path, old_text, new_text):
    files = []
    for folder, text in (("old", old_text), ("new", new_text)):
        (tmp_path / folder).mkdir()
        files.append(tmp_path / folder / "technical_potential.json")
        files[-1].write_text(json.dumps({"label": text}), encoding="utf-8")
    assert _check_against_unsuffixed_reference(tmp_path, "technical_potential", *files)["verdict"] == "DIFERENTE"


def _raster(file, value):
    file.parent.mkdir()
    with rasterio.open(
        file, "w", driver="GTiff", height=2, width=2, count=1, dtype="float64", crs="EPSG:4326", transform=from_origin(0, 1, 0.5, 0.5)
    ) as dst:
        dst.write(np.full((2, 2), value), 1)
    return file


def test_the_deferred_check_does_not_look_a_raster_of_another_scale_up_without_its_suffix(tmp_path):
    old = _raster(tmp_path / "old" / "capacity_factor_wind.tif", 1.0)
    new = _raster(tmp_path / "new" / "capacity_factor_wind__0p1.tif", 1.0 + 1e-12)
    assert _check_against_unsuffixed_reference(tmp_path, "potential/capacity_factor_wind", old, new)["verdict"] == "DIFERENTE"


@pytest.mark.parametrize(("scale", "suffix"), SUFFIXES)
def test_a_figure_of_a_scale_dependent_phase_is_not_written_without_the_suffix_of_the_scale(tmp_path, scale, suffix):
    other = next(s for _, s in SUFFIXES if s != suffix)
    with use_scale(scale):
        for name in ("PRT_F4_hazard-context.png", f"PRT_F4_hazard-context{other}.png"):
            with pytest.raises(ValueError, match="suffix"):
                mapstyle.save_png(plt.figure(), tmp_path / name)
            assert not (tmp_path / name).exists()
        assert mapstyle.save_png(plt.figure(), tmp_path / f"PRT_F4_hazard-context{suffix}.png").is_file()
        assert mapstyle.save_png(plt.figure(), tmp_path / "chart.png").is_file()  # no figure of the table: no phase, no suffix
    plt.close("all")


@pytest.mark.parametrize(("difference", "verdict"), [(1e-12, "EQUIVALENTE"), (0.01, "DIFERENTE")])
def test_the_deferred_check_compares_a_suffixed_raster_with_the_unsuffixed_reference(tmp_path, difference, verdict):
    files = []
    for folder, name, value in (("old", "capacity_factor_wind.tif", 1.0), ("new", "capacity_factor_wind__0p05.tif", 1.0 + difference)):
        (tmp_path / folder).mkdir()
        files.append(tmp_path / folder / name)
        with rasterio.open(
            files[-1], "w", driver="GTiff", height=2, width=2, count=1, dtype="float64", crs="EPSG:4326", transform=from_origin(0, 1, 0.5, 0.5)
        ) as dst:
            dst.write(np.full((2, 2), value), 1)
    entry = _check_against_unsuffixed_reference(tmp_path, "potential/capacity_factor_wind", *files)
    assert entry["verdict"] == verdict
    compared = entry["different_equivalent"] or entry["different_unexplained"]
    row = compared["potential/capacity_factor_wind"]
    assert row.get("comparison", row)["reference"] == "capacity_factor_wind.tif"  # the reference file was found
