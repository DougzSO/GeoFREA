"""The figure table (`viz/figure_table.py`): one row per figure type, the only place that says in which folder a figure goes, and the
source of the figure keys of the phases in `main.py`. The expected names, folders and keys are written out here, not derived from the table."""

# ruff: noqa: F401, F811  (the F5 pipeline test module owns the fixtures; they are imported by name for pytest)
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

import main as geofrea_main
from geofrea.climate_forcing import figures as F4
from geofrea.core import paths as core_paths
from geofrea.core.scale import unscaled_name, use_scale
from geofrea.land_eligibility import figures as F3
from geofrea.lcoe_modeling.maps import build_lcoe_maps
from geofrea.overview import diagnostic as dg
from geofrea.technical_potential import absolute_maps as AM
from geofrea.technical_potential import question_figures as Q
from geofrea.viz import figure_table as T
from tests.unit.test_climate_forcing_figures import _context, _forcing, _members
from tests.unit.test_technical_potential_maps import _maps
from tests.unit.test_technical_potential_pipeline import registry, run_ok, synthetic_params

pytestmark = pytest.mark.unit

ISO = "ZZZ"
TECHS = ("solar", "wind")
MEMBER = F4.MemberInfo("m", "GFDL-ESM4", "SSP3-7.0", "2041-2070", 1.0, 1.25)

# (row of the approved table, phase, file name, folder under outputs/<ISO>, modes)
CASES = [
    (1, "climate_maps", F4.ensemble_name(ISO, "SSP3-7.0", "2041-2070"), "climate_forcing/figures", "summary all"),
    (2, "climate_maps", F4.grid_name(ISO, "solar"), "climate_forcing/figures", "summary all"),
    (3, "climate_maps", F4.member_name(ISO, MEMBER), "climate_forcing/figures/members", "all"),
    (5, "overview", dg.aligned_name(ISO, "distances"), "overview/figures", "summary all"),
    (6, "overview", dg.land_cover_name(ISO), "overview/figures", "summary all"),
    (7, "overview", F3.sheet_name(ISO, "wind"), "overview/figures", "summary all"),
    (8, "overview", F3.chart_name(ISO), "overview/figures", "summary all"),
    (9, "overview", dg.hazard_name(ISO), "overview/figures", "summary all"),
    (10, "overview", F3.layer_name(ISO, "solar", "E5"), "overview/figures/layers", "all"),
    (11, "overview", dg.cost_driver_name(ISO, "road"), "overview/figures/layers", "all"),
    (13, "potential_maps", "ZZZ_F5_capacity-density_wind_central_ref.png", "technical_potential/figures", "summary all"),
    (14, "potential_maps", "ZZZ_F5_energy-density_wind_central_ref.png", "technical_potential/figures", "summary all"),
    (15, "potential_maps", AM.capacity_factor_name(ISO, "wind"), "technical_potential/figures", "all"),
    (16, "potential_maps", "ZZZ_F5_energy-density_state_wind_land-scenarios_ref.png", "technical_potential/figures", "all"),
    (17, "potential_maps", "ZZZ_F5_capacity-density_ranking_solar_land-scenarios_ref.png", "technical_potential/figures", "all"),
    (19, "potential_maps", Q.supply_name(ISO, "energy", "solar"), "technical_potential/figures", "all"),
    (20, "potential_maps", Q.change_sheet_name(ISO, "solar"), "technical_potential/figures", "all"),
    (21, "potential_maps", Q.land_range_name(ISO), "technical_potential/figures", "all"),
    (22, "potential_maps", Q.change_total_name(ISO), "technical_potential/figures", "all"),
    (24, "potential_maps", "ZZZ_F5_capacity-per-cell_solar_central_ref.png", "technical_potential/figures", "all"),
    (27, "lcoe_maps", "ZZZ_F6_lcoe-nominal_wind_central_ref.png", "lcoe_modeling/figures", "summary all"),
    (28, "lcoe_maps", "ZZZ_F6_lcoe-p90_wind_central_ref.png", "lcoe_modeling/figures", "all"),
    (29, "lcoe_maps", "ZZZ_F6_lcoe-nominal_wind_SSP3-7.0_2041-2070.png", "lcoe_modeling/figures", "all"),
    (30, "lcoe_maps", "ZZZ_F6_supply-curve_wind_central_ref.png", "lcoe_modeling/figures", "all"),
]
COMPARISON = [Q.comparison_name("comparison", "solar"), Q.comparison_name("supply-curve-per-area", "wind")]


def test_the_cases_cover_every_row_of_the_table():
    assert sorted({row for row, *_ in CASES} | {25}) == sorted(t.row for t in T.FIGURE_TYPES)


@pytest.mark.parametrize(("row", "phase", "name", "folder", "modes"), CASES)
def test_a_name_has_one_row_and_the_folder_and_the_modes_it_had(row, phase, name, folder, modes):
    assert [t.row for t in T.matching_types(name)] == [row]
    assert T.figure_type(phase, name).modes == tuple(modes.split())
    assert T.figure_target(ISO, phase, name) == core_paths.outputs_dir() / ISO / Path(folder)


@pytest.mark.parametrize("name", COMPARISON)
def test_a_comparison_figure_goes_to_the_comparison_folder_at_every_scale(name):
    assert [t.row for t in T.matching_types(name)] == [25]
    for scale in ("0p05deg", "0p1deg"):
        with use_scale(scale):
            assert T.figure_target("ALL", "potential_maps", name) == core_paths.outputs_dir() / "comparison" / "figures"


def test_at_the_other_scale_the_folder_of_a_scale_dependent_phase_has_the_suffix():
    with use_scale("0p1deg"):
        for _, phase, name, folder, _modes in CASES:
            owner, _, rest = folder.partition("/")
            expected = core_paths.outputs_dir() / ISO / f"{owner}__0p1deg" / rest
            assert T.figure_target(ISO, phase, name) == expected


def test_every_name_the_writers_can_build_has_exactly_one_row():
    members = [
        F4.MemberInfo("m", gcm, ssp, window, 1.0, 1.0)
        for gcm in ("GFDL-ESM4", "MRI-ESM2-0")
        for ssp in ("SSP1-2.6", "SSP5-8.5")
        for window in ("2041-2070", "2071-2100")
    ]
    for iso in ("BRA", "IND", "PRT"):
        names = [F4.ensemble_name(iso, m.ssp, m.window) for m in members]
        names += [F4.member_name(iso, m) for m in members]
        names += [F4.grid_name(iso, v.key) for v in F4.VARIABLES]
        names += [dg.aligned_name(iso, key) for key, *_ in dg.SHEETS]
        names += [dg.land_cover_name(iso), dg.hazard_name(iso), F3.chart_name(iso)]
        names += [dg.cost_driver_name(iso, what) for what in ("grid", "road")]
        for tech in TECHS:
            names.append(F3.sheet_name(iso, tech))
            names += [F3.layer_name(iso, tech, code) for code in F3.EXCLUSION_SLUGS]
            names += [v for v in AM.absolute_map_names(iso, tech, True).values() if v.endswith(".png")]
            names.append(AM.capacity_factor_name(iso, tech))
        names += list(Q.question_figure_names(iso, TECHS).values())
        for name in names:
            assert len(T.matching_types(name)) == 1, name


@pytest.mark.parametrize(
    ("phase", "name"),
    [
        ("climate_maps", "ZZZ_F4_not-in-the-table.png"),
        ("potential_maps", "potential_breaks_solar.json"),
        ("lcoe_maps", "ZZZ_F4_hazard-context.png"),  # a row of another phase
        ("overview", "BRA_F4_hazard-context.png"),  # the file of another country
    ],
)
def test_a_name_outside_the_table_is_refused(phase, name):
    with pytest.raises(T.FigureTableError):
        T.figure_target(ISO, phase, name)


def test_a_writer_cannot_write_a_name_outside_the_table(tmp_path, monkeypatch):
    members = _members(gcms=("GCM-A",), ssps=("SSP1-2.6",), windows=("2041-2070",))
    forcing = _forcing(members, no_wind=())
    monkeypatch.setattr(F4, "grid_name", lambda iso, variable: f"{iso}_F4_unlisted_{variable}.png")
    with pytest.raises(T.FigureTableError):
        F4.draw_country(ISO, forcing, members, _context(forcing["cell_id"].unique()), tmp_path)
    assert not list(tmp_path.rglob("*unlisted*"))


@pytest.mark.parametrize("mode", ["summary", "all"])
def test_the_potential_maps_writer_agrees_with_the_modes_of_the_table(run_ok, tmp_path, mode):
    result = _maps(run_ok, tmp_path, mode)
    written = [*result.figures, *result.question_figures.values(), *result.absolute_figures.values()]
    pngs = [p for p in written if p.suffix == ".png"]
    assert pngs
    for path in pngs:
        assert mode in T.figure_type("potential_maps", unscaled_name(path.name)).modes
        assert path.parent == tmp_path / "figures"
    for key, path in result.question_figures.items():
        assert key in T.artifact_keys("potential_maps", TECHS, mode)


@pytest.mark.parametrize("mode", ["summary", "all"])
def test_the_lcoe_maps_writer_agrees_with_the_modes_of_the_table(tmp_path, mode):
    ids = _forcing(_members())["cell_id"].unique()
    values = np.linspace(40.0, 90.0, len(ids))
    pd.DataFrame(
        {"cell_id": ids, "member": "m0", **{f"lcoe_{s}": values for s in ("nominal", "p10", "p50", "p90")}}
    ).to_parquet(tmp_path / "lcoe_summary_wind__0p05.parquet")
    pd.concat(
        [
            pd.read_parquet(tmp_path / "lcoe_summary_wind__0p05.parquet"),
            pd.read_parquet(tmp_path / "lcoe_summary_wind__0p05.parquet").assign(member="m1"),
        ]
    ).to_parquet(tmp_path / "lcoe_summary_wind__0p05.parquet")
    pd.DataFrame({"member": "m0", "cum_P_GW": np.arange(1.0, 6.0), "lcoe_nominal": np.linspace(40, 60, 5)}).to_parquet(
        tmp_path / "supply_curve_wind__0p05.parquet"
    )
    pd.DataFrame({"cell_id": ids}).to_parquet(tmp_path / "cells_wind__central__0p05.parquet")
    members = tmp_path / "members__0p05.yaml"
    members.write_text(
        yaml.safe_dump(
            {"members": [{"member": "m0", "window": "ref"}, {"member": "m1", "ssp": "SSP3-7.0", "window": "2041-2070"}]}
        ),
        encoding="utf-8",
    )
    result = build_lcoe_maps(
        ISO,
        ["wind"],
        mode,
        "2041-2070",
        lcoe_dir=tmp_path,
        cells_dir=tmp_path,
        figures_dir=tmp_path / "figures",
        members_file=members,
    )
    assert len(result.figures) == {"summary": 1, "all": 6}[mode]
    for path in result.figures:
        assert mode in T.figure_type("lcoe_maps", unscaled_name(path.name)).modes
        assert path.parent == tmp_path / "figures"


@pytest.mark.parametrize("per_cell", [False, True])
def test_the_figure_keys_of_the_table_are_the_keys_of_the_writers(per_cell):
    expected = {k for tech in TECHS for k in AM.absolute_map_keys(tech, per_cell) if "breaks" not in k}
    expected |= set(Q.question_figure_keys(TECHS))
    assert T.artifact_keys("potential_maps", TECHS, "all", per_cell) == expected
    assert T.artifact_keys("potential_maps", TECHS, "summary", per_cell) == set()
    for tech in TECHS:
        names = AM.absolute_map_names(ISO, tech, per_cell) | Q.question_figure_names(ISO, TECHS)
        for key, name in names.items():
            if name.endswith(".png"):
                assert key in T.artifact_keys("potential_maps", TECHS, "all", per_cell)
                assert key in {k.format(tech=t) for k in T.figure_type("potential_maps", name).keys for t in TECHS}


@pytest.mark.parametrize("mode", ["summary", "all"])
def test_the_potential_maps_phase_produces_the_same_keys_as_before(mode):
    specs = geofrea_main._build_phase_specs(
        geofrea_main.ResolutionsConfig(suitability=0.01),
        100.0,
        geofrea_main.load_audit_config(geofrea_main.AUDIT_YAML),
        TECHS,
        figures=mode,
    )
    produces = next(s.produces for s in specs if s.name == "potential_maps")
    expected = {"potential_maps"}
    for tech in TECHS:
        expected |= {f"potential_density_{tech}", f"capacity_factor_{tech}"}
        if mode == "all":
            expected |= {
                f"potential_capacity_density_{tech}",
                f"potential_energy_density_{tech}",
                f"potential_capacity_density_state_{tech}",
                f"potential_energy_density_state_{tech}",
                f"potential_capacity_density_ranking_{tech}",
                f"potential_energy_density_ranking_{tech}",
                f"potential_breaks_{tech}",
                f"potential_supply_curve_capacity_{tech}",
                f"potential_supply_curve_energy_{tech}",
                f"potential_change_map_{tech}",
            }
    if mode == "all":
        expected |= {"potential_land_range", "potential_change_total"}
    assert produces == expected
