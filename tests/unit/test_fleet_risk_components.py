"""M1 by component (Session 4B): solar and wind sensitivities, population rules, coverage, binational and pumped-storage units, independent H1 / H2 per technology.

Synthetic fixtures only: nothing here is an empirical result. World "AAA" (country name "Aland") on the global 0.05 degree lattice around lon 10.0 to 11.0,
lat 0.0 to 1.0; F2b-like resource rasters at 0.01 degrees cover the same box; the F4 forcing has the reference member `m0` and three members.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import rasterio

from geofrea.core.constants import ISA_T0_K, RHO0_KG_M3
from geofrea.fleet_risk import atmospheric as AT
from geofrea.fleet_risk import pipeline as P
from geofrea.fleet_risk import sampling as SM
from geofrea.fleet_risk.contracts import (
    TABLE_COMPONENTS,
    TABLE_COVERAGE,
    TABLE_EXCLUDED,
    TABLE_NON_OPERATING,
    ExcludedUnitRow,
    NonOperatingRow,
)
from geofrea.technical_potential.cf_models import CfSettings
from geofrea.technical_potential.power_curve import load_power_curve
from geofrea.technical_potential.weibull_cf import wind_cf_member
from geofrea.technical_potential.wind_profile import resource_at_hub_height

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
CURVE = load_power_curve(REPO / "tests" / "fixtures" / "power_curves" / "synthetic_curve.yaml")
HEIGHTS, PRODUCTS = (100, 150, 200), ("weibull_a", "weibull_k", "air_density")
LAYERS = tuple(f"{p}_{h}m" for p in PRODUCTS for h in HEIGHTS)
HUB_M, GAMMA, ETA = 125.0, -0.004, 0.85
SETTINGS = CfSettings(
    parameters={"eta_loss": ETA, "hub_height_m": HUB_M, "gamma": GAMMA},
    curve=CURVE, class_flag=None, resource_layers=LAYERS, rho0=RHO0_KG_M3, t_star_k=ISA_T0_K, hours_per_day=24.0,
)  # fmt: skip
X0, Y0, PX, N = 10.0, 1.0, 0.01, 100
TRANSFORM = rasterio.Affine(PX, 0.0, X0, 0.0, -PX, Y0)
MEMBERS = {  # member id -> (delta_rsds, dT, delta_wind)
    "v2_gfdl-esm4_r1i1p1f1_ssp126_2041_2070": (0.96, 1.5, 0.95),
    "v2_gfdl-esm4_r1i1p1f1_ssp370_2041_2070": (0.98, 2.0, 0.97),
    "v2_ipsl-cm6a-lr_r1i1p1f1_ssp126_2041_2070": (0.94, 3.0, 0.93),
}


def _unit(uid, tech, lon, lat, cap, **kw):
    base = {
        "gem_unit_id": uid, "plant_name": uid, "tech": tech, "country_iso3": "AAA", "in_m1_scope": True, "status": "operating",
        "hydro_typology": "run_of_river" if tech == "hydro" else None, "capacity_mw": cap, "lat": lat, "lon": lon,
        "location_accuracy": "exact", "subnational_unit": "west", "is_binational": False, "hydro_country_1": None,
        "hydro_country_2": None, "hydro_capacity_1_mw": np.nan, "hydro_capacity_2_mw": np.nan, "license_record": "CC-BY-4.0",
    }  # fmt: skip
    base.update(kw)
    return base


def _grids(seed=11):
    rng = np.random.default_rng(seed)
    base = {
        "weibull_a": rng.uniform(5.0, 11.0, (N, N)),
        "weibull_k": rng.uniform(1.6, 2.8, (N, N)),
        "air_density": rng.uniform(1.0, 1.2, (N, N)),
    }
    return {
        f"{p}_{h}m": base[p]
        * (1.0 + {"weibull_a": 0.08, "weibull_k": 0.03, "air_density": -0.01}[p] * (h - 100) / 50.0)
        for p in PRODUCTS
        for h in HEIGHTS
    }


def _write(path: Path, grid: np.ndarray) -> Path:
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
        dst.write(np.where(np.isfinite(grid), grid, -9999.0).astype("float32"), 1)
    return path


@pytest.fixture(scope="module")
def rasters(tmp_path_factory):
    d = tmp_path_factory.mktemp("res")
    grids = _grids()
    grids["weibull_k_150m"][60, 20] = (
        np.nan
    )  # the pixel under the plant `w2` has no value in one layer
    return {"grids": grids, "paths": {n: _write(d / f"{n}.tif", g) for n, g in grids.items()}}


def centre(row, col):
    return X0 + (col + 0.5) * PX, Y0 - (row + 0.5) * PX


# plant -> pixel (row, col) of the 0.01 degree grid; the 0.05 degree F4 cells differ between plants
PIX = {
    "w1": (10, 10),
    "w2": (60, 20),
    "w3": (30, 30),
    "w4": (-5, 40),
    "w5": (70, 70),
    "s1": (15, 55),
    "s2": (40, 80),
    "s3": (20, 20),
    "s5": (90, 5),
}


def _units():
    rows = []
    for uid, tech, cap, kw in (
        ("s1", "solar", 100.0, {}),
        ("s2", "solar", 50.0, {"subnational_unit": "east"}),
        ("s3", "solar", 30.0, {"location_accuracy": "approximate"}),
        ("s4", "solar", 400.0, {"status": "announced"}),
        ("s5", "solar", 20.0, {}),  # exact, operating, but its F4 cell has no forcing row
        ("s6", "solar", 10.0, {"lat": np.nan, "lon": np.nan}),
        ("w1", "wind", 60.0, {}),
        ("w2", "wind", 40.0, {"subnational_unit": "east"}),  # a layer of its pixel is missing
        ("w3", "wind", 20.0, {"location_accuracy": "approximate"}),
        ("w4", "wind", 25.0, {}),  # outside the resource rasters
        ("w5", "wind", 15.0, {"status": "construction"}),
    ):
        row, col = PIX.get(uid, PIX["s1"])
        lon, lat = centre(row, col)
        rows.append(
            _unit(
                uid,
                tech,
                kw.get("lon", lon),
                kw.get("lat", lat),
                cap,
                **{k: v for k, v in kw.items() if k not in ("lon", "lat")},
            )
        )
        if "lat" in kw:
            rows[-1]["lat"], rows[-1]["lon"] = kw["lat"], kw["lon"]
    rows += [
        _unit("h_pump", "hydro", *centre(5, 5), 200.0, hydro_typology="pumped_storage"),
        _unit("h_bi1", "hydro", *centre(5, 6), 90.0, country_iso3=None, is_binational=True, hydro_country_1="Neverland", hydro_country_2="Aland",
              hydro_capacity_1_mw=90.0, hydro_capacity_2_mw=0.0),
        _unit("h_bi2", "hydro", *centre(5, 7), 576.0, country_iso3=None, is_binational=True, status="pre-construction", hydro_country_1="Neverland",
              hydro_country_2="Aland", hydro_capacity_1_mw=288.0, hydro_capacity_2_mw=288.0),
    ]  # fmt: skip
    rows = [{**r, "lon": r["lon"], "lat": r["lat"]} for r in rows]
    return pd.DataFrame(rows)


def _forcing(units: pd.DataFrame, skip=("s5",), no_wind=None) -> pd.DataFrame:
    rows = []
    sel = units[
        units["tech"].isin(["solar", "wind"])
        & units["lat"].notna()
        & ~units["gem_unit_id"].isin(skip)
    ]
    ids = SM.plant_cell_ids(sel["lat"].to_numpy(), sel["lon"].to_numpy())
    for cid in sorted({int(i) for i in ids if i >= 0}):
        rows.append(
            {"cell_id": cid, "member": "m0", "delta_rsds": 1.0, "dT": 0.0, "delta_wind": 1.0}
        )
        for m, (rs, dt, dw) in MEMBERS.items():
            rows.append(
                {
                    "cell_id": cid,
                    "member": m,
                    "delta_rsds": rs,
                    "dT": dt,
                    "delta_wind": np.nan if (no_wind and m in no_wind) else dw,
                }
            )
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def world(rasters):
    u = _units()
    atm = P.AtmosphereInputs(
        forcing=_forcing(u),
        gamma=GAMMA,
        wind=AT.WindPixelInputs(settings=SETTINGS, resource_paths=rasters["paths"]),
    )
    return {"units": u, "atm": atm}


def _build(tmp, world, **kw):
    args = {
        "units": world["units"],
        "country_name": "Aland",
        "root": tmp,
        "synthetic_gem_label_regions": True,
        "atmosphere": world["atm"],
    }
    args.update(kw)
    return P.build_fleet_risk("AAA", **args)


def _table(tmp, stem):
    return pd.read_parquet(tmp / "AAA" / "fleet_risk" / "data" / f"{stem}_AAA.parquet")


# ---- solar -----------------------------------------------------------------------------------------------------------------------------


def test_solar_sensitivity_is_the_member_over_reference_change_of_m_f5_02_by_hand():
    s = AT.solar_sensitivity(np.array([0.95, 1.0, 1.05]), np.array([2.0, 0.0, 4.0]), -0.004)
    assert np.allclose(
        s, [0.95 * (1 - 0.008) - 1, 0.0, 1.05 * (1 - 0.016) - 1]
    )  # -0.0576, 0, +0.0332
    assert (
        AT.solar_sensitivity(np.array([np.nan]), np.array([1.0]), GAMMA)[0]
        != AT.solar_sensitivity(np.array([np.nan]), np.array([1.0]), GAMMA)[0]
    )
    with pytest.raises(AT.AtmosphericError):
        AT.solar_sensitivity(np.array([-0.1]), np.array([1.0]), GAMMA)
    with pytest.raises(AT.AtmosphericError):
        AT.solar_sensitivity(np.array([1.0]), np.array([300.0]), GAMMA)  # 1 + gamma dT < 0
    with pytest.raises(AT.AtmosphericError):
        AT.solar_sensitivity(np.array([1.0]), np.array([1.0]), float("nan"))


def test_the_solar_component_uses_the_forcing_of_the_cell_of_each_plant(tmp_path, world):
    _build(tmp_path, world)
    m = _table(tmp_path, "fleet_risk_plant_members")
    sol = m[(m["technology"] == "solar") & m["gem_unit_id"].eq("s1")].set_index(["gcm", "ssp"])
    assert len(sol) == 3 and set(m.loc[m["technology"] == "solar", "ghm"]) == {"not_applicable"}
    for mid, (rs, dt, _) in MEMBERS.items():
        gcm, ssp = SM.parse_member(mid)
        assert sol.loc[(gcm, ssp), "s"] == pytest.approx(rs * (1 + GAMMA * dt) - 1, abs=1e-15)
        assert sol.loc[(gcm, ssp), "exposure_capacity_mw"] == pytest.approx(
            100.0 * max(0.0, -(rs * (1 + GAMMA * dt) - 1)), abs=1e-12
        )
    assert (
        m.loc[m["technology"] == "solar", "delta_dis"].isna().all()
        and m.loc[m["technology"] == "solar", "cf_ratio"].isna().all()
    )


def test_members_exclude_m0_and_flags_say_why_a_value_is_missing(world):
    u = world["units"]
    pl = u[u["gem_unit_id"].isin(["s1", "s5"])].assign(
        country="AAA", technology="solar", association="not_applicable"
    )
    pl["cell_id"] = SM.plant_cell_ids(pl["lat"].to_numpy(), pl["lon"].to_numpy())
    m = SM.atmospheric_members(pl, world["atm"].forcing, "solar", gamma=GAMMA)
    assert set(m["gcm"]) == {"gfdl-esm4_r1i1p1f1", "ipsl-cm6a-lr_r1i1p1f1"} and len(m) == 2 * 3
    assert set(m.loc[m["gem_unit_id"] == "s1", "flag"]) == {"ok"}
    assert (
        set(m.loc[m["gem_unit_id"] == "s5", "flag"]) == {SM.FLAG_NO_CELL}
        and m.loc[m["gem_unit_id"] == "s5", "s"].isna().all()
    )
    other = world["atm"].forcing[~world["atm"].forcing["member"].eq("m0")].copy()
    other = other[
        ~((other["cell_id"] == pl.iloc[0]["cell_id"]) & other["member"].str.contains("ssp370"))
    ]  # a row of the cell is absent for one member
    m2 = SM.atmospheric_members(pl[pl["gem_unit_id"] == "s1"], other, "solar", gamma=GAMMA)
    assert (m2["flag"] == SM.FLAG_NO_ROW).sum() == 1 and m2.loc[
        m2["flag"] == SM.FLAG_NO_ROW, "s"
    ].isna().all()
    with pytest.raises(SM.SamplingError):
        SM.parse_member("not_a_member")
    with pytest.raises(SM.SamplingError):
        SM.atmospheric_members(pl, world["atm"].forcing, "solar")  # solar needs gamma
    with pytest.raises(SM.SamplingError):
        SM.atmospheric_members(pl, world["atm"].forcing, "hydro", gamma=GAMMA)


# ---- wind ------------------------------------------------------------------------------------------------------------------------------


def _hand_ratio(grids, row, col, d_t, dw, eta=ETA):
    by = {
        p: {
            float(h): np.array([grids[f"{p}_{h}m"][row, col]], dtype="float32").astype("float64")
            for h in HEIGHTS
        }
        for p in PRODUCTS
    }
    a, k, rho = resource_at_hub_height(by["weibull_a"], by["weibull_k"], by["air_density"], HUB_M)
    f = lambda t, w: wind_cf_member(
        a, k, rho, np.array([t]), np.array([w]), CURVE, eta, RHO0_KG_M3, ISA_T0_K
    )[0]
    return f(d_t, dw) / f(0.0, 1.0)


def test_the_wind_sensitivity_is_the_f5_kernel_at_the_pixel_of_the_plant_over_the_kernel_of_m0(
    tmp_path, world, rasters
):
    _build(tmp_path, world)
    m = _table(tmp_path, "fleet_risk_plant_members")
    w1 = m[m["gem_unit_id"].eq("w1")].set_index(["gcm", "ssp"])
    assert len(w1) == 3
    for mid, (_, dt, dw) in MEMBERS.items():
        row = w1.loc[SM.parse_member(mid)]
        r = _hand_ratio(rasters["grids"], *PIX["w1"], dt, dw)
        assert row["cf_ratio"] == pytest.approx(r, rel=1e-12) and row["s"] == pytest.approx(
            r - 1, abs=1e-12
        )
        assert row["flag"] == "ok" and row["delta_wind"] == dw and row["dt_k"] == dt
        assert abs(row["s"] - (dw - 1)) > 1e-3  # not the proxy `delta_wind - 1`
    assert (
        m.loc[m["technology"] == "wind", "delta_dis"].isna().all()
        and m.loc[m["technology"] == "wind", "delta_rsds"].isna().all()
    )


def test_a_plant_without_a_pixel_value_or_outside_the_rasters_has_no_sensitivity_and_no_proxy(
    tmp_path, world
):
    _build(tmp_path, world)
    m = _table(tmp_path, "fleet_risk_plant_members")
    for uid in ("w2", "w4"):  # w2: a layer is missing at its pixel; w4: outside the raster
        sub = m[m["gem_unit_id"].eq(uid)]
        assert (
            set(sub["flag"]) == {AT.FLAG_NO_PIXEL}
            and sub["s"].isna().all()
            and sub["cf_ratio"].isna().all()
        )
        assert sub["delta_wind"].notna().all()  # the F4 input is kept, only S is missing


def test_eta_loss_cancels_and_a_zero_reference_cf_leaves_the_ratio_missing():
    a = np.array([8.0, 8.0])
    k, rho = np.array([2.0, 2.0]), np.array([1.1, 1.1])
    r1 = AT.wind_cf_ratio(a, k, rho, np.array([2.0, 2.0]), np.array([0.95, 0.95]), SETTINGS)
    other = CfSettings(
        **{**SETTINGS.__dict__, "parameters": {**SETTINGS.parameters, "eta_loss": 0.5}}
    )
    r2 = AT.wind_cf_ratio(a, k, rho, np.array([2.0, 2.0]), np.array([0.95, 0.95]), other)
    assert np.allclose(r1, r2, rtol=1e-13, atol=0)
    dead = AT.wind_cf_ratio(
        np.array([0.05]),
        np.array([2.0]),
        np.array([1.1]),
        np.array([0.0]),
        np.array([1.2]),
        SETTINGS,
    )
    assert np.isnan(dead[0])
    assert np.isnan(
        AT.wind_cf_ratio(a, k, rho, np.array([np.nan, 2.0]), np.array([0.95, np.nan]), SETTINGS)
    ).all()


def test_the_pixel_sampler_agrees_with_the_independent_definition_and_misses_outside_points(
    rasters,
):
    for uid in ("w1", "w3"):
        lon, lat = centre(*PIX[uid])
        got = AT.sample_layers(rasters["paths"], np.array([lon]), np.array([lat]))
        for name, g in rasters["grids"].items():
            assert got[name][0] == float(np.float32(g[PIX[uid]]))
    lon, lat = centre(-5, 40)
    out = AT.sample_layers(rasters["paths"], np.array([lon, X0 - 0.001]), np.array([lat, 0.5]))
    assert all(np.isnan(v).all() for v in out.values())


# ---- the population, the tables and the components ---------------------------------------------------------------------------------------


def test_the_population_is_operating_with_exact_coordinates_and_the_rest_is_counted_apart(
    tmp_path, world
):
    s = _build(tmp_path, world)
    pl = _table(tmp_path, "fleet_risk_plants")
    solar = pl[pl["technology"] == "solar"].set_index("gem_unit_id")
    assert set(solar.index) == {"s1", "s2", "s3", "s5"}  # s4 is announced, s6 has no coordinates
    assert solar["eligibility"].to_dict() == {
        "s1": "eligible",
        "s2": "eligible",
        "s3": "coordinates_not_exact",
        "s5": "no_defined_sensitivity",
    }
    assert solar["association"].eq("not_applicable").all() and solar["hydro_typology"].isna().all()
    wind = pl[pl["technology"] == "wind"].set_index("gem_unit_id")
    assert wind["eligibility"].to_dict() == {
        "w1": "eligible",
        "w2": "no_defined_sensitivity",
        "w3": "coordinates_not_exact",
        "w4": "no_defined_sensitivity",
    }
    cov = _table(tmp_path, TABLE_COVERAGE)
    cs = cov[cov["technology"] == "solar"].set_index("coverage_class")
    assert (cs.loc["eligible", "n"], cs.loc["eligible", "capacity_mw"]) == (2, 150.0)
    assert (
        cs.loc["coordinates_not_exact", "n"],
        cs.loc["coordinates_not_exact", "capacity_mw"],
    ) == (1, 30.0)
    assert (
        cs.loc["no_defined_sensitivity", "capacity_mw"],
        cs.loc["no_coordinates", "n"],
        cs.loc["no_coordinates", "capacity_mw"],
    ) == (20.0, 1, 10.0)
    assert (
        cs["n_total"].eq(5).all() and cs["capacity_total_mw"].eq(210.0).all()
    )  # the announced 400 MW is not in the denominator
    assert np.isclose(cs["share_capacity"].sum(), 1.0) and np.isclose(cs["share_n"].sum(), 1.0)
    cw = cov[cov["technology"] == "wind"].set_index("coverage_class")
    assert (
        cw["n_total"].eq(4).all() and cw["capacity_total_mw"].eq(145.0).all()
    )  # w5 is under construction
    non_op = _table(tmp_path, TABLE_NON_OPERATING)
    assert {"s4", "w5"} <= set(non_op["gem_unit_id"]) and non_op.set_index("gem_unit_id").loc[
        "s4", "capacity_mw"
    ] == 400.0
    assert list(non_op.columns) == list(NonOperatingRow.model_fields)
    sw = {c.technology: c for c in s.components}
    assert (sw["solar"].n_operating, sw["solar"].n_eligible) == (5, 2) and (
        sw["wind"].n_operating,
        sw["wind"].n_eligible,
    ) == (4, 1)


def test_binational_unallocated_and_pumped_storage_are_kept_apart_with_their_original_attributes(
    tmp_path, world
):
    _build(tmp_path, world)
    ex = _table(tmp_path, TABLE_EXCLUDED).set_index("gem_unit_id")
    assert list(_table(tmp_path, TABLE_EXCLUDED).columns) == list(ExcludedUnitRow.model_fields)
    assert (
        ex.loc["h_pump", "exclusion_reason"] == "pumped_storage"
        and ex.loc["h_pump", "capacity_mw"] == 200.0
    )
    for uid, cap in (("h_bi1", 90.0), ("h_bi2", 576.0)):
        assert (
            ex.loc[uid, "exclusion_reason"] == "binational_unallocated"
            and ex.loc[uid, "capacity_mw"] == cap
        )  # the GEM total, never re-allocated
        assert ex.loc[uid, "hydro_country_1"] == "Neverland" and ex.loc[uid, "is_binational"]
    assert (
        ex.loc["h_bi2", "status"] == "pre-construction"
    )  # any status: the table preserves the record
    pl = _table(tmp_path, "fleet_risk_plants")
    assert not pl["gem_unit_id"].isin(["h_pump", "h_bi1", "h_bi2"]).any()  # in no statistic


def test_components_are_independent_one_not_evaluable_does_not_block_the_others(tmp_path, world):
    no_wind = P.AtmosphereInputs(forcing=world["atm"].forcing, gamma=GAMMA, wind=None)
    s = _build(tmp_path, world, atmosphere=no_wind)
    by = {c.technology: c for c in s.components}
    assert (by["solar"].status, by["solar"].reason) == ("evaluable", None)
    assert (by["wind"].status, by["wind"].reason) == (
        "not_evaluable",
        "no_parameter_for_the_component",
    )
    assert (by["hydro"].status, by["hydro"].reason) == (
        "not_evaluable",
        "no_operating_plants",
    )  # only excluded units: nothing to evaluate
    comp = _table(tmp_path, TABLE_COMPONENTS).set_index("technology")
    assert (
        comp.loc["wind", "n_operating"] == 4 and comp.loc["wind", "n_eligible"] == 0
    )  # the data stay
    pl = _table(tmp_path, "fleet_risk_plants")
    assert len(pl[pl["technology"] == "wind"]) == 4
    c = _table(tmp_path, "fleet_risk_country")
    assert set(c["technology"]) == {"solar"}
    solar_only = P.AtmosphereInputs(
        forcing=world["atm"].forcing, gamma=None, wind=world["atm"].wind
    )
    by2 = {c.technology: c for c in _build(tmp_path / "b", world, atmosphere=solar_only).components}
    assert (
        by2["solar"].reason == "no_parameter_for_the_component"
        and by2["wind"].status == "evaluable"
    )


def test_no_table_or_json_value_combines_two_components(tmp_path, world):
    _build(tmp_path, world)
    d = tmp_path / "AAA" / "fleet_risk" / "data"
    for stem in (
        "fleet_risk_regions",
        "fleet_risk_country",
        "fleet_risk_coverage",
        "fleet_risk_components",
    ):
        t = pd.read_parquet(d / f"{stem}_AAA.parquet")
        assert "technology" in t.columns and set(t["technology"]) <= {"hydro", "solar", "wind"}
    c = pd.read_parquet(d / "fleet_risk_country_AAA.parquet")
    assert (
        c.groupby(["technology", "ghm", "gcm", "ssp"]).size().eq(1).all()
    )  # one row per component and member, no total row
    j = json.loads((d / "fleet_risk_hypotheses_AAA.json").read_text())
    assert set(j["components"]) == {"hydro", "solar", "wind"} and not {"h1", "h2"} & set(j)
    assert {j["components"][t]["indicator"] for t in j["components"]} == {
        "sensitivity_proportional_discharge", "sensitivity_rsds_temperature", "sensitivity_cf_ratio_plant_pixel"
    }  # fmt: skip


def test_the_atmospheric_inputs_are_per_plant_cell_and_same_inputs_same_bytes(tmp_path, world):
    for root in (tmp_path / "a", tmp_path / "b"):
        _build(root, world)
    for stem in (
        "plants",
        "plant_members",
        "regions",
        "country",
        "coverage",
        "components",
        "excluded_units",
        "non_operating",
    ):
        fa = pd.read_parquet(
            tmp_path / "a" / "AAA" / "fleet_risk" / "data" / f"fleet_risk_{stem}_AAA.parquet"
        )
        fb = pd.read_parquet(
            tmp_path / "b" / "AAA" / "fleet_risk" / "data" / f"fleet_risk_{stem}_AAA.parquet"
        )
        pd.testing.assert_frame_equal(fa, fb)


def test_a_member_without_a_wind_channel_leaves_wind_missing_for_that_member_only(tmp_path, world):
    no_wind = {"v2_ipsl-cm6a-lr_r1i1p1f1_ssp126_2041_2070"}
    atm = P.AtmosphereInputs(
        forcing=_forcing(world["units"], no_wind=no_wind), gamma=GAMMA, wind=world["atm"].wind
    )
    _build(tmp_path, world, atmosphere=atm)
    m = _table(tmp_path, "fleet_risk_plant_members")
    w1 = m[m["gem_unit_id"].eq("w1")].set_index("gcm")
    assert w1.loc["ipsl-cm6a-lr_r1i1p1f1", "flag"] == SM.FLAG_NO_WIND and np.isnan(
        w1.loc["ipsl-cm6a-lr_r1i1p1f1", "s"]
    )
    assert w1[w1["flag"] == "ok"]["s"].notna().all() and (w1["flag"] == "ok").sum() == 2
    s1 = m[m["gem_unit_id"].eq("s1")]
    assert s1["s"].notna().all()  # solar does not need the wind channel


# ---- H1 and H2 per technology ----------------------------------------------------------------------------------------------------------


def _many(tech: str, n: int, concentrated: bool) -> pd.DataFrame:
    """`n` operating plants of one technology on separate 0.05 degree cells; with `concentrated`, the 20% largest hold most of the capacity."""
    rows = []
    for i in range(n):
        lon, lat = X0 + 0.025 + 0.05 * (i % 10), 0.025 + 0.05 * (i // 10)
        cap = (500.0 if i < int(np.ceil(0.2 * n)) else 10.0) if concentrated else 100.0
        rows.append(
            _unit(
                f"{tech[0]}{i}",
                tech,
                lon,
                lat,
                cap,
                subnational_unit="west" if i % 2 == 0 else "east",
            )
        )
    return pd.DataFrame(rows)


def _solar_world(tmp, units, dr=0.9):
    sel = units[units["tech"] == "solar"]
    ids = SM.plant_cell_ids(sel["lat"].to_numpy(), sel["lon"].to_numpy())
    f = pd.DataFrame(
        [
            {"cell_id": int(c), "member": m, "delta_rsds": dr, "dT": 2.0, "delta_wind": 1.0}
            for c in ids
            for m in [*MEMBERS, "m0"]
        ]
    )
    return P.AtmosphereInputs(forcing=f, gamma=GAMMA)


def test_h2_keeps_the_original_structure_in_each_technology_and_reports_prevalence_without_using_it(
    tmp_path,
):
    rule2 = P.H2Rule(
        top_fraction=0.20, min_plants=20, min_top_share=0.60, min_excess_over_capacity=0.20
    )
    units = _many("solar", 30, concentrated=True)
    atm = _solar_world(tmp_path, units)
    P.build_fleet_risk(
        "AAA",
        units=units,
        country_name="Aland",
        root=tmp_path,
        synthetic_gem_label_regions=True,
        atmosphere=atm,
        h2_rule=rule2,
        technologies=("solar",),
    )
    h2 = json.loads(
        (tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_hypotheses_AAA.json").read_text()
    )["components"]["solar"]["h2"]
    # every plant is robustly negative (S < 0 in all members), the top ceil(0.2 * 30) = 6 plants are the 500 MW ones: they carry 6*500*0.1... by hand below
    s = 0.9 * (1 + GAMMA * 2.0) - 1
    exposure = np.array([500.0] * 6 + [10.0] * 24) * -s
    ts, tc = exposure[:6].sum() / exposure.sum(), 3000.0 / (3000.0 + 240.0)
    assert (
        h2["n_robust_negative"] == 30
        and np.allclose(h2["top_share_exposure"], ts)
        and np.allclose(h2["top_share_capacity"], tc)
    )
    assert (
        ts >= 0.60 and ts - tc < 0.20
    )  # top share holds but it only mirrors the capacity: the excess rule fails, as designed
    assert h2["decision"] == "not_supported" and h2["share_combinations_holding"] == 0.0
    assert h2["n_eligible"] == 30 and h2["prevalence_robust_negative"] == 1.0  # descriptive only

    spread = _many("solar", 30, concentrated=False)  # equal capacity: nothing concentrated
    P.build_fleet_risk(
        "AAA",
        units=spread,
        country_name="Aland",
        root=tmp_path / "x",
        synthetic_gem_label_regions=True,
        atmosphere=_solar_world(tmp_path, spread),
        h2_rule=rule2,
        technologies=("solar",),
    )
    h2x = json.loads(
        (
            tmp_path / "x" / "AAA" / "fleet_risk" / "data" / "fleet_risk_hypotheses_AAA.json"
        ).read_text()
    )["components"]["solar"]["h2"]
    assert h2x["decision"] == "not_supported"


def test_h2_is_not_evaluable_below_twenty_robust_negative_plants_without_lowering_the_threshold(
    tmp_path,
):
    rule2 = P.H2Rule(
        top_fraction=0.20, min_plants=20, min_top_share=0.60, min_excess_over_capacity=0.20
    )
    units = _many("solar", 12, concentrated=True)
    s = P.build_fleet_risk(
        "AAA",
        units=units,
        country_name="Aland",
        root=tmp_path,
        synthetic_gem_label_regions=True,
        atmosphere=_solar_world(tmp_path, units),
        h2_rule=rule2,
        technologies=("solar",),
    )
    sol = s.components[0]
    assert (
        sol.status == "evaluable" and sol.h2_decision == "not_evaluable"
    )  # the component is evaluable, the hypothesis is not
    h2 = json.loads(
        (tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_hypotheses_AAA.json").read_text()
    )["components"]["solar"]["h2"]
    assert h2["reason"] == "too_few_robust_negative_plants" and h2["n_robust_negative"] == 12


def test_h2_population_is_only_the_robust_negative_plants_of_the_component(tmp_path):
    rule2 = P.H2Rule(
        top_fraction=0.20, min_plants=1, min_top_share=0.0, min_excess_over_capacity=-1.0
    )
    units = _many("solar", 20, concentrated=False)
    atm = _solar_world(
        tmp_path, units, dr=1.2
    )  # S > 0 in every member: nobody is robustly negative
    P.build_fleet_risk(
        "AAA",
        units=units,
        country_name="Aland",
        root=tmp_path,
        synthetic_gem_label_regions=True,
        atmosphere=atm,
        h2_rule=rule2,
        technologies=("solar",),
    )
    h2 = json.loads(
        (tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_hypotheses_AAA.json").read_text()
    )["components"]["solar"]["h2"]
    assert (
        h2["n_robust_negative"] == 0
        and h2["decision"] == "not_evaluable"
        and h2["prevalence_robust_negative"] == 0.0
    )


def test_h1_is_evaluated_per_component_from_its_own_regions(tmp_path):
    rule1 = P.H1Rule(min_region_plants=2, min_region_capacity_share=0.05, min_cancellation=0.1)
    units = _many("solar", 20, concentrated=False)
    units["gem_unit_id"] = units["gem_unit_id"] + "x"
    wind_units = _many("wind", 20, concentrated=False)
    both = pd.concat([units, wind_units], ignore_index=True)
    ids = SM.plant_cell_ids(both["lat"].to_numpy(), both["lon"].to_numpy())
    f = pd.DataFrame(
        [
            {"cell_id": int(c), "member": m, "delta_rsds": 0.9, "dT": 2.0, "delta_wind": 0.9}
            for c in sorted(set(ids))
            for m in [*MEMBERS, "m0"]
        ]
    )
    s = P.build_fleet_risk(
        "AAA",
        units=both,
        country_name="Aland",
        root=tmp_path,
        synthetic_gem_label_regions=True,
        atmosphere=P.AtmosphereInputs(forcing=f, gamma=GAMMA),
        h1_rule=rule1,
        technologies=("solar", "wind"),
    )
    by = {c.technology: c for c in s.components}
    assert by["solar"].h1_decision in {"supported", "not_supported"}
    assert (by["wind"].status, by["wind"].reason) == (
        "not_evaluable",
        "no_parameter_for_the_component",
    )
    assert (
        by["wind"].h1_decision == "not_evaluable"
    )  # nothing computed for wind, nothing borrowed from solar
