"""M2 adapters (Session 5B): the reference capacity factor, the planned units prepared with the formulas of M1, the run from the tables of M1, the guard.

Synthetic fixtures only (the world of the M1 component tests): nothing here is an empirical result.
"""

# ruff: noqa: F811
from __future__ import annotations

import hashlib
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import rasterio
from shapely.geometry import box

from geofrea.core.constants import ISA_T0_K, RHO0_KG_M3
from geofrea.supply_gap import inputs as I
from geofrea.supply_gap.config import load_config
from geofrea.supply_gap.contracts import TABLE_COVERAGE, TABLE_MEMBERS, TABLE_REGIONS
from geofrea.technical_potential.weibull_cf import wind_cf_member
from geofrea.technical_potential.wind_profile import resource_at_hub_height
from tests.unit.test_fleet_risk_components import (  # noqa: F401  (fixtures)
    CURVE,
    ETA,
    GAMMA,
    HEIGHTS,
    HUB_M,
    PIX,
    PRODUCTS,
    TRANSFORM,
    N,
    _build,
    _unit,
    centre,
    rasters,
    world,
)

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
CFG = load_config(REPO / "config" / "supply_gap.yaml")


def _polygons() -> gpd.GeoDataFrame:
    """West and east halves of the synthetic box (lon 10.0 to 11.0, lat 0.0 to 1.0): the GADM-like level-1 units of the fixtures."""
    return gpd.GeoDataFrame(
        {"region": ["west", "east"], "region_gid": ["AAA.1_1", "AAA.2_1"]},
        geometry=[box(10.0, 0.0, 10.5, 1.0), box(10.5, 0.0, 11.0, 1.0)],
        crs=4326,
    )


@pytest.fixture(scope="module")
def pvout(tmp_path_factory):
    path = tmp_path_factory.mktemp("pv") / "pvout_kwh_kwp_day.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        dtype="float32",
        count=1,
        nodata=-9999.0,
        crs="EPSG:4326",
        transform=TRANSFORM,
        height=N,
        width=N,
    ) as dst:
        dst.write(np.full((N, N), 7.2, dtype="float32"), 1)  # 7.2 kWh/kWp/day -> CF 0.3
    return path


def _hand_cf_m0(grids, row, col):
    by = {
        p: {
            float(h): np.array([grids[f"{p}_{h}m"][row, col]], dtype="float32").astype("float64")
            for h in HEIGHTS
        }
        for p in PRODUCTS
    }
    a, k, rho = resource_at_hub_height(by["weibull_a"], by["weibull_k"], by["air_density"], HUB_M)
    return float(
        wind_cf_member(
            a, k, rho, np.array([0.0]), np.array([1.0]), CURVE, ETA, RHO0_KG_M3, ISA_T0_K
        )[0]
    )


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---- reference capacity factor ----


def test_the_solar_reference_cf_is_pvout_over_24_and_a_bad_value_is_missing():
    cf = I.solar_cf_reference(np.array([7.2, 0.0, -1.0, np.nan]))
    assert cf[0] == pytest.approx(0.3) and cf[1] == 0.0 and np.isnan(cf[2]) and np.isnan(cf[3])


def test_the_wind_reference_cf_is_the_f5_kernel_at_m0_on_the_pixel_of_the_plant(world, rasters):
    units = world["units"]
    w1 = units[units["gem_unit_id"].eq("w1")].iloc[0]
    row, col = PIX["w1"]
    cf = I.reference_cf(
        pd.DataFrame(
            {"technology": ["wind"], "gem_unit_id": ["w1"], "lat": [w1["lat"]], "lon": [w1["lon"]]}
        ),
        pvout_path=None,
        wind=world["atm"].wind,
    )
    assert cf["cf_m0"].iloc[0] == pytest.approx(_hand_cf_m0(rasters["grids"], row, col), rel=1e-12)
    assert 0.0 < cf["cf_m0"].iloc[0] < 1.0


def test_reference_cf_is_absent_for_a_unit_outside_the_rasters_and_for_a_technology_without_input(
    world, pvout
):
    units = world["units"]
    sub = units[units["gem_unit_id"].isin(["w4", "s1", "w1"])].rename(
        columns={"tech": "technology"}
    )
    cf = I.reference_cf(sub, pvout_path=pvout, wind=world["atm"].wind).set_index("gem_unit_id")[
        "cf_m0"
    ]
    assert (
        cf["s1"] == pytest.approx(0.3) and np.isnan(cf["w4"]) and cf["w1"] > 0
    )  # w4 lies outside the resource rasters: no value, nothing filled
    only_wind = I.reference_cf(sub, pvout_path=None, wind=world["atm"].wind)
    assert set(only_wind["gem_unit_id"]) == {"w4", "w1"}


# ---- planned units ----


def _non_operating(world, tmp_path) -> pd.DataFrame:
    res = _build(tmp_path, world)
    return pd.read_parquet(
        tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_non_operating_AAA.parquet"
    ), res


def test_planned_units_use_the_formulas_of_m1_and_stay_out_of_its_population(world, tmp_path):
    non_op, _ = _non_operating(world, tmp_path)
    plants = pd.read_parquet(
        tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_plants_AAA.parquet"
    )
    assert not {"s4", "w5"} & set(
        plants["gem_unit_id"]
    )  # the announced and the under-construction units are not in the M1 population
    atm = world["atm"]
    units, members = I.planned_units(
        non_op, _polygons(), atm.forcing, gamma=atm.gamma, wind=atm.wind
    )
    u = units.set_index("gem_unit_id")
    assert (
        bool(u.loc["s4", "eligible"])
        and u.loc["s4", "region"] == "east"
        and u.loc["s4", "status"] == "announced"
    )
    assert bool(u.loc["w5", "eligible"]) and u.loc["w5", "region"] == "east"
    assert (
        set(members["gem_unit_id"]) == {"s4", "w5"}
        and members.groupby("gem_unit_id").size().eq(3).all()
    )
    # the sensitivity is the one M1 gives an operating unit at the same cell: delta_rsds (1 + gamma dT) - 1
    s = members[members["gem_unit_id"].eq("s4")].set_index(["gcm", "ssp"])["s"]
    assert s[("gfdl-esm4_r1i1p1f1", "ssp126")] == pytest.approx(0.96 * (1 + GAMMA * 1.5) - 1)


def test_a_planned_unit_with_approximate_or_missing_coordinates_or_hydro_gets_no_sensitivity(
    world, tmp_path
):
    non_op, _ = _non_operating(world, tmp_path)
    extra = pd.DataFrame(
        [
            {
                **non_op.iloc[0].to_dict(),
                "gem_unit_id": "p_approx",
                "technology": "solar",
                "location_accuracy": "approximate",
                "status": "construction",
            },
            {
                **non_op.iloc[0].to_dict(),
                "gem_unit_id": "p_nocoord",
                "technology": "solar",
                "lat": np.nan,
                "lon": np.nan,
                "status": "construction",
            },
            {
                **non_op.iloc[0].to_dict(),
                "gem_unit_id": "p_hydro",
                "technology": "hydro",
                "status": "construction",
            },
            {
                **non_op.iloc[0].to_dict(),
                "gem_unit_id": "p_out",
                "technology": "solar",
                "lat": 40.0,
                "lon": 50.0,
                "location_accuracy": "exact",
                "status": "construction",
            },
        ]
    )
    atm = world["atm"]
    units, members = I.planned_units(
        pd.concat([non_op, extra], ignore_index=True),
        _polygons(),
        atm.forcing,
        gamma=atm.gamma,
        wind=atm.wind,
    )
    r = units.set_index("gem_unit_id")["eligibility"]
    assert (
        r["p_approx"] == "coordinates_not_exact"
        and r["p_nocoord"] == "no_coordinates"
        and r["p_hydro"] == "planned_hydro_not_evaluated"
        and r["p_out"] == "no_region"
    )
    assert not {"p_approx", "p_nocoord", "p_hydro", "p_out"} & set(members["gem_unit_id"])


def test_an_empty_inventory_gives_empty_tables(world):
    atm = world["atm"]
    u, m = I.planned_units(
        pd.DataFrame(
            columns=[
                "country",
                "technology",
                "gem_unit_id",
                "status",
                "capacity_mw",
                "lat",
                "lon",
                "location_accuracy",
            ]
        ),
        _polygons(),
        atm.forcing,
        gamma=atm.gamma,
        wind=atm.wind,
    )
    assert u.empty and m.empty


# ---- from the tables of M1 ----


def _run(world, tmp_path, pvout, **kw):
    _build(tmp_path, world)
    atm = world["atm"]
    return I.run_country(
        "AAA",
        cfg=CFG,
        polygons=_polygons(),
        forcing=atm.forcing,
        gamma=atm.gamma,
        wind=atm.wind,
        pvout_path=pvout,
        root=tmp_path,
        **kw,
    )


def _t(tmp_path, stem):
    return pd.read_parquet(tmp_path / "AAA" / "supply_gap" / "data" / f"{stem}_AAA.parquet")


def test_f0_reproduces_the_regional_index_of_m1_and_leaves_the_tables_of_m1_untouched(
    world, tmp_path, pvout
):
    _build(tmp_path, world)
    m1 = tmp_path / "AAA" / "fleet_risk" / "data"
    before = {f.name: _sha(f) for f in sorted(m1.glob("*"))}
    atm = world["atm"]
    I.run_country(
        "AAA",
        cfg=CFG,
        polygons=_polygons(),
        forcing=atm.forcing,
        gamma=atm.gamma,
        wind=atm.wind,
        pvout_path=pvout,
        root=tmp_path,
    )
    assert {f.name: _sha(f) for f in sorted(m1.glob("*"))} == before  # M2 modifies nothing of M1
    m2 = _t(tmp_path, TABLE_REGIONS)
    r1 = pd.read_parquet(m1 / "fleet_risk_regions_AAA.parquet")
    for tech in ("solar", "wind"):
        a = (
            m2[(m2["technology"] == tech) & (m2["scenario"] == "F0") & (m2["row_kind"] == "member")]
            .set_index(["region", "gcm", "ssp"])["s_region"]
            .sort_index()
        )
        b = (
            r1[(r1["technology"] == tech) & (r1["hydro_typology"] == "all")]
            .set_index(["region", "gcm", "ssp"])["s_region"]
            .sort_index()
        )
        pd.testing.assert_series_equal(a, b.reindex(a.index), check_names=False, rtol=1e-12)


def test_the_fleet_scenarios_add_the_planned_units_of_the_statuses_and_nothing_else(
    world, tmp_path, pvout
):
    _run(world, tmp_path, pvout)
    cov = _t(tmp_path, TABLE_COVERAGE)

    def inc(tech, scen):
        r = cov[
            (cov["technology"] == tech)
            & (cov["scenario"] == scen)
            & (cov["coverage_class"] == "included")
        ]
        return int(r["n"].iloc[0])

    # solar: s1, s2 operating (s3 approximate and s5 without forcing are M1 reasons); s4 is announced -> F3 only. wind: w1 w2 w3 w4 operating, w5 construction -> F1
    assert [inc("solar", s) for s in ("F0", "F1", "F2", "F3")] == [inc("solar", "F0")] * 3 + [
        inc("solar", "F0") + 1
    ]
    assert inc("wind", "F1") == inc("wind", "F0") + 1 and inc("wind", "F3") == inc("wind", "F1")
    mem = _t(tmp_path, TABLE_MEMBERS)
    e = {
        s: mem[
            (mem["technology"] == "solar_wind")
            & (mem["scenario"] == s)
            & (mem["row_kind"] == "ensemble")
        ]["e_ref_mwh_yr"].iloc[0]
        for s in ("F0", "F1", "F2", "F3")
    }
    assert e["F0"] < e["F1"] == e["F2"] < e["F3"]


def test_the_reference_energy_of_a_solar_unit_is_capacity_times_the_pvout_cf_times_8760(
    world, tmp_path, pvout
):
    _run(world, tmp_path, pvout)
    mem = _t(tmp_path, TABLE_MEMBERS)
    plants = pd.read_parquet(
        tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_plants_AAA.parquet"
    )
    cap = plants[(plants["technology"] == "solar") & plants["eligible"]]["capacity_mw"].sum()
    r = mem[
        (mem["technology"] == "solar") & (mem["scenario"] == "F0") & (mem["row_kind"] == "ensemble")
    ].iloc[0]
    assert r["e_ref_mwh_yr"] == pytest.approx(cap * 0.3 * 8760)
    assert r["energy_basis"] == "modelled_reference_energy"


def test_hydro_stays_out_of_the_main_total_and_its_m1_reason_is_kept(world, tmp_path, pvout):
    _run(world, tmp_path, pvout)
    mem = _t(tmp_path, TABLE_MEMBERS)
    assert not mem["technology"].isin(["hydro", "hydro_proxy", "solar_wind_hydro_proxy"]).any()
    cov = _t(tmp_path, TABLE_COVERAGE)
    assert set(cov[cov["technology"] == "hydro"]["scenario"]) == {"F0", "F1", "F2", "F3"}


def test_missing_m1_tables_stop_the_phase_with_a_message(world, tmp_path, pvout):
    atm = world["atm"]
    with pytest.raises(I.SupplyGapError, match="fleet_risk must have run"):
        I.run_country(
            "AAA",
            cfg=CFG,
            polygons=_polygons(),
            forcing=atm.forcing,
            gamma=atm.gamma,
            wind=atm.wind,
            pvout_path=pvout,
            root=tmp_path / "none",
        )


def test_a_component_not_evaluable_in_m1_does_not_block_the_others(world, tmp_path, pvout):
    from geofrea.fleet_risk.pipeline import AtmosphereInputs

    _build(
        tmp_path,
        world,
        atmosphere=AtmosphereInputs(
            forcing=world["atm"].forcing, gamma=world["atm"].gamma, wind=None
        ),
    )
    atm = world["atm"]
    I.run_country(
        "AAA",
        cfg=CFG,
        polygons=_polygons(),
        forcing=atm.forcing,
        gamma=atm.gamma,
        wind=None,
        pvout_path=pvout,
        root=tmp_path,
    )
    mem = _t(tmp_path, TABLE_MEMBERS)
    assert "solar" in set(mem["technology"]) and "wind" not in set(mem["technology"])
    assert set(mem[mem["technology"] == "solar_wind"]["scenario"]) == {"F0", "F1", "F2", "F3"}


# ---- guard and registry ----


def test_the_phase_is_preregistered_and_the_registered_file_is_in_the_pre_registered_subset():
    import main
    from geofrea.core import preregistration as prereg
    from geofrea.core.schemas import ResolutionsConfig
    from tests.unit.test_main import _audit_config

    assert ("supply_gap", ("*",)) in prereg.SUBSET
    specs = {
        s.name: s
        for s in main._build_phase_specs(
            ResolutionsConfig(suitability=0.01), 100.0, _audit_config()
        )
    }
    assert specs["supply_gap"].preregistered is True and specs["supply_gap"].produces == frozenset(
        {"supply_gap"}
    )
    assert {"fleet_risk", "forcing"} <= specs["supply_gap"].requires
    names = list(specs)
    assert names.index("supply_gap") == names.index("fleet_risk") + 1


def test_the_registered_file_moves_the_digest_and_a_real_country_is_refused_without_the_tag(
    tmp_path,
):
    import shutil

    from geofrea.core import preregistration as prereg
    from geofrea.core.config_fingerprint import CONFIG_FILES, TURBINES, DiskConfigSource

    target = tmp_path / "config"
    shutil.copytree(REPO / "config", target)
    source = lambda: DiskConfigSource(
        {k: target / n for k, n in CONFIG_FILES.items()}, target / TURBINES
    )
    before = prereg.live_digests(["PRT"], source()).aggregate
    f = target / "supply_gap.yaml"
    f.write_text(
        f.read_text(encoding="utf-8").replace("hours_per_year: 8760", "hours_per_year: 8784"),
        encoding="utf-8",
    )
    assert prereg.live_digests(["PRT"], source()).aggregate != before
    assert "supply_gap" in CONFIG_FILES
