"""F5 maps: COG of potential density and CF at m0 (central scenario), the density and capacity-factor figures, and `settings.yaml` `figures` (D-F5-015, COMMAND 60)."""

# ruff: noqa: F401, F811  (the F5 pipeline test module owns the fixtures; they are imported by name for pytest)
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import rasterio

from geofrea.core.config_loader import load_settings
from geofrea.core.constants import CELL_DEG, CELL_ORIGIN_LAT, CELL_ORIGIN_LON, NODATA_FLOAT
from geofrea.land_eligibility.cells import row_col_from_id
from geofrea.technical_potential.maps import PotentialMapsError, build_potential_maps
from tests.unit.test_technical_potential_pipeline import (
    CELL_IDS,
    MEMBERS,
    N_CELLS,
    PVOUT,
    SCENARIO_AREAS,
    registry,
    run_ok,
    synthetic_params,
)

REPO = Path(__file__).resolve().parents[2]
SETTINGS = REPO / "config" / "settings.yaml"


def _members_yaml(folder):
    """The `members.yaml` of F4 for the climate members of the test world (a GCM, an SSP and a window each)."""
    import yaml

    entries = [{"member": "m0"}]
    for member in MEMBERS[1:]:
        _, gcm, ssp, window = member.split("_")
        ssp = {"ssp245": "SSP2-4.5", "ssp585": "SSP5-8.5"}[ssp]
        entries.append(
            {
                "member": member,
                "gcm": gcm,
                "ssp": ssp,
                "window": window,
                "native_grid": {"lat_resolution_deg": 1.0, "lon_resolution_deg": 1.0},
            }
        )
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "members__0p05.yaml"
    path.write_text(yaml.safe_dump({"members": entries}), encoding="utf-8")
    return path


def _land(out, folder):
    """The cell tables of the test world for the three land scenarios (the world has the central one; the others repeat it, which is enough for the
    figures of the questions, that read the areas only)."""
    land = out.parent / "in" / "land"
    folder.mkdir(parents=True, exist_ok=True)
    for tech in ("solar", "wind"):
        for scenario in ("restrictive", "central", "permissive"):
            shutil.copy(
                land / f"cells_{tech}__central__0p05.parquet",
                folder / f"cells_{tech}__{scenario}__0p05.parquet",
            )
    return folder


def _maps(run_ok, tmp_path, mode):
    _, out = run_ok
    land = _land(out, tmp_path / "land")
    return build_potential_maps(
        "ZZZ",
        ["solar", "wind"],
        mode,
        potential_dir=out,
        cells_dir=land,
        figures_dir=tmp_path / "figures",
        members_yaml=_members_yaml(tmp_path / "f4"),
    )


@pytest.mark.unit
def test_rasters_are_cog_on_the_cell_lattice_and_hold_the_m0_values(run_ok, tmp_path):
    result = _maps(run_ok, tmp_path, "none")
    assert set(result.rasters) == {
        "potential_density_solar",
        "capacity_factor_solar",
        "potential_density_wind",
        "capacity_factor_wind",
    }
    with rasterio.open(result.rasters["potential_density_solar"]) as src:
        assert src.crs.to_epsg() == 4326 and src.nodata == NODATA_FLOAT
        assert src.profile["tiled"] is True
        assert src.transform.a == pytest.approx(CELL_DEG) and src.transform.e == pytest.approx(
            -CELL_DEG
        )
        rows, cols = row_col_from_id(CELL_IDS)
        assert src.transform.c == pytest.approx(CELL_ORIGIN_LON + cols.min() * CELL_DEG)
        assert src.transform.f == pytest.approx(CELL_ORIGIN_LAT - rows.min() * CELL_DEG)
        data = src.read(1)
        # luf 0.5 and density 10 MW/km2 (ZZZ test values): P = 5 * area; cell area 25 km2 in the candidate tables
        expected = np.array(SCENARIO_AREAS["central"]) * 5.0 / 25.0
        np.testing.assert_allclose(data[rows - rows.min(), cols - cols.min()], expected, rtol=1e-6)
    with rasterio.open(result.rasters["capacity_factor_solar"]) as src:
        data = src.read(1)
        np.testing.assert_allclose(data[0, :N_CELLS], PVOUT / 24.0, rtol=1e-6)


@pytest.mark.unit
def test_cells_outside_the_candidate_set_are_nodata_in_the_raster(run_ok, tmp_path):
    result = _maps(run_ok, tmp_path, "none")
    out = run_ok[1]
    table = pd.read_parquet(out / "potential_solar__central__0p05.parquet")
    keep = CELL_IDS[
        [0, 3]
    ]  # cells 1 and 2 lie between them on the lattice and are not in this table
    # a hole: rebuild the central table without some cells and map again
    reduced = out.parent / "reduced"
    reduced.mkdir()
    table[table["cell_id"].isin(keep)].to_parquet(reduced / "potential_solar__central__0p05.parquet")
    land = out.parent / "in" / "land"
    mapped = build_potential_maps(
        "ZZZ",
        ["solar"],
        "none",
        potential_dir=reduced,
        cells_dir=land,
        figures_dir=tmp_path / "f",
    )
    with rasterio.open(mapped.rasters["potential_density_solar"]) as src:
        data = src.read(1)
    # the F3 cell table has 10 cells (8 candidates and 2 that are not): the raster spans all of them
    assert data.shape == (1, 10) and (data == NODATA_FLOAT).sum() == 8
    assert result.rasters  # the full map exists as well


@pytest.mark.unit
def test_a_technology_without_candidates_gets_an_all_nodata_raster_and_no_figure(run_ok, tmp_path):
    out = run_ok[1]
    empty = out.parent / "empty"
    empty.mkdir()
    pd.read_parquet(out / "potential_solar__central__0p05.parquet").iloc[0:0].to_parquet(
        empty / "potential_solar__central__0p05.parquet"
    )
    for other in (
        "potential_solar__restrictive__0p05.parquet",
        "potential_solar__permissive__0p05.parquet",
        "potential_aggregates_solar__0p05.parquet",
    ):  # the figures of the questions read the three scenarios; the empty central one leaves the technology out of them
        shutil.copy(out / other, empty / other)
    mapped = build_potential_maps(
        "ZZZ", ["solar"], "all", potential_dir=empty, cells_dir=_land(out, tmp_path / "land"),
        figures_dir=tmp_path / "f", members_yaml=_members_yaml(tmp_path / "f4"),
    )  # fmt: skip
    with rasterio.open(mapped.rasters["capacity_factor_solar"]) as src:
        assert (src.read(1) == NODATA_FLOAT).all()
    assert mapped.figures == []


@pytest.mark.unit
def test_figures_follow_the_figures_setting(run_ok, tmp_path):
    none = _maps(run_ok, tmp_path / "none", "none")
    assert none.figures == [] and not (tmp_path / "none" / "figures").exists()
    assert none.rasters  # rasters are artifacts and are written whatever the figures setting is

    summary = _maps(run_ok, tmp_path / "summary", "summary")
    assert sorted(p.name for p in summary.figures) == [
        "ZZZ_F5_capacity-density_solar_central_ref__0p05.png",
        "ZZZ_F5_capacity-density_wind_central_ref__0p05.png",
        "ZZZ_F5_energy-density_solar_central_ref__0p05.png",
        "ZZZ_F5_energy-density_wind_central_ref__0p05.png",
    ]

    # without the admin1 units the state maps are not drawn: `all` adds the capacity-factor maps to the same two densities
    everything = _maps(run_ok, tmp_path / "all", "all")
    assert sorted(p.name for p in everything.figures) == [
        "ZZZ_F5_capacity-factor_solar_central_ref__0p05.png",
        "ZZZ_F5_capacity-factor_wind_central_ref__0p05.png",
    ]
    assert not everything.absolute_figures
    assert all(p.stat().st_size > 1000 for p in (*summary.figures, *everything.figures))


@pytest.mark.unit
def test_unknown_figures_mode_and_missing_inputs_raise(run_ok, tmp_path):
    out = run_ok[1]
    with pytest.raises(PotentialMapsError, match="figures must be one of"):
        build_potential_maps("ZZZ", ["solar"], "some", potential_dir=out)
    with pytest.raises(PotentialMapsError, match="missing input"):
        build_potential_maps("ZZZ", ["solar"], "none", potential_dir=tmp_path, cells_dir=tmp_path)


@pytest.mark.unit
def test_the_real_settings_file_declares_figures():
    assert load_settings(SETTINGS).figures in ("all", "summary", "none")
    assert MEMBERS  # shared constant imported for the fixtures


@pytest.mark.unit
@pytest.mark.parametrize("mode, called", [("none", False), ("summary", True), ("all", True)])
def test_the_display_layers_follow_the_potential_in_every_mode_that_draws(run_ok, tmp_path, monkeypatch, mode, called):
    """COMMAND 75: a layer of a previous potential must not survive a run of `figures: summary`."""
    from geofrea.technical_potential import maps as maps_module

    seen = []
    monkeypatch.setattr(maps_module, "ensure_display_layers", lambda iso, tech, *a, **k: seen.append(tech) or "built")
    _, out = run_ok
    land = _land(out, tmp_path / "land")
    build_potential_maps(
        "ZZZ", ["solar", "wind"], mode, potential_dir=out, cells_dir=land, figures_dir=tmp_path / "figures",
        members_yaml=_members_yaml(tmp_path / "f4"), resolved={"solar": object(), "wind": object()},
    )  # fmt: skip
    assert (sorted(seen) == ["solar", "wind"]) is called
