"""The synthetic country through F1 to F6 with no network (A-06, V-08, I-4, D13b, D-F6-014).

The ZZZ fixture and its miniature climate inputs are generated into a scratch data directory; the orchestrator then runs data_acquisition,
data_quality_audit, grid_alignment, siting_layers, land_eligibility (F3), external_inputs, climate_forcing (F4), technical_potential and
potential_maps (F5), lcoe_modeling (F6) on them. The experiments file is copied with small sizes for
the sample (initial size 16): the real values are the author's and are null there. Every socket connection is refused while the pipeline runs, so a hidden download fails the test.

The synthetic world must not depend on the real turbine file: this test copies the
registry and points the phase at the synthetic curve of `tests/fixtures/power_curves/`; the design-class flag of the real registry is kept.
The ZZZ land cover has three bands of whole decision cells: cropland (north, excluded for solar), grassland (middle, allowed for both) and
tree cover (south, excluded for both). Solar therefore has candidates only in the grassland band, where the population gradient and the
river's setback trim them; wind has candidates in the cropland and grassland bands. Both technologies run through every phase.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest
import rasterio
import yaml

from geofrea.core.config_loader import load_audit_config, load_settings
from geofrea.core.scale import SCALE_DEPENDENT_PHASES, SCALE_SUFFIX, unscaled_name
from geofrea.land_eligibility.cells import pixel_row_area_km2
from tests.synthetic.config_trace import ConfigTrace, uncovered

pytestmark = pytest.mark.slow  # the module builds the synthetic world once (minutes)

REPO = Path(__file__).resolve().parents[2]
CURVES = REPO / "tests" / "fixtures" / "power_curves"
PHASES = [
    "hazard_context",
    "technical_potential",
    "potential_maps",
    "lcoe_modeling",
    "external_validation",
    "lcoe_maps",
    "results_synthesis",
]
SCENARIOS = ("central", "restrictive", "permissive")
MASKED_MEMBER = "m_cnrm_cm6_1_ssp370_2071_2100"
N_NO_WIND = 6  # the MIROC6 members: no wind channel (M-F4-02 item 6)
N_CELLS = 24  # 6 x 4 decision cells
N_MEMBERS = 37  # 36 and the reference member


class NetworkUsedError(AssertionError):
    pass


def _no_network(*_args, **_kwargs):
    raise NetworkUsedError("the ZZZ pipeline tried to open a network connection")


IPSL = "IPSL-CM6A-LR"  # the GCM that carries the TCR exception




CONFIG_TRACE = ConfigTrace()


@pytest.fixture(scope="module")
def zzz(tmp_path_factory):
    import main  # repo-root script

    data = tmp_path_factory.mktemp("zzz_data")
    registry = yaml.safe_load((REPO / "config" / "technologies.yaml").read_text(encoding="utf-8"))
    registry["wind"]["power_curve"] = "synthetic_curve"
    technologies = data / "technologies_with_synthetic_rule.yaml"
    technologies.write_text(yaml.safe_dump(registry, sort_keys=False), encoding="utf-8")
    experiments_text = (REPO / "config" / "experiments.yaml").read_text(encoding="utf-8")
    # the copy differs from the repository file by a comment: the trace of the reads (matched by text) follows the copy, as it did when the sample sizes were edited
    experiments_text += "\n# synthetic copy\n"
    experiments = data / "experiments_zzz.yaml"
    experiments.write_text(experiments_text, encoding="utf-8")

    patch = pytest.MonkeyPatch()
    patch.setenv("GEOFREA_DATA_DIR", str(data))
    patch.setattr(main, "TECHNOLOGIES_YAML", technologies)
    patch.setattr(main, "EXPERIMENTS_YAML", experiments)
    patch.setattr(main, "POWER_CURVES_DIR", CURVES)
    try:
        subprocess.run(
            [sys.executable, str(REPO / "scripts" / "synthetic" / "generate_zzz_fixture.py")],
            check=True,
            env={**os.environ, "GEOFREA_DATA_DIR": str(data)},
            capture_output=True,
        )
        settings = load_settings(main.SETTINGS_YAML)
        patch.setattr(socket.socket, "connect", _no_network)
        patch.setattr(socket, "create_connection", _no_network)
        # the configuration keys each phase reads while it runs (COMMAND 127, item 5b): see `test_every_key_a_phase_reads_is_in_its_scope`
        with CONFIG_TRACE.installed({"experiments": experiments.read_text(encoding="utf-8")}):
            ok, _orchestrator, results = main.run_geofrea(
                "ZZZ",
                PHASES,
                [],
                settings.geospatial.resolutions,
                settings.geospatial.distance_cap_km,
                load_audit_config(main.AUDIT_YAML),
                "zzz-end-to-end",
                False,
                None,
                tuple(settings.run.technologies),
                False,
                "all",  # the tests read the figures the setting `all` draws; the development default is `summary`
                settings.memory.max_batch_gb,
            )
        assert ok, {k: (v.status, getattr(v, "error", None)) for k, v in results.items() if v.status != "success"}
        yield data, results
    finally:
        patch.undo()


@pytest.fixture(scope="module")
def zzz_fine(zzz):
    """The same phases at the 0.1 degree scale (V-07) in the same data directory: only the `scale` argument differs."""
    import main

    settings = load_settings(main.SETTINGS_YAML)
    ok, _orchestrator, results = main.run_geofrea(
        "ZZZ",
        PHASES,
        [],
        settings.geospatial.resolutions,
        settings.geospatial.distance_cap_km,
        load_audit_config(main.AUDIT_YAML),
        "zzz-end-to-end-0p1deg",
        False,
        None,
        tuple(settings.run.technologies),
        False,
        "all",  # as the world fixture: the tests read the figures of `all`
        settings.memory.max_batch_gb,
        "0p1deg",
    )
    assert ok, {k: v.status for k, v in results.items()}
    return zzz[0], results


def _phase(zzz, phase, kind="data"):
    """`outputs/ZZZ/<phase>/<kind>` of the scratch data directory (the autouse conftest fixture re-points the env var per test)."""
    return zzz[0] / "outputs" / "ZZZ" / phase / kind


def _eligibility(zzz, tech, scenario):
    return pd.read_parquet(_phase(zzz, "land_eligibility") / f"cells_{tech}__{scenario}__0p05.parquet")


@pytest.mark.synthetic
def test_every_phase_from_f1_to_f6_runs_and_succeeds(zzz):
    _, results = zzz
    assert {name: r.status for name, r in results.items()} == {
        name: "success"
        for name in (
            "data_acquisition",
            "data_quality_audit",
            "grid_alignment",
            "siting_layers",
            "land_eligibility",
            "external_inputs",
            "climate_forcing",
            "hazard_context",
            "technical_potential",
            "potential_maps",
            "lcoe_modeling",
            "external_validation",
            "lcoe_maps",
            "results_synthesis",
        )
    }


# -- I-4: F3 invariants --------------------------------------------------------------------------


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_eligible_area_never_exceeds_the_cell_area(zzz, tech, scenario):
    cells = _eligibility(zzz, tech, scenario)
    assert len(cells) == N_CELLS
    assert (cells["eligible_area_km2"] >= 0).all()
    assert (cells["eligible_area_km2"] <= cells["cell_area_km2"] * (1 + 1e-9)).all()
    excluded = sum(cells[f"excluded_area_km2_E{i}"] for i in range(1, 7))
    assert (cells["eligible_area_km2"] + 0 <= cells["cell_area_km2"]).all() and (
        excluded >= 0
    ).all()


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_the_pixel_fraction_of_every_scenario_adds_up_to_the_eligible_area_of_each_cell(zzz, tech, scenario):
    """D-F5-038: F5 weights the pixel capacity factors of a scenario with the eligible fraction of that scenario, so each cell must reproduce its area."""
    from geofrea.land_eligibility.cells import eligible_fraction_file, lattice_window

    art = _phase(zzz, "land_eligibility")
    with rasterio.open(art / eligible_fraction_file(tech, scenario)) as src:
        fraction = np.ma.filled(src.read(1, masked=True).astype("float64"), 0.0)
        area = fraction * pixel_row_area_km2(src.transform, src.height)[:, None]
        window = lattice_window(src.transform, src.height, src.width)
    k = window.k
    per_cell = area.reshape(window.n_rows, k, window.n_cols, k).sum(axis=(1, 3))
    cells = _eligibility(zzz, tech, scenario)
    got = per_cell[cells["row"] - window.row0, cells["col"] - window.col0]
    np.testing.assert_allclose(got, cells["eligible_area_km2"], rtol=1e-5, atol=1e-9)


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
def test_the_sum_of_cell_eligible_areas_equals_the_pixel_total(zzz, tech):
    """Independent of F3's own check: read the eligible-fraction raster and weight each pixel by its geodesic area."""
    art = _phase(zzz, "land_eligibility")
    with rasterio.open(art / f"eligible_fraction_{tech}__0p05.tif") as src:
        fraction = src.read(1, masked=True).astype("float64")
        area = pixel_row_area_km2(src.transform, src.height)[:, None]
    pixel_total = float(np.ma.filled(fraction * area, 0.0).sum())
    cell_total = float(_eligibility(zzz, tech, "central")["eligible_area_km2"].sum())
    assert cell_total == pytest.approx(pixel_total, rel=1e-6)


@pytest.mark.synthetic
def test_the_three_scenarios_are_ordered_by_eligible_area(zzz):
    for tech in ("solar", "wind"):
        total = {s: _eligibility(zzz, tech, s)["eligible_area_km2"].sum() for s in SCENARIOS}
        assert total["restrictive"] <= total["central"] <= total["permissive"]


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_every_cell_carries_the_admin1_unit_of_its_half_of_the_country(zzz, tech, scenario):
    """D-F3-012: the ZZZ border splits the country into a west and an east half of three cell columns each."""
    cells = _eligibility(zzz, tech, scenario)
    assert cells["admin1_id"].notna().all()
    west = cells["admin1_id"] == "ZZZ.1_1"
    assert west.sum() == N_CELLS // 2 and (cells["admin1_id"] == "ZZZ.2_1").sum() == N_CELLS // 2
    assert cells.loc[west, "col"].max() < cells.loc[~west, "col"].min()
    units = pd.read_parquet(_phase(zzz, "land_eligibility") / "admin1_units__0p05.parquet")
    assert units.set_index("admin1_id")["n_cells"].to_dict() == {"ZZZ.1_1": 12, "ZZZ.2_1": 12}
    candidates = pd.read_parquet(
        _phase(zzz, "land_eligibility") / f"candidates_{tech}__{scenario}__0p05.parquet"
    )
    merged = candidates.merge(
        cells[["cell_id", "admin1_id"]], on="cell_id", suffixes=("", "_cells")
    )
    assert (merged["admin1_id"] == merged["admin1_id_cells"]).all()


# -- F4 on the miniature CMIP6 files ---------------------------------------------------------------


@pytest.mark.synthetic
def test_the_forcing_comes_from_the_miniature_cmip6_files_and_keeps_wind_factors_outside_the_diagnostic_range(zzz):
    art = _phase(zzz, "climate_forcing")
    forcing, masked = (
        pd.read_parquet(art / "forcing__0p05.parquet"),
        pd.read_parquet(art / "forcing_masked__0p05.parquet"),
    )
    assert (
        len(forcing) == N_CELLS * N_MEMBERS
    )  # a row for every cell and member, whatever the wind ratio (M-F4-07)
    assert masked.empty  # compatibility table: no wind factor is masked (the range is diagnostic only)
    nan = forcing[forcing["delta_wind"].isna()].assign(member=lambda d: d["member"].astype(str))
    assert nan["member"].str.startswith("m_miroc6").all()  # the only NaN are the members without a wind channel
    assert len(nan) == N_CELLS * N_NO_WIND  # every cell of the MIROC6 members, declared by `members.yaml`
    assert forcing["dT_isolated_native_cell"].dtype == bool
    members = yaml.safe_load((art / "members__0p05.yaml").read_text(encoding="utf-8"))
    channels = {m["member"]: m["channels"] for m in members["members"]}
    assert channels["m_miroc6_ssp370_2041_2070"] == {
        "resource_rsds": True,
        "resource_tas": True,
        "resource_wind": False,
        "hazard": False,
    }
    assert (
        channels[MASKED_MEMBER]["resource_wind"] is True and "dt_isolated_cell_members" in members
    )
    lo, hi = yaml.safe_load((REPO / "config" / "experiments.yaml").read_text(encoding="utf-8"))[
        "gcm_ensemble"
    ]["wind_factor_diagnostic_range"]
    wind = forcing.assign(member=forcing["member"].astype(str))
    outside = wind[(wind["delta_wind"] < lo) | (wind["delta_wind"] > hi)]
    assert len(outside) > 0 and set(outside["member"]) == {MASKED_MEMBER}  # kept as computed, no clipping
    assert wind.loc[wind["member"] != MASKED_MEMBER, "delta_wind"].dropna().between(lo, hi).all()
    m0 = forcing[forcing["member"].astype(str) == "m0"]
    assert (m0["delta_rsds"] == 1).all() and (m0["dT"] == 0).all() and (m0["delta_wind"] == 1).all()
    warm = forcing[forcing["member"].astype(str) != "m0"]
    assert (warm["dT"] > 0).all()  # every synthetic window warms


# -- F5 --------------------------------------------------------------------------------------------


@pytest.mark.synthetic
def test_f5_writes_the_tables_for_three_scenarios_and_the_aggregates_with_both_series(zzz):
    art = _phase(zzz, "technical_potential")
    for tech in ("solar", "wind"):
        for scenario in SCENARIOS:
            assert (art / f"potential_{tech}__{scenario}__0p05.parquet").is_file()
        agg = pd.read_parquet(art / f"potential_aggregates_{tech}__0p05.parquet")
        # wind: no MIROC6 member (no altitude-sensitivity rows: the cells above 3000 m are not candidates, OQ-058)
        assert len(agg) == (3 * (N_MEMBERS - N_NO_WIND) if tech == "wind" else 3 * N_MEMBERS)
        assert {"P_GW", "P_GW_like_for_like", "E_TWh", "E_TWh_like_for_like"} <= set(agg.columns)


@pytest.mark.synthetic
def test_solar_has_candidates_only_in_the_grassland_band(zzz):
    for scenario in SCENARIOS:
        candidates = pd.read_parquet(
            _phase(zzz, "land_eligibility") / f"candidates_solar__{scenario}__0p05.parquet"
        )
        assert len(candidates) == 6  # one decision-cell row of the grassland band, six cells
        assert candidates["row"].nunique() == 1
    central = _eligibility(zzz, "solar", "central")
    assert (
        central.groupby("row")["eligible_area_km2"].sum().gt(0).sum() == 1
    )  # no eligible area outside that row
    assert (
        central["dominant_exclusion"].eq("E5").sum() >= 12
    )  # cropland and tree cover rows are land-cover exclusions


@pytest.mark.synthetic
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_solar_follows_m_f5_02_with_the_forcing_f4_wrote(zzz, scenario):
    """Every solar row: `CF = pvout / 24 * delta_rsds * (1 + gamma * dT)` with the F4 factors of its cell and member (M-F5-02)."""
    art = _phase(zzz, "technical_potential")
    table = pd.read_parquet(art / f"potential_solar__{scenario}__0p05.parquet")
    candidates = pd.read_parquet(
        _phase(zzz, "land_eligibility") / f"candidates_solar__{scenario}__0p05.parquet"
    )
    forcing = pd.read_parquet(_phase(zzz, "climate_forcing") / "forcing__0p05.parquet").astype(
        {"delta_rsds": "float64", "dT": "float64"}  # F4 stores float32; F5 computes in float64
    )
    table["member"] = table["member"].astype(str)
    forcing["member"] = forcing["member"].astype(str)
    merged = table.merge(
        forcing, on=["cell_id", "member"], how="left", validate="one_to_one"
    ).merge(
        candidates[["cell_id", "pvout_kwh_kwp_day", "eligible_area_km2"]],
        on="cell_id",
        validate="many_to_one",
    )
    assert merged["delta_rsds"].notna().all()
    gamma = -0.005  # ZZZ test value in config/parameters.json
    expected_cf = (
        merged["pvout_kwh_kwp_day"] / 24.0 * merged["delta_rsds"] * (1.0 + gamma * merged["dT"])
    )
    np.testing.assert_allclose(merged["CF"], expected_cf, rtol=1e-12)
    np.testing.assert_allclose(
        merged["P_MW"], merged["eligible_area_km2"] * 5.0, rtol=1e-12
    )  # luf 0.5 x 10 MW/km2
    np.testing.assert_allclose(merged["E_MWh"], merged["P_MW"] * merged["CF"] * 8760.0, rtol=1e-12)
    m0 = merged[merged["member"] == "m0"]
    np.testing.assert_allclose(
        m0["CF"], m0["pvout_kwh_kwp_day"] / 24.0, rtol=1e-12
    )  # the reference member is PVOUT / 24
    # a cell-member masked for the wind factor keeps its solar row: solar never loses a cell-member for a wind reason (M-F4-07)
    assert len(table) == len(candidates) * N_MEMBERS


@pytest.mark.synthetic
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_wind_potential_has_a_row_for_every_candidate_cell_member_with_a_wind_channel(zzz, scenario):
    art = _phase(zzz, "technical_potential")
    table = pd.read_parquet(art / f"potential_wind__{scenario}__0p05.parquet")
    candidates = pd.read_parquet(
        _phase(zzz, "land_eligibility") / f"candidates_wind__{scenario}__0p05.parquet"
    )
    assert len(table) == len(candidates) * (N_MEMBERS - N_NO_WIND)
    assert not table["member"].astype(str).str.startswith("m_miroc6").any()  # absent by declaration
    agg = pd.read_parquet(art / "potential_aggregates_wind__0p05.parquet")
    row = agg[(agg["scenario"] == scenario) & (agg["member"] == MASKED_MEMBER)].iloc[0]
    assert row["n_cells_absent"] == 0  # a factor outside the diagnostic range is used as computed
    assert row["n_cells_like_for_like"] == len(candidates)


@pytest.mark.synthetic
def test_wind_invariants_cf_range_capacity_constant_and_country_equals_sum_of_cells(zzz):
    art = _phase(zzz, "technical_potential")
    table = pd.read_parquet(art / "potential_wind__central__0p05.parquet")
    assert ((table["CF"] > 0) & (table["CF"] <= 1)).all()
    assert (table.groupby("cell_id")["P_MW"].nunique() == 1).all()
    m0 = table[table["member"].astype(str) == "m0"]
    agg = pd.read_parquet(art / "potential_aggregates_wind__0p05.parquet")
    row = agg[(agg["scenario"] == "central") & (agg["member"] == "m0")].iloc[0]
    assert row["P_GW"] * 1e3 == pytest.approx(m0["P_MW"].sum(), rel=1e-12)
    # capacity follows M-F5-01 with the ZZZ test values luf 0.5 and 10 MW/km2
    candidates = pd.read_parquet(
        _phase(zzz, "land_eligibility") / "candidates_wind__central__0p05.parquet"
    )
    np.testing.assert_allclose(
        m0.sort_values("cell_id")["P_MW"].to_numpy(),
        candidates.sort_values("cell_id")["eligible_area_km2"].to_numpy() * 5.0,
        rtol=1e-12,
    )


@pytest.mark.synthetic
def test_potential_maps_write_cog_rasters_and_the_figures_the_setting_allows(zzz):
    art = _phase(zzz, "potential_maps")
    with rasterio.open(art / "potential_density_wind__0p05.tif") as src:
        data = src.read(1, masked=True)
        assert src.crs.to_epsg() == 4326 and src.profile["tiled"] is True
    candidates = pd.read_parquet(
        _phase(zzz, "land_eligibility") / "candidates_wind__central__0p05.parquet"
    )
    assert data.count() == len(candidates)
    expected = (
        candidates["eligible_area_km2"] * 5.0 / candidates["cell_area_km2"]
    )  # luf 0.5 x 10 MW/km2
    assert float(data.max()) == pytest.approx(float(expected.max()), rel=1e-5)
    with rasterio.open(art / "potential_density_solar__0p05.tif") as src:
        assert src.read(1, masked=True).count() == 6  # the six solar candidate cells
    maps, charts = (_phase(zzz, "potential_maps", kind) for kind in ("maps", "figures"))
    for tech in (
        "wind",
        "solar",
    ):  # COMMAND 60: the density maps of the cells, the capacity factor, in the common style
        assert (maps / f"ZZZ_F5_capacity-density_{tech}_central_ref__0p05.png").is_file()
        assert (maps / f"ZZZ_F5_energy-density_{tech}_central_ref__0p05.png").is_file()
        assert (maps / f"ZZZ_F5_capacity-factor_{tech}_central_ref__0p05.png").is_file()
        # COMMAND 69 (T-15): the figures that answer the questions of the thesis, drawn by the phase and registered as its artifacts
        assert (charts / f"ZZZ_F5_supply-curve-capacity_{tech}_land-scenarios_ref__0p05.png").is_file()
        assert (charts / f"ZZZ_F5_supply-curve-energy_{tech}_land-scenarios_ref__0p05.png").is_file()
        assert (maps / f"ZZZ_F5_change-capacity-factor_{tech}_central_ssp-window__0p05.png").is_file()
    assert (maps / "ZZZ_F5_land-availability_land-scenarios_ref__0p05.png").is_file()
    assert (charts / "ZZZ_F5_change-energy_central_ssp-window__0p05.png").is_file()


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
def test_potential_maps_write_the_maps_of_capacity_and_energy_per_cell_and_per_state(zzz, tech):
    """D-F5-029: 8 maps and the limits file per technology; monotone limits; the states add up to the F5 total; the files are artifacts."""
    from tests.synthetic.absolute_maps_checks import check_absolute_maps

    content = check_absolute_maps(zzz[0], "ZZZ", tech)
    assert set(content["per_state"]["land_scenarios"]) == {"central", "restrictive", "permissive"}


# -- F6 --------------------------------------------------------------------------------------------


def _group3_nominal(tech):
    """The nominal kernel values of ZZZ as F6 resolves them (Group 3 costs in 2024 USD, the degradation bounds by zone)."""
    from geofrea.core.config_loader import load_parameters, load_technologies
    from geofrea.lcoe_modeling.inputs import resolve_technology_costs

    zzz = load_parameters(REPO / "config" / "parameters.json").countries["ZZZ"]
    resolved = resolve_technology_costs(
        "ZZZ",
        tech,
        load_technologies(REPO / "config" / "technologies.yaml").technologies[tech],
        getattr(zzz.technologies, tech),
        zzz.connection,
    )
    return dict(resolved.nominal), resolved.group3.degradation


def _bounds(model, zone):
    """Degradation bounds of a cell: the pair of its PV zone (T8 and above take T7) or the single pair of wind."""
    return model.single if model.by_zone is None else model.by_zone[min(int(zone), 7)]


def _hand_lcoe(p, dist_sub, dist_road, e_year1, s, d_bounds):
    """M-F6-01 and Group 3 year by year with plain floats, independent of the kernel module."""
    low, high = d_bounds
    degradation = low + s["degradation_weight"] * (high - low)
    l_grid, l_road = s["tortuosity_grid"] * dist_sub, s["tortuosity_road"] * dist_road
    c_inter = (
        s["line_cost_usd_per_km"] * l_grid + s["bay_cost_usd"] + s["road_cost_usd_per_km"] * l_road
    ) / s["reference_project_mw"]
    capex_total = p * (1000 * s["capex_usd_per_kw"] + c_inter)
    e_year1 = e_year1 * max(0.0, 1.0 - s["transmission_loss_per_km"] * l_grid)
    cost, energy = capex_total, 0.0
    for t in range(1, int(s["lifetime_years"]) + 1):
        e_t = e_year1 * (1 - degradation) ** (t - 1)
        opex_t = (
            s["opex_fixed_frac"] * p * 1000 * s["capex_usd_per_kw"]
            + s["opex_var_usd_per_mwh"] * e_t
        )
        cost += opex_t / (1 + s["discount_rate"]) ** t
        energy += e_t / (1 + s["discount_rate"]) ** t
    return cost / energy


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
def test_f6_produces_the_summary_scenarios_cf_sensitivity_and_supply_curve_from_the_f5_table(zzz, tech):
    art = _phase(zzz, "lcoe_modeling")
    potential = pd.read_parquet(
        _phase(zzz, "technical_potential") / f"potential_{tech}__central__0p05.parquet"
    )
    summary = pd.read_parquet(art / f"lcoe_summary_{tech}__0p05.parquet")
    scenarios = pd.read_parquet(art / f"lcoe_scenarios_{tech}__0p05.parquet")
    cf = pd.read_parquet(art / f"lcoe_cf_sensitivity_{tech}__0p05.parquet")
    supply = pd.read_parquet(art / f"supply_curve_{tech}__0p05.parquet")
    assert not list(art.glob("design_matrix_*")), "no design matrix is written any more"
    assert len(summary) == len(potential) == len(supply) == len(cf)  # one row per cell-member, in every table
    assert next(iter(scenarios["scenario_id"])) == "S00" and list(scenarios["scenario_id"])[-2:] == ["S15", "S16"]
    assert (summary["n_nonfinite"] == 0).all() and np.isfinite(summary.drop(columns=["member"])).all().all()
    assert (summary["lcoe_envelope_low"] <= summary["lcoe_nominal"]).all()
    assert (summary["lcoe_nominal"] <= summary["lcoe_envelope_high"]).all()
    swings = [c for c in summary.columns if c.startswith("swing_")]
    assert len(swings) == 8 and (summary[swings] >= 0).all().all()
    cells = potential.drop_duplicates("cell_id")
    assert summary["cell_id"].nunique() == len(cells)  # no cell lost


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
@pytest.mark.parametrize("scenario", ["restrictive", "permissive"])
def test_f6_writes_the_nominal_lcoe_of_the_other_land_scenarios_with_no_draws(zzz, tech, scenario):
    """D-F6-018: one row per cell and member of the scenario's F5 table, only the nominal LCOE, finite and positive."""
    table = pd.read_parquet(
        _phase(zzz, "lcoe_modeling") / f"lcoe_nominal_{tech}__{scenario}__0p05.parquet"
    )
    potential = pd.read_parquet(
        _phase(zzz, "technical_potential") / f"potential_{tech}__{scenario}__0p05.parquet"
    )
    assert list(table.columns) == ["cell_id", "member", "lcoe_nominal"]
    assert len(table) == len(potential)
    assert np.isfinite(table["lcoe_nominal"]).all() and (table["lcoe_nominal"] > 0).all()
    keys = set(zip(table["cell_id"], table["member"].astype(str), strict=True))
    assert keys == set(zip(potential["cell_id"], potential["member"].astype(str), strict=True))


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
def test_f6_summary_row_is_reproduced_by_hand_from_the_pipeline_tables(zzz, tech):
    """A row of the F6 summary, recomputed from the F5 and F3 tables, the F4 forcing and the stored scenario vectors by plain arithmetic."""

    art = _phase(zzz, "lcoe_modeling")
    summary = pd.read_parquet(art / f"lcoe_summary_{tech}__0p05.parquet").astype({"member": str})
    scenarios = pd.read_parquet(art / f"lcoe_scenarios_{tech}__0p05.parquet").set_index("scenario_id")
    potential = pd.read_parquet(
        _phase(zzz, "technical_potential") / f"potential_{tech}__central__0p05.parquet"
    ).astype({"member": str})
    candidates = pd.read_parquet(
        _phase(zzz, "land_eligibility") / f"candidates_{tech}__central__0p05.parquet"
    ).set_index("cell_id")
    forcing = pd.read_parquet(_phase(zzz, "climate_forcing") / "forcing__0p05.parquet").astype(
        {"member": str}
    )
    nominal, degradation_model = _group3_nominal(tech)
    warm = forcing[(forcing["member"] != "m0")].merge(potential, on=["cell_id", "member"])
    pick = warm.iloc[len(warm) // 2]
    cell, member = int(pick["cell_id"]), pick["member"]

    def lcoe_of(scenario_id):
        s = {k: float(scenarios.loc[scenario_id, k]) for k in nominal if k in scenarios.columns}
        return _hand_lcoe(
            pick["P_MW"],
            candidates.loc[cell, "dist_sub_km"],
            candidates.loc[cell, "dist_road_km"],
            pick["E_MWh"],  # the energy parameter stays at its nominal value in every cost scenario
            s,
            _bounds(degradation_model, candidates.loc[cell, "pvcz_zone"]),
        )

    row = summary[(summary["cell_id"] == cell) & (summary["member"] == member)].iloc[0]
    assert row["lcoe_nominal"] == pytest.approx(lcoe_of("S00"), rel=1e-10)
    assert row["lcoe_envelope_low"] == pytest.approx(lcoe_of("S15"), rel=1e-10)
    assert row["lcoe_envelope_high"] == pytest.approx(lcoe_of("S16"), rel=1e-10)
    one_at_a_time = scenarios[scenarios["kind"] == "one_at_a_time"]
    for column, key in (("swing_capex", "capex_usd_per_kw"), ("swing_wacc", "discount_rate")):
        rows = one_at_a_time[one_at_a_time["parameter"] == key]
        favorable = lcoe_of(rows[rows["side"] == "favorable"].index[0])
        adverse = lcoe_of(rows[rows["side"] == "adverse"].index[0])
        assert row[column] == pytest.approx(adverse - favorable, rel=1e-8)
    lifetime = one_at_a_time[one_at_a_time["parameter"] == "lifetime_years"].index[0]
    assert row["swing_lifetime"] == pytest.approx(lcoe_of(lifetime) - lcoe_of("S00"), rel=1e-8)
    total = sum(row[c] for c in summary.columns if c.startswith("swing_"))
    assert row["interaction_residual"] == pytest.approx(
        (lcoe_of("S16") - lcoe_of("S15")) - total, rel=1e-6, abs=1e-8
    )


# -- the scale check: F3 to F6 at 0.1 degree with the same code (V-07) --------------


def _fine(zzz_fine, phase, kind="data"):
    return zzz_fine[0] / "outputs" / "ZZZ" / phase / kind


@pytest.mark.synthetic
def test_the_scale_check_runs_every_phase_and_leaves_the_default_scale_untouched(zzz, zzz_fine):
    data, results = zzz_fine
    assert {r.status for r in results.values()} == {"success"}
    assert (data / "outputs" / "ZZZ" / "manifest__0p1.json").is_file()
    assert (data / "outputs" / "ZZZ" / "manifest.json").is_file()
    for phase in ("land_eligibility", "climate_forcing", "technical_potential", "lcoe_modeling"):
        for suffix in SCALE_SUFFIX.values():  # both scales in the one folder of the phase
            assert list((data / "outputs" / "ZZZ" / phase / "data").glob(f"*{suffix}.*")), (phase, suffix)
    assert (
        len(_eligibility(zzz, "wind", "central")) == N_CELLS
    )  # the 0.05 degree tables are the ones of the first run
    assert not list(
        _fine(zzz_fine, "land_eligibility").glob("cells_0p1deg_*__0p1.*")
    )  # the 2 x 2 area check is a 0.05 degree output: the 0.1 degree run writes none


@pytest.mark.synthetic
def test_a_run_at_another_scale_changes_no_sha256_recorded_by_the_default_scale_manifest(zzz, zzz_fine):
    """COMMAND 190A: the phase summaries of the 0.1 degree run are `summary__0p1.json`; the 0.05 degree manifest still matches the disk."""

    data = zzz_fine[0]
    country = data / "outputs" / "ZZZ"
    default = json.loads((country / "manifest.json").read_text(encoding="utf-8"))
    fine = json.loads((country / "manifest__0p1.json").read_text(encoding="utf-8"))
    for key, entry in default["artifacts"].items():
        path = data / entry["path"]["rel"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"], key
    summaries = {
        key: data / entry["path"]["rel"]
        for key, entry in fine["artifacts"].items()
        if Path(entry["path"]["rel"]).name.startswith("summary")
    }
    assert summaries
    assert all(path.name == "summary__0p1.json" and path.parent.parent == country for path in summaries.values()), summaries


@pytest.mark.synthetic
def test_every_file_of_a_scale_phase_carries_the_suffix_of_its_scale_and_no_other_file_does(zzz, zzz_fine):
    """In the folders of the phases that depend on the cell size every data file, table and figure ends with the suffix of the run that wrote
    it; the files of the other phases carry none. The summary of every phase carries the suffix of its run."""
    country = zzz_fine[0] / "outputs" / "ZZZ"
    wrong, seen = [], set()
    for path in (p for p in country.rglob("*") if p.is_file()):
        parts = path.relative_to(country).parts
        if len(parts) == 1:  # the manifests
            continue
        scales = [scale_id for scale_id, suffix in SCALE_SUFFIX.items() if path.stem.endswith(suffix)]
        if path.name.startswith("summary"):
            ok = len(parts) == 2 and bool(scales)
        elif parts[0] in SCALE_DEPENDENT_PHASES:
            ok = bool(scales)
            seen.update((parts[0], scale_id) for scale_id in scales)
        else:
            ok = not any(s in path.name for s in SCALE_SUFFIX.values())
        if not ok:
            wrong.append("/".join(parts))
    assert not wrong, wrong
    for phase in ("land_eligibility", "climate_forcing", "technical_potential", "lcoe_modeling"):
        assert {(phase, "0p05deg"), (phase, "0p1deg")} <= seen


@pytest.mark.synthetic
def test_every_output_has_the_layout_of_its_phase(zzz, zzz_fine):
    """A-08: `outputs/<ISO3>/<phase_name>/{data|tables|figures|maps}`, plus the summary of the phase and the manifests of the country;
    a phase registers files of its own folder only."""
    phases = {row["id"] for row in yaml.safe_load((REPO / "config" / "phases.yaml").read_text(encoding="utf-8"))["phases"]}
    data = zzz_fine[0]
    country = data / "outputs" / "ZZZ"
    wrong = []
    for path in (p for p in country.rglob("*") if p.is_file()):
        parts = path.relative_to(country).parts
        if len(parts) == 1:
            ok = parts[0] in ("manifest.json", "manifest__0p1.json", "deferred_check.json")
        elif len(parts) == 2:
            ok = parts[0] in phases and parts[1] in ("summary__0p05.json", "summary__0p1.json")
        else:
            ok = parts[0] in phases and parts[1] in ("data", "tables", "figures", "maps")
        if not ok:
            wrong.append("/".join(parts))
    assert not wrong, wrong
    for name in ("manifest.json", "manifest__0p1.json"):
        manifest = json.loads((country / name).read_text(encoding="utf-8"))
        elsewhere = {
            key: entry["path"]["rel"]
            for key, entry in manifest["artifacts"].items()
            if not entry["path"]["rel"].startswith(f"outputs/ZZZ/{entry['phase']}/") and entry["path"]["rel"].startswith("outputs/ZZZ/")
        }
        assert not elsewhere, (name, elsewhere)


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_the_coarse_cells_hold_the_same_land_and_eligible_area_as_the_fine_cells(
    zzz, zzz_fine, tech, scenario
):
    from geofrea.land_eligibility.cells import coarse_cell_id

    fine = _eligibility(zzz, tech, scenario)
    coarse = pd.read_parquet(
        _fine(zzz_fine, "land_eligibility") / f"cells_{tech}__{scenario}__0p1.parquet"
    )
    assert set(coarse["cell_id"]) == set(coarse_cell_id(fine["cell_id"].to_numpy()))
    assert len(coarse) < len(fine)
    for column in ("cell_area_km2", "eligible_area_km2"):
        assert coarse[column].sum() == pytest.approx(fine[column].sum(), rel=1e-9)
    assert (
        coarse["cell_id"] // 3600 == coarse["row"]
    ).all()  # the 0.1 degree lattice is 3600 columns wide
    assert coarse["admin1_id"].notna().all()


@pytest.mark.synthetic
def test_the_forcing_is_interpolated_at_the_coarse_centers_for_every_member(zzz, zzz_fine):
    forcing = pd.read_parquet(_fine(zzz_fine, "climate_forcing") / "forcing__0p1.parquet")
    masked = pd.read_parquet(_fine(zzz_fine, "climate_forcing") / "forcing_masked__0p1.parquet")
    cells = _eligibility_fine(zzz_fine, "wind", "central")
    assert set(forcing["cell_id"]) == set(cells["cell_id"])
    assert len(forcing) == len(cells) * N_MEMBERS
    assert masked.empty


def _eligibility_fine(zzz_fine, tech, scenario):
    return pd.read_parquet(
        _fine(zzz_fine, "land_eligibility") / f"cells_{tech}__{scenario}__0p1.parquet"
    )


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
def test_f5_and_f6_run_on_the_coarse_cells_with_the_same_files(zzz, zzz_fine, tech):
    candidates = pd.read_parquet(
        _fine(zzz_fine, "land_eligibility") / f"candidates_{tech}__central__0p1.parquet"
    )
    potential = pd.read_parquet(
        _fine(zzz_fine, "technical_potential") / f"potential_{tech}__central__0p1.parquet"
    )
    summary = pd.read_parquet(_fine(zzz_fine, "lcoe_modeling") / f"lcoe_summary_{tech}__0p1.parquet")
    assert set(potential["cell_id"]) <= set(candidates["cell_id"])
    assert len(summary) == len(potential) > 0
    assert set(zip(summary["cell_id"], summary["member"].astype(str), strict=True)) == set(
        zip(potential["cell_id"], potential["member"].astype(str), strict=True)
    )


# -- F7 ----------------------------------------------------------------------------------------------------




class _HandWorld:
    """The ZZZ tables of one technology, read back for plain-arithmetic LCOE of any (cell, member, sample)."""

    def __init__(self, zzz, tech):

        self.tech = tech
        art = _phase(zzz, "lcoe_modeling")
        self.design = pd.read_parquet(art / f"design_matrix_{tech}__0p05.parquet").set_index("sample")
        self.potential = (
            pd.read_parquet(
                _phase(zzz, "technical_potential") / f"potential_{tech}__central__0p05.parquet"
            )
            .astype({"member": str})
            .set_index(["cell_id", "member"])
        )
        self.candidates = pd.read_parquet(
            _phase(zzz, "land_eligibility") / f"candidates_{tech}__central__0p05.parquet"
        ).set_index("cell_id")
        self.forcing = (
            pd.read_parquet(_phase(zzz, "climate_forcing") / "forcing__0p05.parquet")
            .astype({"member": str})
            .set_index(["cell_id", "member"])
        )
        self.nominal, self.degradation_model = _group3_nominal(tech)
        self.energy_key = "gamma" if tech == "solar" else "eta_loss"

    def lcoe(self, cell, member, sample):
        s = {
            k: float(self.design.loc[sample, k]) if k in self.design.columns else v
            for k, v in self.nominal.items()
        }
        x, x0 = s[self.energy_key], self.nominal[self.energy_key]
        row = self.potential.loc[(cell, member)]
        d_t = float(self.forcing.loc[(cell, member), "dT"])
        factor = (1 + x * d_t) / (1 + x0 * d_t) if self.tech == "solar" else x / x0
        return _hand_lcoe(
            row["P_MW"],
            self.candidates.loc[cell, "dist_sub_km"],
            self.candidates.loc[cell, "dist_road_km"],
            row["E_MWh"] * factor,
            s,
            _bounds(self.degradation_model, self.candidates.loc[cell, "pvcz_zone"]),
        )


def _carries(entry, tech):
    """The member declares the channel the technology reads (M-F4-06): wind needs `resource_wind`, solar reads none of the wind channel."""
    return entry["channels"]["resource_wind"] if tech == "wind" else True


def _core_members(zzz, tech=None):
    entries = yaml.safe_load(
        (_phase(zzz, "climate_forcing") / "members__0p05.yaml").read_text(encoding="utf-8")
    )["members"]
    return [e["member"] for e in entries if e["window"] == "2041-2070" and _carries(e, tech)]




























@pytest.mark.synthetic
def test_no_path_the_pipeline_read_is_outside_the_data_directory(zzz):
    """COMMAND 37: every layer of the registry and every input hashed by grid_alignment is inside GEOFREA_DATA_DIR; the manifest uses the `data` root only."""
    data = zzz[0].resolve()
    registry = json.loads(
        (zzz[0] / "outputs" / "ZZZ" / "data_acquisition" / "summary__0p05.json").read_text(
            encoding="utf-8"
        )
    )
    outside = []
    for layer in registry["layers"]:
        for path in ([layer["path"]] if layer.get("path") else []) + list(layer.get("paths") or []):
            if ":" in path and not path.startswith(("data:", "repo:")):  # an absolute path
                candidate = Path(path).resolve()
            elif path.startswith("data:"):
                candidate = data / path.split(":", 1)[1]
            else:
                continue
            if data not in (candidate, *candidate.parents):
                outside.append(path)
    assert outside == []
    hashed = json.loads(
        (zzz[0] / "interim" / "ZZZ" / "grid_alignment" / "input_sha256.json").read_text(
            encoding="utf-8"
        )
    )
    assert all(data in Path(k.split("|")[0]).resolve().parents for k in hashed)
    manifest = json.loads(
        (zzz[0] / "outputs" / "ZZZ" / "manifest.json").read_text(encoding="utf-8")
    )
    assert {a["path"]["root"] for a in manifest["artifacts"].values()} == {"data"}


@pytest.mark.synthetic
def test_the_run_used_no_network(zzz):
    """The fixture refused every socket connection while the phases ran; the run succeeded, so none was attempted."""
    assert socket.socket.connect is _no_network


# -- F7b: existing units against the exclusion set, the LCOE deciles and the published estimates ----------------


def _validation(zzz, name, fine=False):
    base = _fine(zzz, "external_validation") if fine else _phase(zzz, "external_validation")
    return pd.read_parquet(base / f"{name}__{'0p1' if fine else '0p05'}.parquet")


# hand values of `generate_zzz_fixture.GEM_UNITS`: capacity in valid pixels and the excluded share each constraint gives
HAND_EXCLUSION = {
    "wind": {  # units of 10 (E1), 20 (free), 30 (free) and 40 MW (E5), 100 MW in the grid, 5 MW outside it; none lies near the settlement
        "E1": 0.1,
        "E2": 0.0,
        "E3": 0.0,
        "E4": 0.0,
        "E5": 0.4,
        "E6": 0.0,
        "combined": 0.5,
    },
    "solar": {  # units of 12 (free), 8 (E5), 6 (E1 and E5) and 4 MW (E6: a pixel of the settlement), 30 MW in the grid
        "E1": 6 / 30,
        "E2": 0.0,
        "E3": 0.0,
        "E4": 0.0,
        "E5": 14 / 30,
        "E6": 4 / 30,
        "combined": 18 / 30,
    },
}


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
def test_f7b_excluded_shares_under_the_units_equal_the_hand_computation(zzz, tech):
    table = _validation(zzz, "exclusion_shares")
    rows = table[(table["technology"] == tech) & (table["row_set"] == "operating")].set_index(
        "constraint"
    )
    assert set(rows.index) == {"E1", "E2", "E3", "E4", "E5", "E6", "combined"}
    for constraint, expected in HAND_EXCLUSION[tech].items():
        assert rows.loc[constraint, "mean_excluded_share"] == pytest.approx(expected, abs=1e-6)
    combined = rows.loc["combined"]
    assert combined["share_above_0"] == pytest.approx(HAND_EXCLUSION[tech]["combined"], abs=1e-6)
    assert combined["share_at_least_half"] == pytest.approx(combined["share_above_0"])
    assert combined["share_equal_1"] == pytest.approx(combined["share_above_0"])
    assert rows.loc["E1", "share_equal_1"] == pytest.approx(HAND_EXCLUSION[tech]["E1"], abs=1e-6)


@pytest.mark.synthetic
def test_f7b_counts_the_unit_outside_the_grid_and_leaves_out_units_that_are_not_operating(zzz):
    table = _validation(zzz, "exclusion_shares")
    wind = table[(table["technology"] == "wind") & (table["constraint"] == "E1")].iloc[0]
    assert wind["n_units"] == 5 and wind["capacity_mw"] == pytest.approx(105.0)
    assert wind["n_outside_grid"] == 1 and wind["capacity_outside_grid_mw"] == pytest.approx(5.0)
    assert wind["n_evaluated"] == 4 and wind["capacity_evaluated_mw"] == pytest.approx(100.0)
    solar = table[(table["technology"] == "solar") & (table["constraint"] == "E1")].iloc[0]
    assert solar["n_units"] == 4 and solar["capacity_mw"] == pytest.approx(
        30.0
    )  # 'announced' left out


def _hand_deciles(candidates: pd.DataFrame, lcoe: pd.DataFrame) -> dict[int, int]:
    """Deciles of eligible area ordered by LCOE, computed with plain loops (the cell goes to the decile of its area midpoint)."""
    by_cell = dict(zip(lcoe["cell_id"], lcoe["lcoe_nominal"], strict=True))
    ordered = sorted(
        zip(candidates["cell_id"], candidates["eligible_area_km2"], strict=True),
        key=lambda item: (by_cell[item[0]], item[0]),
    )
    total = sum(area for _, area in ordered)
    done, out = 0.0, {}
    for cell, area in ordered:
        out[int(cell)] = min(int((done + area / 2.0) / total * 10), 9) + 1
        done += area
    return out


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
def test_f7b_enrichment_equals_a_hand_recomputation_from_the_candidates_and_the_nominal_lcoe(
    zzz, tech
):
    candidates = pd.read_parquet(
        _phase(zzz, "land_eligibility") / f"candidates_{tech}__central__0p05.parquet"
    )
    lcoe = pd.read_parquet(_phase(zzz, "lcoe_modeling") / f"lcoe_summary_{tech}__0p05.parquet")
    lcoe = lcoe[lcoe["member"].astype(str) == "m0"]
    decile = _hand_deciles(candidates, lcoe)
    units = _validation(zzz, "validation_units")
    units = units[(units["technology"] == tech) & units["in_grid"]]
    assert {
        int(c): int(d)
        for c, d in zip(units["cell_id"], units["decile"], strict=True)
        if pd.notna(d)
    } == {int(c): decile[int(c)] for c in units["cell_id"] if int(c) in decile}
    in_candidates = units[units["cell_id"].isin(decile)]
    table = _validation(zzz, "enrichment")
    rows = table[(table["technology"] == tech) & (table["row_set"] == "operating")]
    total_area = candidates["eligible_area_km2"].sum()
    for d in (1, 2, 3):
        low = rows[(rows["kind"] == "lowest") & (rows["decile"] == d)].iloc[0]
        cells = [c for c, k in decile.items() if k <= d]
        area_share = (
            candidates[candidates["cell_id"].isin(cells)]["eligible_area_km2"].sum() / total_area
        )
        capacity_share = (
            in_candidates[in_candidates["cell_id"].map(decile) <= d]["capacity_mw"].sum()
            / in_candidates["capacity_mw"].sum()
        )
        assert low["eligible_area_share"] == pytest.approx(area_share)
        assert low["capacity_share"] == pytest.approx(capacity_share)
        assert low["enrichment_ratio"] == pytest.approx(capacity_share / area_share)
    non_candidate = (
        units[~units["cell_id"].isin(decile)]["capacity_mw"].sum() / units["capacity_mw"].sum()
    )
    assert rows["capacity_share_non_candidate"].iloc[0] == pytest.approx(non_candidate)
    assert rows[rows["kind"] == "decile"]["eligible_area_share"].sum() == pytest.approx(1.0)


@pytest.mark.synthetic
def test_f7b_published_comparison_is_empty_and_flagged_while_there_are_no_entries(zzz):
    path = _phase(zzz, "external_validation") / "published_comparison__0p05.parquet"
    assert len(pd.read_parquet(path)) == 0
    flag = json.loads(pq.read_schema(path).metadata[b"geofrea_validation_skipped"])
    assert flag["open_question"] == "OQ-057"
    provenance = json.loads(pq.read_schema(path).metadata[b"geofrea_validation_provenance"])
    assert (
        provenance["synthetic_inventory"] is True
        and "plausibility evidence" in provenance["interpretation"]
    )


@pytest.mark.synthetic
def test_f7b_runs_at_the_coarse_scale_and_the_pixel_level_exclusions_do_not_change(zzz, zzz_fine):
    fine = _validation(zzz_fine, "exclusion_shares", fine=True)
    coarse = _validation(zzz, "exclusion_shares")
    pd.testing.assert_frame_equal(
        fine, coarse
    )  # the engine is evaluated at the pixels, whatever the cell size
    assert len(_validation(zzz_fine, "enrichment", fine=True)) == len(
        _validation(zzz, "enrichment")
    )


def _tables_of(zzz_fine, phases):
    """Every parquet table the phases wrote at the 0.1 degree scale, by relative path."""
    out = {}
    for phase in phases:
        for path in sorted(_fine(zzz_fine, phase).glob("*.parquet")):
            out[f"{phase}/{path.name}"] = pd.read_parquet(path)
    return out


@pytest.mark.synthetic
def test_v06_f5_and_f6_do_not_change_when_the_plant_inventory_is_absent(zzz_fine, monkeypatch):
    """D-F7b-005: the tables of F5 and F6 are identical with and without the unit file (the inventory feeds F7b only)."""
    import shutil

    import main

    # the scale check ran last, so its manifest is the one that matches the shared layer registry
    monkeypatch.setenv(
        "GEOFREA_DATA_DIR", str(zzz_fine[0])
    )  # the autouse fixture re-points it per test
    phases = ("technical_potential", "lcoe_modeling")
    before = _tables_of(zzz_fine, phases)
    assert before
    inventory = zzz_fine[0] / "raw" / "gem"
    parked = zzz_fine[0] / "raw" / "gem_parked"
    shutil.move(str(inventory), str(parked))
    try:
        settings = load_settings(main.SETTINGS_YAML)
        ok, _orchestrator, results = main.run_geofrea(
            "ZZZ",
            ["lcoe_modeling"],
            list(phases),
            settings.geospatial.resolutions,
            settings.geospatial.distance_cap_km,
            load_audit_config(main.AUDIT_YAML),
            "zzz-v06-perturbation",
            False,
            None,
            tuple(settings.run.technologies),
            False,
            "all",  # the tests read the figures the setting `all` draws; the development default is `summary`
            settings.memory.max_batch_gb,
            "0p1deg",
        )
        assert ok, {k: v.status for k, v in results.items()}
        assert all(results[name].status == "success" for name in phases)
        after = _tables_of(zzz_fine, phases)
    finally:
        shutil.move(str(parked), str(inventory))
    assert before.keys() == after.keys()
    for key, frame in before.items():
        pd.testing.assert_frame_equal(frame, after[key], obj=key)


# -- the LCOE maps ---------------------------------------------------------------------------


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
def test_the_lcoe_map_of_the_reference_member_equals_the_f6_table_cell_by_cell(zzz, tech):
    import rasterio

    summary = pd.read_parquet(_phase(zzz, "lcoe_modeling") / f"lcoe_summary_{tech}__0p05.parquet")
    reference = summary[summary["member"].astype(str) == "m0"].set_index("cell_id")["lcoe_nominal"]
    with rasterio.open(_phase(zzz, "lcoe_maps") / f"lcoe_nominal_{tech}__0p05.tif") as src:
        raster, transform = src.read(1), src.transform
    lat, lon = (
        pd.read_parquet(_phase(zzz, "land_eligibility") / f"candidates_{tech}__central__0p05.parquet")
        .set_index("cell_id")
        .loc[reference.index, ["lat_c", "lon_c"]]
        .to_numpy()
        .T
    )
    rows, cols = rasterio.transform.rowcol(transform, lon, lat)
    np.testing.assert_allclose(raster[rows, cols], reference.to_numpy(), rtol=1e-6)
    figures = {p.name for p in (_phase(zzz, "lcoe_maps", "figures")).glob("*.png")}
    maps = {p.name for p in (_phase(zzz, "lcoe_maps", "maps")).glob("*.png")}
    assert f"ZZZ_F6_lcoe-nominal_{tech}_central_ref__0p05.png" in maps
    assert f"ZZZ_F6_supply-curve_{tech}_central_ref__0p05.png" in figures
    assert f"ZZZ_F6_lcoe-nominal_{tech}_SSP1-2.6_2041-2070__0p05.png" in maps




# -- deterministic artifacts (COMMAND 24, A-02) ----------------------------------------------------------


@pytest.mark.synthetic
def test_every_registered_json_artifact_holds_no_timestamp_run_time_or_absolute_path(zzz):
    from geofrea.core.artifact_json import find_nondeterministic

    country = zzz[0] / "outputs" / "ZZZ"
    files = [*sorted(country.glob("*/summary__0p05.json")), country / "grid_alignment" / "data" / "reference_grid.json"]
    assert len(files) > 5
    offenders = {}
    for path in files:
        found = find_nondeterministic(json.loads(path.read_text(encoding="utf-8")))
        if found:
            offenders[path.relative_to(country).as_posix()] = found[:3]
    assert not offenders, offenders


@pytest.mark.synthetic
def test_parquet_metadata_holds_no_timestamp_or_absolute_path(zzz):
    import re

    pattern = re.compile(
        r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}|[A-Za-z]:[\/]|(?<![\w.])/(?:Users|home|mnt|tmp|var)/"
    )
    offenders = {}
    for path in sorted((zzz[0] / "outputs" / "ZZZ").rglob("*.parquet")):
        meta = pq.read_schema(path).metadata or {}
        for key, value in meta.items():
            if key == b"pandas":
                continue
            text = key.decode("utf-8", "replace") + "=" + value.decode("utf-8", "replace")
            if pattern.search(text):
                offenders.setdefault(path.name, []).append(text[:120])
    assert not offenders, offenders


@pytest.fixture
def advancing_clock(monkeypatch):
    """A clock injected into the orchestrator and the audit: every reading is one hour after the previous, so no two runs share a time."""
    from datetime import UTC, datetime, timedelta

    import geofrea.core.orchestrator as orchestrator_module
    import geofrea.data_quality_audit.audit as audit_module

    ticks = iter(range(10_000))
    base = datetime(2030, 1, 1, tzinfo=UTC)

    def now(tz=None):
        return base + timedelta(hours=next(ticks))

    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now(tz)

    monkeypatch.setattr(orchestrator_module, "_now_iso", lambda: now().isoformat())
    monkeypatch.setattr(audit_module, "datetime", FakeDatetime)


@pytest.mark.synthetic
def test_the_audit_report_has_the_same_hash_when_f1b_runs_twice(zzz, monkeypatch, advancing_clock):
    import main

    monkeypatch.setenv(
        "GEOFREA_DATA_DIR", str(zzz[0])
    )  # the autouse conftest fixture re-points it per test

    def audit_hash():
        settings = load_settings(main.SETTINGS_YAML)
        ok, orchestrator, _ = main.run_geofrea(
            "ZZZ",
            ["data_quality_audit"],
            ["data_quality_audit"],
            settings.geospatial.resolutions,
            settings.geospatial.distance_cap_km,
            load_audit_config(main.AUDIT_YAML),
            "zzz-f1b-twice",
            False,
            None,
            tuple(settings.run.technologies),
            False,
            "all",  # the tests read the figures the setting `all` draws; the development default is `summary`
            settings.memory.max_batch_gb,
        )
        assert ok
        entry = orchestrator.manifest.artifacts["audit_report"]
        return entry.sha256, orchestrator.manifest.phases["data_quality_audit"].finished_at

    first_hash, first_finished = audit_hash()
    second_hash, second_finished = audit_hash()
    assert second_finished != first_finished  # the phase really ran again
    assert second_hash == first_hash


# -- F8: the thesis outputs, read from the registered artifacts (M-F8-01, M-F8-02) ----------------------------------

THESIS_TABLES = {
    "T-R3": ["cf_agreement_ZZZ_{t}"],
    "T-M2": ["methods_ZZZ_{t}"],
    "T-M3": ["uncertain_parameters_ZZZ_{t}"],
    "T-R2": ["potential_ZZZ_{t}", "land_interval_ZZZ_{t}"],
}
THESIS_FIGURES = {
    "T-R1": "potential_density_ZZZ_{t}",
    "T-R3": "cf_change_ZZZ_{t}",
    "T-R11": "lcoe_map_ZZZ_{t}",
    "T-O3": "supply_curves_ZZZ_{t}",
}


def _thesis(zzz):
    return zzz[0] / "outputs" / "thesis"


def _graph_of_the_orchestrator(technologies):
    """The phase graph the orchestrator derives from the phase specifications (T-M1 draws it)."""
    import main

    return main.thesis_phase_graph(tuple(technologies))


def _build_thesis(out_dir, technologies=("solar", "wind")):
    import main
    from geofrea.results_synthesis.runner import build_thesis

    return build_thesis(
        "ZZZ",
        technologies,
        technologies_yaml=main.TECHNOLOGIES_YAML,
        experiments_yaml=main.EXPERIMENTS_YAML,
        parameters_json=main.PARAMETERS_JSON,
        methodology_md=main.METHODOLOGY_MD,
        out_dir=out_dir,
        phase_graph=_graph_of_the_orchestrator(technologies),
    )


@pytest.mark.synthetic
def test_f8_gate_marks_a_synthetic_build_as_not_official_and_refuses_an_official_one_without_a_round(zzz, tmp_path, monkeypatch):
    import shutil

    from geofrea.results_synthesis.official_gate import OfficialRoundError

    copied = tmp_path / "copy"
    shutil.copytree(zzz[0] / "outputs" / "ZZZ", copied / "outputs" / "ZZZ")
    (copied / "outputs" / "ZZZ" / "manifest__0p1.json").unlink(missing_ok=True)
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(copied))

    first = tmp_path / "default"
    assert _build_thesis(first).publication == {"official": False}
    provenance = next(first.glob("*.provenance.json"))
    assert json.loads(provenance.read_text(encoding="utf-8"))["publication"] == {"official": False}

    import main
    from geofrea.results_synthesis.runner import build_thesis

    refused = tmp_path / "refused"
    with pytest.raises(OfficialRoundError, match="no official round"):
        build_thesis(
            "ZZZ",
            ("solar", "wind"),
            technologies_yaml=main.TECHNOLOGIES_YAML,
            experiments_yaml=main.EXPERIMENTS_YAML,
            parameters_json=main.PARAMETERS_JSON,
            methodology_md=main.METHODOLOGY_MD,
            out_dir=refused,
            outputs=tmp_path / "no_outputs",
            official=True,
        )
    assert not refused.exists()


@pytest.mark.synthetic
def test_f8_writes_every_implemented_output_with_its_thesis_name_and_a_provenance_file(zzz):
    _, results = zzz
    assert results["results_synthesis"].status == "success"
    thesis = _thesis(zzz)
    for t_id, whats in THESIS_TABLES.items():
        for what in whats:
            for tech in ("solar", "wind"):
                stem = f"T-{t_id[2:]}_{what.format(t=tech)}"
                for suffix in (".csv", ".tex", ".provenance.json"):
                    assert (thesis / f"{stem}{suffix}").stat().st_size > 0, stem + suffix
    for t_id, what in THESIS_FIGURES.items():
        for tech in ("solar", "wind"):
            stem = f"T-{t_id[2:]}_{what.format(t=tech)}"
            for suffix in (".png", ".pdf", ".provenance.json"):
                assert (thesis / f"{stem}{suffix}").stat().st_size > 0, stem + suffix
    assert (thesis / "T-M3_members_ZZZ.csv").is_file()
    for suffix in (".png", ".pdf", ".provenance.json"):
        assert (thesis / f"T-M1_framework_dag{suffix}").stat().st_size > 0
    for what in ("exclusion_shares", "enrichment", "published_comparison"):
        assert (thesis / f"T-R9_{what}_ZZZ.csv").is_file()
        assert (thesis / f"T-R9_{what}_ZZZ.tex").is_file()
    assert (thesis / "T-R9_units_ZZZ.csv").is_file()
    manifest = json.loads((thesis / "thesis_manifest.json").read_text(encoding="utf-8"))
    built = manifest["countries"]["ZZZ"]["built"]
    assert set(built) >= {"T-M1", "T-M2", "T-M3", "T-R1", "T-R2", "T-R3", "T-R9", "T-R11", "T-O3"}


@pytest.mark.synthetic
def test_f8_stamps_a_fixture_build_as_test_values_in_the_caption_and_the_provenance(zzz):
    thesis = _thesis(zzz)
    stem = thesis / "T-R2_potential_ZZZ_solar"
    provenance = json.loads(stem.with_suffix(".provenance.json").read_text(encoding="utf-8"))
    assert provenance["test_values"] is True and provenance["caption"].startswith("TEST VALUES")
    import main

    assert provenance["methodology_version"] == main._read_methodology_version(main.METHODOLOGY_MD)
    assert provenance["artifacts_read"]["potential_aggregates_solar"]
    assert "TEST VALUES" in stem.with_suffix(".tex").read_text(encoding="utf-8")


@pytest.mark.synthetic
def test_f8_numbers_equal_the_rows_they_were_read_from(zzz):
    thesis = _thesis(zzz)
    for tech in ("solar", "wind"):
        aggregates = pd.read_parquet(
            _phase(zzz, "technical_potential") / f"potential_aggregates_{tech}__0p05.parquet"
        )
        table = pd.read_csv(thesis / f"T-R2_potential_ZZZ_{tech}.csv")
        row = table[(table["scenario"] == "central") & (table["quantity"] == "P_GW")].iloc[0]
        central = aggregates[aggregates["scenario"] == "central"]
        assert row["reference_m0"] == pytest.approx(
            float(central[central["member"] == "m0"]["P_GW"].iloc[0])
        )
        others = central[central["member"] != "m0"]["P_GW"]
        assert others.min() - 1e-9 <= row["core_min"] <= row["core_max"] <= others.max() + 1e-9
        interval = pd.read_csv(thesis / f"T-R2_land_interval_ZZZ_{tech}.csv")
        assert set(interval.columns) >= {"restrictive", "central", "permissive"}


def _core_members(zzz, tech=None):
    """The members of the core window that carry the channels of `tech`, from `members.yaml` of the climate phase."""
    entries = yaml.safe_load(
        (_phase(zzz, "climate_forcing") / "members__0p05.yaml").read_text(encoding="utf-8")
    )["members"]
    return {e["member"] for e in entries if str(e["window"]) == "2041-2070" and _carries(e, tech)}




@pytest.mark.synthetic
def test_f8_shows_the_empty_published_comparison_as_empty_and_says_why(zzz):
    published = pd.read_csv(_thesis(zzz) / "T-R9_published_comparison_ZZZ.csv")
    provenance = json.loads(
        (_thesis(zzz) / "T-R9_published_comparison_ZZZ.provenance.json").read_text(encoding="utf-8")
    )
    stored = pd.read_parquet(_phase(zzz, "external_validation") / "published_comparison__0p05.parquet")
    assert len(published) == len(stored)
    assert "M-F7b-04" in provenance["caption"]
    if stored.empty:
        assert "The table is empty" in provenance["caption"]


@pytest.mark.synthetic
def test_f8_is_deterministic_and_needs_only_the_registered_artifacts(zzz, tmp_path, monkeypatch):
    """Copy `outputs/ZZZ` alone (no raw, interim or shared data) to a new data directory and build twice: the same bytes each time and as the phase's."""
    import shutil

    copied = tmp_path / "copy"
    shutil.copytree(zzz[0] / "outputs" / "ZZZ", copied / "outputs" / "ZZZ")
    # the phase ran before the scale check existed, so its tables hold the default scale only
    (copied / "outputs" / "ZZZ" / "manifest__0p1.json").unlink(missing_ok=True)
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(copied))
    first, second = tmp_path / "first", tmp_path / "second"
    summary = _build_thesis(first)
    _build_thesis(second)
    files = sorted(p.name for p in first.iterdir())
    assert files == sorted(p.name for p in second.iterdir()) and len(files) > 40
    for name in files:
        assert (first / name).read_bytes() == (second / name).read_bytes(), name
        original = _thesis(zzz) / name
        if name != "thesis_manifest.json" and original.is_file():
            assert (first / name).read_bytes() == original.read_bytes(), name
    assert summary.test_values is True


@pytest.mark.synthetic
def test_f8_refuses_an_artifact_that_changed_after_it_was_registered(zzz, tmp_path, monkeypatch):
    import shutil

    from geofrea.results_synthesis.inputs import ThesisInputError

    copied = tmp_path / "copy"
    shutil.copytree(zzz[0] / "outputs" / "ZZZ", copied / "outputs" / "ZZZ")
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(copied))
    target = (
        copied
        / "outputs"
        / "ZZZ"
        / "technical_potential"
        / "data"
        / "potential_aggregates_solar__0p05.parquet"
    )
    target.write_bytes(target.read_bytes() + b"\0")
    with pytest.raises(ThesisInputError, match="changed since it was registered"):
        _build_thesis(tmp_path / "out", technologies=("solar",))




@pytest.mark.synthetic
def test_the_scale_check_writes_its_thesis_outputs_apart(zzz, zzz_fine):
    fine_dir = zzz[0] / "outputs" / "thesis__0p1deg"
    assert (fine_dir / "T-R2_potential_ZZZ_solar.csv").is_file()
    default = pd.read_csv(_thesis(zzz) / "T-R2_potential_ZZZ_solar.csv")
    fine = pd.read_csv(fine_dir / "T-R2_potential_ZZZ_solar.csv")
    assert len(default) == len(fine)










@pytest.mark.synthetic
def test_f8_t_m1_draws_the_graph_of_the_orchestrator_and_marks_the_axes_of_the_configuration(zzz):
    provenance = json.loads(
        (_thesis(zzz) / "T-M1_framework_dag.provenance.json").read_text(encoding="utf-8")
    )
    graph = _graph_of_the_orchestrator(("solar", "wind"))
    assert provenance["edges"] == [
        [a, b] for a, b in sorted((n, p) for p, needs in graph.items() for n in needs)
    ]
    assert provenance["member_axis"] == sorted(
        ["climate_forcing", "technical_potential", "lcoe_modeling"]
    )
    assert set(provenance["scenario_axis"]) <= set(graph)
    assert "Framework of GeoFREA as the directed acyclic graph" in provenance["caption"]


@pytest.mark.synthetic
@pytest.mark.parametrize("tech", ["solar", "wind"])
def test_f8_t_r3_share_in_agreement_equals_the_share_recomputed_from_the_potential_table(zzz, tech):
    from fractions import Fraction

    members = pd.DataFrame(
        yaml.safe_load(
            (_phase(zzz, "climate_forcing") / "members__0p05.yaml").read_text(encoding="utf-8")
        )["members"]
    )
    potential = pd.read_parquet(
        _phase(zzz, "technical_potential") / f"potential_{tech}__central__0p05.parquet"
    )
    wide = potential.pivot(index="cell_id", columns="member", values="CF")
    core = members[
        (members["window"].astype(str) == "2041-2070")
        & members["member"].isin(
            potential["member"].astype(str)
        )  # wind has no member of the GCM whose wind channel is excluded
    ]
    table = pd.read_csv(_thesis(zzz) / f"T-R3_cf_agreement_ZZZ_{tech}.csv").set_index("ssp")
    assert sorted(table.index) == sorted(core["ssp"].unique())
    for ssp, part in core.groupby("ssp"):
        change = wide[part["member"].tolist()].sub(wide["m0"], axis=0)
        signs = np.sign(change.to_numpy())
        agree = np.maximum((signs > 0).sum(axis=1), (signs < 0).sum(axis=1))
        marked = agree * 3 >= 2 * len(part)
        valid = change.notna().any(axis=1).to_numpy()
        assert table.loc[ssp, "n_gcms"] == len(part)
        assert table.loc[ssp, "n_cells_in_agreement"] == int(marked[valid].sum())
        assert table.loc[ssp, "share_in_agreement"] == pytest.approx(float(marked[valid].mean()))
        assert Fraction(table.loc[ssp, "min_share"]) == Fraction(2, 3)


@pytest.mark.synthetic
def test_the_manifest_2_7_registers_every_file_of_f2b_and_f3_and_records_the_peak_memory(zzz):
    """COMMAND 73 (R71-07, R71-08): one artifact per layer of F2b and per file of F3, each with its canonical content hash; a peak per phase."""
    import json

    manifest = json.loads((zzz[0] / "outputs" / "ZZZ" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "2.14"
    artifacts = manifest["artifacts"]

    siting = {k for k in artifacts if k.startswith("siting/")}
    assert siting == {f"siting/{p.stem}" for p in _phase(zzz, "siting_layers").glob("*.tif")}
    assert len(siting) == 13

    eligibility = {k for k in artifacts if k.startswith("eligibility/")}
    # the keys of the manifest carry no scale: only the file names do
    files_on_disk = {Path(unscaled_name(p.name)).stem for p in _phase(zzz, "land_eligibility").iterdir() if p.is_file()}
    assert eligibility == {f"eligibility/{stem}" for stem in files_on_disk}
    assert len(eligibility) == 27  # 23 and the pixel eligible fraction of the restrictive and permissive scenarios of the two technologies

    for key in siting | eligibility:
        assert artifacts[key]["content_sha256"], key
        assert artifacts[key]["phase"] in {"siting_layers", "land_eligibility"}

    executed = {name: e for name, e in manifest["phases"].items() if e["wall_s"] is not None}
    assert executed
    for name, entry in executed.items():
        assert entry["peak_rss_mb"] is not None and entry["peak_rss_mb"] > 0, name


@pytest.mark.synthetic
def test_every_key_a_phase_reads_is_in_its_scope(zzz):
    """Defect 1 (generality audit), COMMAND 127 item 5b: a phase that reads a config key its `PHASE_CONFIG_SCOPE` does not name would not run again when the
    key changes. The reads were recorded while the pipeline ran on ZZZ (`tests/synthetic/config_trace.py`); each leaf must be under a selector of the phase."""
    ran = set(CONFIG_TRACE.reads)
    assert {"grid_alignment", "land_eligibility", "technical_potential", "lcoe_modeling"} <= ran, sorted(ran)
    assert sum(len(v) for v in CONFIG_TRACE.reads.values()) > 50  # the recorder saw the run, not an empty set
    missing = uncovered(CONFIG_TRACE, "ZZZ")
    report = [f"  {phase}: {key}" for phase, keys in missing.items() for key in keys]
    assert not missing, "keys read by a phase that its PHASE_CONFIG_SCOPE does not name: " + "; ".join(report)
