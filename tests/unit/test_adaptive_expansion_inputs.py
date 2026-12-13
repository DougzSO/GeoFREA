"""M3 adapters on synthetic files laid out as F5, F6, M1 and M2 write them (no real data, nothing is downloaded)."""

from __future__ import annotations

import json

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from geofrea.adaptive_expansion import inputs as ai
from geofrea.adaptive_expansion import pipeline as pl
from geofrea.adaptive_expansion.config import AdaptiveExpansionConfig
from geofrea.core import paths as core_paths
from geofrea.core.scale import scaled_name
from geofrea.fleet_risk import contracts as m1c
from geofrea.fleet_risk.pipeline import data_dir as m1_dir
from geofrea.land_eligibility.cells import cell_id, cell_row_col
from geofrea.supply_gap import contracts as m2c
from geofrea.supply_gap.config import SupplyGapConfig
from geofrea.supply_gap.pipeline import data_dir as m2_dir
from tests.unit.test_adaptive_expansion_pipeline import M0, M1, M2, _m2

ISO = "ZZZ"
POINTS = {  # name -> (lat, lon); A is lon 10.0-10.2, B is lon 10.2-10.5
    "a1": (0.025, 10.025),
    "a2": (0.075, 10.025),
    "b1": (0.025, 10.325),
    "b2": (0.075, 10.325),
}
CELLS = {
    k: int(cell_id(*cell_row_col(np.array(lat), np.array(lon)))) for k, (lat, lon) in POINTS.items()
}
# (technology, cell name, energy, lcoe)
BASE = [
    ("solar", "a1", 100.0, 50.0),
    ("solar", "a2", 100.0, 20.0),
    ("solar", "b1", 100.0, 10.0),
    ("wind", "a1", 100.0, 30.0),
    ("wind", "b2", 100.0, 40.0),
]


def _polygons() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"region": ["Alpha", "Beta"], "region_gid": ["A", "B"]},
        geometry=[box(10.0, 0.0, 10.2, 1.0), box(10.2, 0.0, 10.5, 1.0)],
        crs=4326,
    )


def _write(root):
    pot = core_paths.output_dir(ISO, "technical_potential", "data", outputs=root)
    lco = core_paths.output_dir(ISO, "lcoe_modeling", "data", outputs=root)
    for d in (pot, lco, m1_dir(ISO, root), m2_dir(ISO, root)):
        d.mkdir(parents=True, exist_ok=True)
    for tech in ("solar", "wind"):
        rows = [(CELLS[c], e, lc) for t, c, e, lc in BASE if t == tech]
        for land in ("central", "restrictive", "permissive"):
            p, summ = [], []
            for member, es, ls in ((M0, 1.0, 1.0), (M1, 0.9, 1.0), (M2, 1.0, 1.2)):
                for cid, e, lc in rows:
                    p.append(
                        {
                            "cell_id": cid,
                            "member": member,
                            "P_MW": e / 8,
                            "CF": 0.2,
                            "E_MWh": e * es,
                        }
                    )
                    summ.append(
                        {
                            "cell_id": cid,
                            "member": member,
                            "lcoe_nominal": lc * ls,
                            "lcoe_envelope_low": lc * ls * 0.9,
                            "lcoe_envelope_high": lc * ls * 1.1,
                        }
                    )
            pd.DataFrame(p).to_parquet(
                pot / scaled_name("technical_potential", f"potential_{tech}__{land}.parquet")
            )
            df = pd.DataFrame(summ)
            if land == "central":
                df.to_parquet(lco / scaled_name("lcoe_modeling", f"lcoe_summary_{tech}.parquet"))
            else:
                df[["cell_id", "member", "lcoe_nominal"]].to_parquet(
                    lco / scaled_name("lcoe_modeling", f"lcoe_nominal_{tech}__{land}.parquet")
                )
    cols = [
        "country",
        "technology",
        "gem_unit_id",
        "status",
        "capacity_mw",
        "lat",
        "lon",
        "location_accuracy",
    ]
    plants = pd.DataFrame(
        [[ISO, "solar", "U1", "operating", 5.0, *POINTS["a1"], "exact"]], columns=cols
    )
    nonop = pd.DataFrame(
        [[ISO, "wind", "U2", "construction", 7.0, np.nan, np.nan, "unknown"]], columns=cols
    )
    plants.to_parquet(m1_dir(ISO, root) / f"{m1c.TABLE_PLANTS}_{ISO}.parquet")
    nonop.to_parquet(m1_dir(ISO, root) / f"{m1c.TABLE_NON_OPERATING}_{ISO}.parquet")
    (m1_dir(ISO, root) / f"fleet_risk_hypotheses_{ISO}.json").write_text(
        json.dumps({"components": {"hydro": {"h2": {"prevalence_robust_negative": 0.25}}}}),
        encoding="utf-8",
    )
    mem, reg = _m2()
    mem.to_parquet(m2_dir(ISO, root) / f"{m2c.TABLE_MEMBERS}_{ISO}.parquet")
    reg.to_parquet(m2_dir(ISO, root) / f"{m2c.TABLE_REGIONS}_{ISO}.parquet")
    cov = pd.DataFrame(
        [
            {
                "technology": "solar",
                "scenario": "F0",
                "coverage_class": "included",
                "n": 1,
                "capacity_mw": 5.0,
            },
            {
                "technology": "solar",
                "scenario": "F0",
                "coverage_class": "no_cell",
                "n": 2,
                "capacity_mw": 9.0,
            },
        ]
    )
    cov.to_parquet(m2_dir(ISO, root) / f"{m2c.TABLE_COVERAGE}_{ISO}.parquet")


def _supply_cfg() -> SupplyGapConfig:
    return SupplyGapConfig(
        scenario_statuses={
            "F0": ["operating"],
            "F1": ["operating", "construction"],
            "F2": ["operating", "construction", "pre-construction"],
            "F3": ["operating", "construction", "pre-construction", "announced"],
        }
    )


def _cfg() -> AdaptiveExpansionConfig:
    return AdaptiveExpansionConfig(
        rules=["B0", "I"],
        pooling_modes=["P0", "P1"],
        fleet_scenarios=["F0"],
        cost_scenarios=["S00", "S15", "S16"],
        land_scenarios=["central", "restrictive", "permissive"],
        expected_members=2,
    )


@pytest.fixture()
def run(tmp_path):
    _write(tmp_path)
    res = ai.run_country(
        ISO, cfg=_cfg(), supply_cfg=_supply_cfg(), polygons=_polygons(), root=tmp_path
    )
    d = pl.data_dir(ISO, tmp_path)
    return res, d, {p.stem.rsplit("_", 1)[0]: pd.read_parquet(p) for p in d.glob("m3_*.parquet")}


def test_the_adapter_reads_f5_f6_m1_m2_and_writes_every_table(run):
    res, d, t = run
    assert res.n_members == 2 and res.n_atoms_input == 5 * 3 * 3
    for stem in (
        "m3_members",
        "m3_portfolio_atoms",
        "m3_regions",
        "m3_rho",
        "m3_transfers",
        "m3_h4",
        "m3_h5",
        "m3_coverage_fleet",
        "m3_regional_potential",
        "m3_supply_curve",
        "m3_cell_support",
        "m3_overlap",
        "m3_h3_coverage",
    ):
        assert stem in t, stem
    assert (d / f"m3_provenance_{ISO}.json").is_file()


def test_cells_get_region_by_centre_and_native_support(run):
    _, _, t = run
    cs = t["m3_cell_support"].set_index("cell_id")
    assert cs.loc[CELLS["a1"], "region_gid"] == "A" and cs.loc[CELLS["b2"], "region_gid"] == "B"
    assert set(cs.assignment) == {"assigned"} and set(cs.status) == {"native_support"}
    assert cs.loc[CELLS["a1"], "support_id"].startswith("n")
    # the bilinear weights of a cell sum to one
    for w in cs.weights:
        assert sum(float(x) for x in w.split("-")) == pytest.approx(1.0, abs=1e-5)


def test_cost_scenarios_follow_f6_the_envelope_only_for_the_central_land(run):
    _, _, t = run
    m = t["m3_members"]
    cen = m[
        (m.land_scenario == "central") & (m.member == M2) & (m.pooling == "P1") & (m.rule == "B0")
    ]
    assert set(cen.cost_scenario) == {"S00", "S15", "S16"}
    c = cen.set_index("cost_scenario").total_cost_usd_yr
    assert c["S15"] < c["S00"] < c["S16"]
    other = m[m.land_scenario != "central"]
    assert set(other.cost_scenario) == {
        "S00"
    }  # F6 writes no envelope for the restrictive and permissive scenarios


def test_fleet_overlap_and_coverage_come_from_the_m1_and_m2_tables(run):
    _, _, t = run
    ov = t["m3_overlap"]
    assert len(ov) == 1 and int(ov.cell_id.iloc[0]) == CELLS["a1"] and ov.n_units.iloc[0] == 1
    at = t["m3_portfolio_atoms"]
    solar_a1 = at[at.technology.eq("solar") & at.cell_id.eq(CELLS["a1"])]
    if len(solar_a1):
        assert set(solar_a1.overlap_state) == {"overlap_identified"}
    others = at[~(at.technology.eq("solar") & at.cell_id.eq(CELLS["a1"]))]
    assert set(others.overlap_state) <= {
        "net_new_potential_verified",
        "net_new_potential_not_evaluable",
    }
    cov = t["m3_coverage_fleet"]
    assert set(cov.coverage_group) == {"assessed", "capacity_outside_f4_grid"}
    assert set(cov.m2_class) == {"included", "no_cell"}


def test_hydro_prevalence_is_read_from_m1_and_never_in_mwh(run):
    _, _, t = run
    h = t["m3_h5"]
    hy = h[h.technology.eq("hydro")]
    assert hy.value.iloc[0] == pytest.approx(0.25) and hy.unit.iloc[0] == "share_of_capacity"


def test_a_missing_upstream_table_is_refused_not_filled(tmp_path):
    _write(tmp_path)
    (m2_dir(ISO, tmp_path) / f"{m2c.TABLE_MEMBERS}_{ISO}.parquet").unlink()
    with pytest.raises(pl.AdaptiveExpansionError, match="supply_gap must have run"):
        ai.run_country(
            ISO, cfg=_cfg(), supply_cfg=_supply_cfg(), polygons=_polygons(), root=tmp_path
        )


def test_the_run_is_deterministic(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for r in (a, b):
        _write(r)
        ai.run_country(ISO, cfg=_cfg(), supply_cfg=_supply_cfg(), polygons=_polygons(), root=r)
    pa = json.loads((pl.data_dir(ISO, a) / f"m3_provenance_{ISO}.json").read_text())
    pb = json.loads((pl.data_dir(ISO, b) / f"m3_provenance_{ISO}.json").read_text())
    assert pa["output_digests"] == pb["output_digests"]
