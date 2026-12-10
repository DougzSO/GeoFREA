"""M1 on a synthetic world: plant filters, cells, association geometry, tables, hand-computed indicators, invariants, reproducibility.

World "AAA" (country name "Aland"): equatorial, 0.5 degree cells at lon 10.25/10.75 x lat 0.25/0.75. Basin W is lon 10.0-10.25, basin E is 10.25-12.0.
Reaches R1 (lon 10.10, W), R2 (10.60, E), R4 (11.50, E) and the pair C (10.2495, W) and D (10.2505, E) that makes a point on lon 10.25 ambiguous.
"""

from __future__ import annotations

import json

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString, box

from geofrea.fleet_risk import pipeline as P
from geofrea.fleet_risk import plants as PL
from geofrea.fleet_risk import sampling as SM
from geofrea.fleet_risk import spatial as SP
from geofrea.fleet_risk.contracts import ALL_TYPES

pytestmark = pytest.mark.unit

LIMIT = 500.0
RADIUS = 2000.0
GHMS, GCMS, SSPS = ("h08", "miroc", "wg"), ("g1", "g2"), ("ssp126", "ssp370", "ssp585")


def _unit(uid, lon, lat, cap, **kw):
    base = {
        "gem_unit_id": uid,
        "plant_name": uid,
        "tech": "hydro",
        "country_iso3": "AAA",
        "in_m1_scope": True,
        "status": "operating",
        "hydro_typology": "run_of_river",
        "capacity_mw": cap,
        "lat": lat,
        "lon": lon,
        "location_accuracy": "exact",
        "subnational_unit": "west",
        "is_binational": False,
        "hydro_country_1": None,
        "hydro_country_2": None,
        "hydro_capacity_1_mw": np.nan,
        "hydro_capacity_2_mw": np.nan,
        "license_record": "CC-BY-4.0",
    }
    base.update(kw)
    return base


@pytest.fixture(scope="module")
def units() -> pd.DataFrame:
    rows = [
        _unit("u1", 10.1009, 0.20, 100, hydro_typology="reservoir"),
        _unit("u2", 10.6009, 0.20, 300, subnational_unit="east"),
        _unit("u3", 10.25, 0.40, 50),  # ambiguous: two basins within the limit
        _unit("u4", 10.12, 0.45, 80, location_accuracy="approximate"),
        _unit("u5", 10.90, 0.90, 70, subnational_unit="east"),  # no reach within the limit
        _unit("u6", 11.5009, 0.20, 40, subnational_unit="east"),  # reliable, outside the grid
        _unit(
            "u7",
            10.1015,
            0.21,
            60,
            is_binational=True,  # GEM assigns the unit to Aland and gives Aland's share: it enters with 60 MW
            hydro_country_1="Neverland",
            hydro_country_2="Aland",
            hydro_capacity_1_mw=100.0,
            hydro_capacity_2_mw=60.0,
        ),
        _unit(
            "u8",
            10.1,
            0.2,
            90,
            country_iso3=None,
            is_binational=True,
            hydro_country_1="Neverland",
            hydro_country_2="Aland",
            hydro_capacity_1_mw=90.0,
            hydro_capacity_2_mw=0.0,
        ),
        _unit("u9", 10.1, 0.2, 10, license_record="unassigned"),
        _unit("u10", np.nan, np.nan, 10),
        _unit("u11", 10.1, 0.2, 10, status="construction"),
        _unit("u14", 10.1, 0.2, 200, hydro_typology="pumped_storage"),
        _unit("u15", 10.1, 0.2, 30, status="announced", hydro_typology="reservoir"),
        _unit("u12", 10.1, 0.2, 10, tech="solar"),
        _unit("u13", 10.1, 0.2, 10, country_iso3="BBB"),
    ]
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def reaches() -> gpd.GeoDataFrame:
    def line(x):
        return LineString([(x, 0.0), (x, 1.0)])

    return gpd.GeoDataFrame(
        {"HYRIV_ID": [1, 2, 4, 5, 6], "MAIN_RIV": [1, 2, 4, 5, 6]},
        geometry=[line(10.10), line(10.60), line(11.50), line(10.2495), line(10.2505)],
        crs=4326,
    )


@pytest.fixture(scope="module")
def basins() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"HYBAS_ID": [1001, 1002]},
        geometry=[box(10.0, 0.0, 10.25, 1.0), box(10.25, 0.0, 12.0, 1.0)],
        crs=4326,
    )


@pytest.fixture(scope="module")
def hydrology() -> pd.DataFrame:
    cells = {  # (lat, lon): delta_dis by rule below
        (0.25, 10.25): "A",
        (0.25, 10.75): "B",
        (0.75, 10.25): "C",
        (0.75, 10.75): "D",
    }
    rows = []
    for ghm in GHMS:
        for gcm in GCMS:
            for ssp in SSPS:
                for (lat, lon), name in cells.items():
                    delta, flag = {"A": (0.8, "ok"), "B": (1.2, "ok"), "D": (1.0, "ok")}.get(
                        name, (np.nan, "no_data")
                    )
                    if name == "C" and ghm == "h08":
                        delta, flag = 1.5, "ok"
                    rows.append(
                        {
                            "country": "AAA",
                            "ghm": ghm,
                            "gcm": gcm,
                            "ssp": ssp,
                            "lat": lat,
                            "lon": lon,
                            "delta_dis": delta,
                            "flag": flag,
                        }
                    )
    return pd.DataFrame(rows)


def _build(tmp_path, units, reaches, basins, hydrology, **kw):
    args = {
        "units": units,
        "country_name": "Aland",
        "hydrology": hydrology,
        "reaches": reaches,
        "basins": basins,
        "max_distance_m": LIMIT,
        "candidate_radius_m": RADIUS,
        "root": tmp_path,
    }
    if "region_polygons" not in kw:
        args["synthetic_gem_label_regions"] = True  # explicit test mode: the worlds below carry GEM labels
    args.update(kw)
    return P.build_fleet_risk("AAA", **args)


# ---- plants ----------------------------------------------------------------------------------------------------------------------------


def test_split_keeps_operating_plants_and_sets_the_rest_apart(units):
    sp = PL.split_units(units, "AAA", "Aland", "hydro")
    assert sorted(sp.plants["gem_unit_id"]) == ["u1", "u2", "u3", "u4", "u5", "u6", "u7"]
    assert sp.plants.set_index("gem_unit_id").loc["u7", "capacity_mw"] == 60.0  # the share of Aland, never the 100 MW of the other country
    info = sp.load
    assert (info.n_candidates, info.n_operating, info.n_loaded) == (13, 8, 7)  # u10 is operating but has no coordinates
    assert (info.dropped_no_coordinates, info.dropped_unassigned_licence) == (1, 1)
    assert np.isclose(info.capacity_operating_mw, 710.0) and np.isclose(info.capacity_no_coordinates_mw, 10.0)
    assert sorted(sp.non_operating["gem_unit_id"]) == ["u11", "u15"]  # status is the only criterion (DEC-122)
    ex = sp.excluded.set_index("gem_unit_id")
    assert ex.loc["u14", "exclusion_reason"] == "pumped_storage" and ex.loc["u14", "capacity_mw"] == 200.0
    assert ex.loc["u8", "exclusion_reason"] == "binational_unallocated" and ex.loc["u8", "capacity_mw"] == 90.0
    assert ex.loc["u8", "hydro_capacity_1_mw"] == 90.0 and ex.loc["u8", "hydro_country_1"] == "Neverland"  # original attributes kept
    assert "u14" not in set(sp.plants["gem_unit_id"]) and "u8" not in set(sp.plants["gem_unit_id"])


def test_missing_columns_stop_the_load(units):
    with pytest.raises(PL.PlantsError):
        PL.split_units(units.drop(columns=["license_record"]), "AAA", "Aland", "hydro")


# ---- cells ------------------------------------------------------------------------------------------------------------------------------


def test_a_plant_takes_the_cell_that_contains_it_and_none_outside_the_grid(units, hydrology):
    pl = PL.split_units(units, "AAA", "Aland", "hydro").plants
    pl = SM.assign_cells(pl, hydrology).set_index("gem_unit_id")
    assert (pl.loc["u1", "cell_lat"], pl.loc["u1", "cell_lon"]) == (0.25, 10.25)
    assert (pl.loc["u2", "cell_lat"], pl.loc["u2", "cell_lon"]) == (0.25, 10.75)
    assert pl.loc["u6", ["cell_lat", "cell_lon"]].isna().all()


def test_flags_decide_the_value_and_missing_is_never_filled(units, hydrology):
    pl = PL.split_units(units, "AAA", "Aland", "hydro").plants
    pl["association"] = "reliable"
    m = SM.plant_members(SM.assign_cells(pl, hydrology), hydrology)
    assert len(m) == 7 * 18
    assert set(m.loc[m["gem_unit_id"].eq("u6"), "flag"]) == {SM.FLAG_NO_CELL}
    assert m.loc[m["gem_unit_id"].eq("u6"), "delta_dis"].isna().all()
    u3 = m[m["gem_unit_id"].eq("u3")]  # lat 0.4 lon 10.25: cell A
    assert np.allclose(u3["delta_dis"], 0.8)


# ---- geometry ---------------------------------------------------------------------------------------------------------------------------


def test_association_inputs_count_basins_within_the_limit(units, reaches, basins):
    pl = PL.split_units(units, "AAA", "Aland", "hydro").plants
    sp = SP.association_inputs(
        pl, reaches, basins, max_distance_m=LIMIT, candidate_radius_m=RADIUS
    ).set_index("gem_unit_id")
    assert sp.loc["u1", "n_basins_within_limit"] == 1 and sp.loc["u1", "dist_nearest_m"] < 150
    assert sp.loc["u3", "n_basins_within_limit"] == 2  # reaches C and D, basins W and E
    assert sp.loc["u5", "n_basins_within_limit"] == 0 and sp.loc["u5", "dist_nearest_m"] > LIMIT
    assert sp.loc["u4", "n_basins_candidate"] == 1
    none = SP.association_inputs(pl, reaches, basins, max_distance_m=LIMIT, candidate_radius_m=None)
    assert none["n_basins_candidate"].isna().all()  # no tolerance, no candidate area
    with pytest.raises(SP.SpatialError):
        SP.association_inputs(pl, reaches, basins, max_distance_m=0, candidate_radius_m=None)


# ---- tables and indicators ----------------------------------------------------------------------------------------------------------


def test_classes_and_coverage(tmp_path, units, reaches, basins, hydrology):
    s = _build(tmp_path, units, reaches, basins, hydrology)
    pl = pd.read_parquet(tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_plants_AAA.parquet")
    pl = pl[pl["technology"].eq("hydro")].set_index("gem_unit_id")
    assert pl["association"].to_dict() == {
        "u1": "reliable",
        "u2": "reliable",
        "u3": "unassociated",
        "u4": "approximate",
        "u5": "unassociated",
        "u6": "reliable",
        "u7": "reliable",
    }
    assert pl["eligibility"].to_dict() == {
        "u1": "eligible",
        "u2": "eligible",
        "u3": "association_unassociated",
        "u4": "association_approximate",
        "u5": "association_unassociated",
        "u6": "no_defined_sensitivity",  # reliable association, but outside the grid of the hydrology table: no S
        "u7": "eligible",
    }
    cov = pd.read_parquet(tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_coverage_AAA.parquet")
    cov = cov[cov["technology"].eq("hydro")].set_index("coverage_class")
    assert cov.loc["eligible", "n"] == 3 and cov.loc["eligible", "capacity_mw"] == 460.0
    assert cov.loc["association_approximate", "capacity_mw"] == 80.0 and cov.loc["association_unassociated", "capacity_mw"] == 120.0
    assert cov.loc["no_defined_sensitivity", "capacity_mw"] == 40.0
    assert (cov.loc["no_coordinates", "n"], cov.loc["no_coordinates", "capacity_mw"]) == (1, 10.0)  # u10, operating, no coordinates
    assert cov.loc["no_registered_association_limit", "n"] == 0  # empty classes are shown
    assert np.isclose(cov["share_capacity"].sum(), 1.0) and np.isclose(cov["share_n"].sum(), 1.0)
    assert cov["capacity_total_mw"].eq(710.0).all() and cov["n_total"].eq(8).all()  # binational, pumped storage and non-operating units are not in it
    hydro = {c.technology: c for c in s.components}["hydro"]
    assert (hydro.n_operating, hydro.n_eligible) == (8, 3) and np.isclose(hydro.capacity_eligible_share, 460 / 710)
    assert (hydro.h1_decision, hydro.h2_decision) == ("not_evaluated", "not_evaluated")  # no rule, no decision


def test_country_and_region_indicators_by_hand(tmp_path, units, reaches, basins, hydrology):
    _build(tmp_path, units, reaches, basins, hydrology)
    d = tmp_path / "AAA" / "fleet_risk" / "data"
    c = pd.read_parquet(d / "fleet_risk_country_AAA.parquet")
    assert len(c) == 18 and c["n_plants"].eq(3).all()  # u6 has no cell
    # reliable plants with S: u1 (100, -0.2, west), u7 (60, -0.2, west), u2 (300, +0.2, east)
    assert np.allclose(c["s_country"], 28 / 460) and np.allclose(c["exposure_capacity_mw"], 32.0)
    assert np.allclose(c["capacity_negative_mw"], 160.0) and c["n_regions"].eq(2).all()
    assert np.allclose(c["cancellation_index"], 1 - 28 / 92)
    r = pd.read_parquet(d / "fleet_risk_regions_AAA.parquet")
    west = r[(r["region"] == "west") & (r["hydro_typology"] == ALL_TYPES)]
    assert (
        np.allclose(west["s_region"], -0.2)
        and np.allclose(west["exposure_capacity_mw"], 32.0)
        and west["n_plants"].eq(2).all()
    )
    east = r[(r["region"] == "east") & (r["hydro_typology"] == ALL_TYPES)]
    assert np.allclose(east["s_region"], 0.2) and np.allclose(east["exposure_capacity_mw"], 0.0)


def test_typologies_are_reported_apart_and_add_up_to_all(
    tmp_path, units, reaches, basins, hydrology
):
    _build(tmp_path, units, reaches, basins, hydrology)
    r = pd.read_parquet(tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_regions_AAA.parquet")
    assert {"reservoir", "run_of_river", ALL_TYPES} <= set(r["hydro_typology"])
    key = ["region", "ghm", "gcm", "ssp"]
    parts = (
        r[r["hydro_typology"] != ALL_TYPES]
        .groupby(key)[["n_plants", "capacity_mw", "exposure_capacity_mw"]]
        .sum()
    )
    whole = r[r["hydro_typology"] == ALL_TYPES].set_index(key)[
        ["n_plants", "capacity_mw", "exposure_capacity_mw"]
    ]
    pd.testing.assert_frame_equal(parts.sort_index(), whole.sort_index())


def test_approximate_plants_give_an_interval_not_a_point(
    tmp_path, units, reaches, basins, hydrology
):
    _build(tmp_path, units, reaches, basins, hydrology)
    iv = pd.read_parquet(
        tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_approximate_AAA.parquet"
    )
    assert len(iv) == 18 and iv["capacity_mw"].eq(80.0).all()
    h08 = iv[iv["ghm"] == "h08"]  # basin W holds cells A (S=-0.2) and C (S=+0.5 under h08 only)
    assert np.allclose(h08["exposure_low_capacity_mw"], 0.0) and np.allclose(
        h08["exposure_high_capacity_mw"], 16.0
    )
    other = iv[iv["ghm"] != "h08"]  # only cell A is valid: a degenerate interval
    assert np.allclose(other["exposure_low_capacity_mw"], 16.0) and np.allclose(
        other["exposure_high_capacity_mw"], 16.0
    )
    m = pd.read_parquet(tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_regions_AAA.parquet")
    assert m["capacity_mw"].max() <= 460.0  # the approximate plant is in no main table


def test_invariants_and_no_generation_columns(tmp_path, units, reaches, basins, hydrology):
    _build(tmp_path, units, reaches, basins, hydrology)
    d = tmp_path / "AAA" / "fleet_risk" / "data"
    m = pd.read_parquet(d / "fleet_risk_plant_members_AAA.parquet")
    pl = pd.read_parquet(d / "fleet_risk_plants_AAA.parquet").set_index("gem_unit_id")
    ok = m.dropna(subset=["s"])
    assert (ok["exposure_capacity_mw"] >= 0).all() and (ok["s"] >= -1).all()
    assert (
        ok["exposure_capacity_mw"] <= ok["gem_unit_id"].map(pl["capacity_mw"]) + 1e-9
    ).all()  # exposure never exceeds the capacity
    assert np.allclose(ok["s"], ok["delta_dis"] - 1)
    assert m.loc[m["delta_dis"].isna(), "s"].isna().all()
    for f in d.glob("*.parquet"):
        cols = " ".join(pd.read_parquet(f).columns).lower()
        assert "mwh" not in cols and "generation" not in cols and "energy" not in cols


def test_same_inputs_same_bytes(tmp_path, units, reaches, basins, hydrology):
    a, b = tmp_path / "a", tmp_path / "b"
    for root in (a, b):
        _build(root, units, reaches, basins, hydrology)
    for name in ("country", "regions", "plant_members", "plants", "coverage", "approximate"):
        fa = pd.read_parquet(a / "AAA" / "fleet_risk" / "data" / f"fleet_risk_{name}_AAA.parquet")
        fb = pd.read_parquet(b / "AAA" / "fleet_risk" / "data" / f"fleet_risk_{name}_AAA.parquet")
        pd.testing.assert_frame_equal(fa, fb)


def test_without_hydro_plants_the_hydro_component_is_not_evaluable_and_nothing_stops(tmp_path, units, reaches, basins, hydrology):
    s = _build(tmp_path, units[units["tech"] != "hydro"], reaches, basins, hydrology)
    by = {c.technology: c for c in s.components}
    assert (by["hydro"].status, by["hydro"].reason) == ("not_evaluable", "no_operating_plants")
    assert (by["solar"].status, by["solar"].reason) == ("not_evaluable", "no_atmospheric_forcing")  # no forcing was given


def test_hypotheses_json_records_the_statistics_without_a_rule(
    tmp_path, units, reaches, basins, hydrology
):
    _build(tmp_path, units, reaches, basins, hydrology)
    j = json.loads(
        (tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_hypotheses_AAA.json").read_text()
    )
    hy = j["components"]["hydro"]
    assert hy["h1"]["decision"] == "not_evaluated" and hy["max_distance_m"] == LIMIT and hy["status"] == "evaluable"
    assert hy["units_load"]["n_loaded"] == 7 and hy["indicator"] == "sensitivity_proportional_discharge"
    assert j["schema_version"] == "2.0" and set(j["components"]) == {"hydro", "solar", "wind"}


# ---- the phase entry point: real files on disk, registered configuration -----------------------------------------------------------------


@pytest.fixture
def disk_world(tmp_path, units, reaches, basins, hydrology, monkeypatch):
    """The synthetic world written as the files the phase reads (shapefile, zipped basins, Parquet tables) under a raw root and an outputs root."""
    import zipfile

    from geofrea.fleet_risk import inputs as IN
    from geofrea.hydrology_forcing.pipeline import table_path

    raw, out = tmp_path / "raw", tmp_path / "out"
    rp = IN.reaches_path("AAA", raw, "xx")
    rp.parent.mkdir(parents=True)
    reaches.to_file(rp)
    zdir = raw / "hydrosheds" / "_global" / "HydroBASINS_v1_standard"
    zdir.mkdir(parents=True)
    shp_dir = tmp_path / "bas"
    shp_dir.mkdir()
    basins.to_file(shp_dir / "hybas_xx_lev12_v1c.shp")
    with zipfile.ZipFile(zdir / "hybas_xx_lev01-12_v1c.zip", "w") as z:
        for f in shp_dir.iterdir():
            z.write(f, f.name)
    gdir = raw / "gadm" / "AAA" / "gadm41_AAA_shp"
    gdir.mkdir(parents=True)
    gpd.GeoDataFrame({"GID_0": ["AAA"]}, geometry=[box(10.0, 0.0, 12.0, 1.0)], crs=4326).to_file(
        gdir / "gadm41_AAA_0.shp"
    )
    gpd.GeoDataFrame(
        {"GID_1": ["AAA.1_1", "AAA.2_1"], "NAME_1": ["West", "East"]},
        geometry=[box(10.0, 0.0, 10.25, 1.0), box(10.25, 0.0, 12.0, 1.0)],
        crs=4326,
    ).to_file(gdir / "gadm41_AAA_1.shp")
    cdir = raw / IN.CANONICAL_DIR
    cdir.mkdir(parents=True)
    units.to_parquet(cdir / "gem_canonical_units.parquet")
    tp = table_path("AAA", out)
    tp.parent.mkdir(parents=True)
    hydrology.to_parquet(tp)
    return raw, out


def _level0_sha(raw) -> str:
    from geofrea.fleet_risk.regions import _sha256

    return _sha256(raw / "gadm" / "AAA" / "gadm41_AAA_shp" / "gadm41_AAA_0.shp")


def test_run_country_reads_the_files_and_applies_the_registered_configuration(disk_world):
    from geofrea.fleet_risk import inputs as IN
    from geofrea.fleet_risk.config import FleetRiskConfig

    raw, out = disk_world
    cfg = FleetRiskConfig(
        max_distance_m={"AAA": LIMIT},
        candidate_radius_m={"AAA": RADIUS},
        hydrosheds_region={"AAA": "xx"},
        region_gadm_level=1,
    )
    s = IN.run_country(
        "AAA", cfg=cfg, country_name="Aland", root=out, raw=raw, gadm_level0_sha256=_level0_sha(raw)
    )
    hydro = {c.technology: c for c in s.components}["hydro"]
    assert (hydro.n_operating, hydro.n_eligible) == (8, 3)
    plants = pd.read_parquet(out / "AAA" / "fleet_risk" / "data" / "fleet_risk_plants_AAA.parquet")
    plants = plants[plants["technology"].eq("hydro")]
    assert plants["association"].value_counts().to_dict() == {"reliable": 4, "unassociated": 2, "approximate": 1}
    byid = plants.set_index("gem_unit_id")
    assert byid.loc["u1", "region"] == "West" and byid.loc["u1", "region_gem"] == "west"
    assert byid.loc["u2", "region"] == "East" and byid.loc["u2", "region_gem"] == "east"
    assert byid.loc["u3", "region_status"] == "ambiguous" and pd.isna(byid.loc["u3", "region"])
    assert (hydro.h1_decision, hydro.h2_decision) == ("not_evaluated", "not_evaluated")


def test_a_country_without_a_registered_limit_has_a_not_evaluable_hydro_component_and_keeps_its_data(disk_world):
    from geofrea.fleet_risk import inputs as IN
    from geofrea.fleet_risk.config import FleetRiskConfig

    raw, out = disk_world
    s = IN.run_country(
        "AAA", cfg=FleetRiskConfig(region_gadm_level=1), country_name="Aland", root=out, raw=raw, gadm_level0_sha256=_level0_sha(raw)
    )
    hydro = {c.technology: c for c in s.components}["hydro"]
    assert (hydro.status, hydro.reason, hydro.n_eligible) == ("not_evaluable", "no_registered_association_limit", 0)
    d = out / "AAA" / "fleet_risk" / "data"
    pl = pd.read_parquet(d / "fleet_risk_plants_AAA.parquet")
    pl = pl[pl["technology"].eq("hydro")]
    assert len(pl) == 7 and set(pl["association"]) == {"not_assessed"} and not pl["eligible"].any()  # the plants stay in the table
    assert pd.read_parquet(d / "fleet_risk_country_AAA.parquet").query("technology == 'hydro'").empty


def test_a_registered_rule_gives_a_decision_and_the_default_registers_nothing(disk_world):
    from geofrea.fleet_risk import inputs as IN
    from geofrea.fleet_risk.config import FleetRiskConfig, FleetRiskH1, FleetRiskH2

    assert (
        FleetRiskConfig().h1 is None
        and FleetRiskConfig().h2 is None
        and FleetRiskConfig().max_distance_m == {}
    )
    raw, out = disk_world
    cfg = FleetRiskConfig(
        max_distance_m={"AAA": LIMIT},
        hydrosheds_region={"AAA": "xx"},
        region_gadm_level=1,
        h1=FleetRiskH1(
            min_region_plants=1,
            min_region_capacity_share=0.01,
            min_cancellation=0.1,
        ),
        h2=FleetRiskH2(
            top_fraction=0.5, min_plants=1, min_top_share=0.5, min_excess_over_capacity=0.0
        ),
    )
    s = IN.run_country(
        "AAA", cfg=cfg, country_name="Aland", root=out, raw=raw, gadm_level0_sha256=_level0_sha(raw)
    )
    hydro = {c.technology: c for c in s.components}["hydro"]
    assert hydro.h1_decision in {"supported", "not_supported"} and hydro.h2_decision in {"supported", "not_supported", "not_evaluable"}


def test_the_registered_file_holds_the_approved_values_and_missing_means_empty(tmp_path):
    from geofrea.fleet_risk.config import FleetRiskConfig, load_config

    cfg = load_config(
        __import__("pathlib").Path(__file__).resolve().parents[2] / "config" / "fleet_risk.yaml"
    )
    assert cfg.max_distance_m == {"BRA": 1202}  # PRT and IND stay exploratory: no limit, no run
    assert cfg.candidate_radius_m == {}
    assert cfg.hydrosheds_region == {"BRA": "sa", "IND": "as", "PRT": "eu"}
    assert cfg.h1.model_dump() == {
        "min_region_plants": 5,
        "min_region_capacity_share": 0.05,
        "min_cancellation": 0.20,
    }
    assert cfg.h2.model_dump() == {
        "top_fraction": 0.20,
        "min_plants": 20,
        "min_top_share": 0.60,
        "min_excess_over_capacity": 0.20,
    }
    assert load_config(tmp_path / "absent.yaml") == FleetRiskConfig()
    f = tmp_path / "c.yaml"
    f.write_text("max_distance_m: {BRA: 1200.0}\nunknown_key: 1\n", encoding="utf-8")
    with pytest.raises(Exception, match="unknown_key|extra"):
        load_config(f)  # a misspelt key is an error, not a silent default


def test_run_country_refuses_a_missing_region_level_or_an_unverifiable_gadm_set(disk_world):
    from geofrea.fleet_risk import inputs as IN
    from geofrea.fleet_risk.config import FleetRiskConfig
    from geofrea.fleet_risk.regions import RegionSourceError

    raw, out = disk_world
    base = {"max_distance_m": {"AAA": LIMIT}, "hydrosheds_region": {"AAA": "xx"}}
    with pytest.raises(P.FleetRiskError, match="region_gadm_level"):
        IN.run_country(
            "AAA", cfg=FleetRiskConfig(**base), country_name="Aland", root=out, raw=raw
        )
    cfg = FleetRiskConfig(**base, region_gadm_level=1)
    with pytest.raises(RegionSourceError, match="no recorded gadm_level0_sha256"):
        IN.run_country("AAA", cfg=cfg, country_name="Aland", root=out, raw=raw)
    with pytest.raises(RegionSourceError, match="has sha256"):
        IN.run_country(
            "AAA", cfg=cfg, country_name="Aland", root=out, raw=raw, gadm_level0_sha256="0" * 64
        )


def test_the_gem_label_is_kept_and_a_point_outside_every_polygon_is_not_guessed():
    from geofrea.fleet_risk.regions import assign_regions

    poly = gpd.GeoDataFrame(
        {"region_gid": ["a", "b"], "region": ["North", "South"]},
        geometry=[box(0, 1, 2, 2), box(0, 0, 2, 1)],
        crs=4326,
    )
    pl = pd.DataFrame(
        {
            "region": ["gem-x", "gem-y", "gem-z", "gem-w"],
            "lat": [1.5, 0.5, 5.0, 1.0],  # inside North, inside South, outside, on the shared boundary
            "lon": [1.0, 1.0, 1.0, 1.0],
            "location_accuracy": ["exact", "exact", "exact", "exact"],
        }
    )
    out = assign_regions(pl, poly)
    assert out["region"].tolist()[:2] == ["North", "South"] and pd.isna(out.loc[2, "region"])
    assert out["region_status"].tolist() == ["assigned", "assigned", "unassigned", "ambiguous"]
    assert out["region_gem"].tolist() == ["gem-x", "gem-y", "gem-z", "gem-w"]
    twin = gpd.GeoDataFrame(  # one name drawn in two polygons that touch: the point on their boundary is in that region
        {"region_gid": ["x1", "x2"], "region": ["Same", "Same"]},
        geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1)],
        crs=4326,
    )
    on_edge = pd.DataFrame(
        {"region": ["g"], "lat": [0.5], "lon": [1.0], "location_accuracy": ["exact"]}
    )
    got = assign_regions(on_edge, twin)
    assert got.loc[0, "region"] == "Same" and got.loc[0, "region_status"] == "assigned"
    approx = pl.assign(location_accuracy="approximate")
    assert (assign_regions(approx, poly)["region_status"] == "unassigned").all()


def test_h1_leaves_out_the_plants_without_a_region_and_reports_how_much():
    n = 12
    rel = pd.DataFrame(
        {
            "gem_unit_id": [f"p{i}" for i in range(n + 2)],
            "capacity_mw": [100.0] * (n + 2),
            "region": ["A"] * (n // 2) + ["B"] * (n // 2) + [None, None],
            "association": ["reliable"] * (n + 2),
            "eligible": [True] * (n + 2),
        }
    )
    key = list(P.KEY)
    combos = pd.DataFrame([dict(zip(key, ("g", "c", f"s{k}"), strict=True)) for k in range(3)])
    mv = combos.merge(rel[["gem_unit_id"]], how="cross")
    mv["s"] = np.where(mv["gem_unit_id"].isin([f"p{i}" for i in range(n // 2)]), -0.3, 0.2)
    rule = P.H1Rule(3, 0.1, 0.1)
    out = P.hypotheses(rel, mv, rule, None)["h1"]
    assert out["n_eligible_without_region"] == 2
    assert np.isclose(out["capacity_share_without_region"], 2 / 14)
    assert out["eligible_regions"] is not None and out["decision"] in {"supported", "not_supported"}


def test_h1_is_not_evaluable_with_fewer_than_two_eligible_regions():
    from geofrea.fleet_risk import hypotheses as HY

    p, s = np.full(12, 100.0), np.full((3, 12), -0.2)
    out = HY.evaluate_h1(p, s, np.array(["only"] * 12), HY.H1Rule(3, 0.1, 0.1))
    assert out["decision"] == "not_evaluable" and out["classification"] == "not_evaluable"


# ---- region source: GADM is required, the GEM label is an explicit test mode (DEC-117) ----------------------------------------------------


def test_build_without_polygons_and_without_the_test_mode_is_refused(tmp_path, units, reaches, basins, hydrology):
    with pytest.raises(P.FleetRiskError, match="no GADM region polygons"):
        _build(tmp_path, units, reaches, basins, hydrology, synthetic_gem_label_regions=False)
    assert not (tmp_path / "AAA").exists()  # nothing written


def test_the_gem_test_mode_and_polygons_cannot_be_combined(tmp_path, units, reaches, basins, hydrology):
    poly = gpd.GeoDataFrame({"region_gid": ["A.1_1"], "region": ["West"]}, geometry=[box(-1, -1, 1, 1)], crs=4326)
    with pytest.raises(P.FleetRiskError, match="mutually exclusive"):
        _build(tmp_path, units, reaches, basins, hydrology, region_polygons=poly, synthetic_gem_label_regions=True)


def test_the_test_mode_is_marked_in_the_table_and_the_schema_version_is_declared(tmp_path, units, reaches, basins, hydrology):
    from geofrea.core.tables import read_schema_version
    from geofrea.fleet_risk.contracts import SCHEMA_VERSION

    _build(tmp_path, units, reaches, basins, hydrology)
    path = tmp_path / "AAA" / "fleet_risk" / "data" / "fleet_risk_plants_AAA.parquet"
    assert set(pd.read_parquet(path)["region_status"]) == {"gem_label"}
    assert read_schema_version(path) == SCHEMA_VERSION == "2.0"


def test_run_country_never_uses_the_gem_test_mode():
    import inspect

    from geofrea.fleet_risk import inputs as IN

    assert "synthetic_gem_label_regions" not in inspect.getsource(IN)
