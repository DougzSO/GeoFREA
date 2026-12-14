"""F7 (M-F7-01): the synthesis of the persisted tables by climate member. Synthetic tables only; M3 writes its own tables."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import main
from geofrea.adaptive_expansion import pipeline as m3
from geofrea.adaptive_expansion.config import AdaptiveExpansionConfig
from geofrea.climate_evaluation import pipeline as f7
from geofrea.climate_evaluation.config import load_config
from geofrea.core import paths as core_paths
from geofrea.core.scale import scaled_name
from geofrea.core.schemas import ResolutionsConfig

ISO = "ZZZ"
CFG = load_config(Path(main.__file__).parent / "config" / "climate_evaluation.yaml")
GCM_SSP = [(g, s) for g in CFG.gcms for s in CFG.ssps]
MEMBERS = {(g, s): f"v2_{g}_r1i1p1f1_{s}_2041_2070" for g, s in GCM_SSP}


def _run_id(gcm: str) -> str:
    return f"{gcm}_r1i1p1f1"  # the gcm of an atmospheric table, as `parse_member` gives it (M3 matches M2 by it)


def _write(root: Path, phase: str, name: str, rows: list[dict]) -> None:
    folder = core_paths.output_dir(ISO, phase, "data", outputs=root)
    folder.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(folder / name, index=False)


def _value(gcm: str, ssp: str) -> float:
    return CFG.gcms.index(gcm) * 10.0 + CFG.ssps.index(ssp) - 20.0  # distinct, both signs, one zero


def _f5(root: Path) -> None:
    for tech in ("solar", "wind"):
        pairs = [("m0", 0.0), *((m, _value(g, s)) for (g, s), m in MEMBERS.items())]
        rows = [{"scenario": "central", "member": m, "P_GW": 1.0, "E_TWh": 100.0 + v, "cf_energy_weighted": 0.2, "delta_E_pct_vs_m0_like_for_like": v} for m, v in pairs]
        _write(root, "technical_potential", scaled_name("technical_potential", f"potential_aggregates_{tech}.parquet"), rows)


def _m1(root: Path) -> None:
    country, regions = [], []
    for tech, ghms in (("hydro", CFG.ghms), ("solar", ["not_applicable"])):
        for ghm in ghms:
            for g, s in GCM_SSP:
                base = {"country": ISO, "technology": tech, "ghm": ghm, "gcm": g if tech == "hydro" else _run_id(g), "ssp": s, "capacity_mw": 100.0}
                country.append({**base, "s_country": _value(g, s) / 100, "capacity_negative_mw": 5.0, "exposure_capacity_mw": 1.0, "cancellation_index": None})
                regions.append({**base, "region": "A", "hydro_typology": "all", "s_region": _value(g, s) / 100})
    _write(root, "fleet_risk", f"fleet_risk_country_{ISO}.parquet", country)
    _write(root, "fleet_risk", f"fleet_risk_regions_{ISO}.parquet", regions)
    _write(
        root,
        "fleet_risk",
        f"fleet_risk_components_{ISO}.parquet",
        [{"technology": "solar", "status": "evaluable", "reason": None, "h1_decision": "not_supported", "h2_decision": "not_evaluable"}],
    )


def _m2(root: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    members, regions = [], []
    for g, s in GCM_SSP:
        base = {"country": ISO, "technology": "solar_wind", "scenario": "F0", "row_kind": "member", "ghm": "not_applicable", "gcm": _run_id(g), "ssp": s, "e_ref_mwh_yr": 1000.0}
        members.append(
            {
                **base,
                "delta_e_net_mwh_yr": -160.0,
                "delta_e_relative": -0.16,
                "gross_loss_mwh_yr": 160.0,
                "gross_gain_mwh_yr": 0.0,
                "national_deficit_mwh_yr": 160.0,
                "sum_regional_deficits_mwh_yr": 200.0,
            }
        )
        for gid, d in (("A", 150.0), ("B", 50.0)):
            regions.append({**base, "region": gid, "region_gid": gid, "regional_deficit_mwh_yr": d, "regional_class": None})
    for tech, gid, c in (("solar", "A", "favourable"), ("solar", "B", "adverse"), ("wind", "A", "indeterminate"), ("wind", "B", "favourable")):
        regions.append(
            {"country": ISO, "technology": tech, "scenario": "F0", "row_kind": "ensemble", "region": gid, "region_gid": gid, "ghm": "not_applicable",
             "gcm": "ensemble", "ssp": "ensemble", "e_ref_mwh_yr": 0.0, "regional_deficit_mwh_yr": None, "regional_class": c}
        )  # fmt: skip
    _write(root, "supply_gap", f"supply_gap_members_{ISO}.parquet", members)
    _write(root, "supply_gap", f"supply_gap_regions_{ISO}.parquet", regions)
    _write(root, "supply_gap", f"supply_gap_country_{ISO}.parquet", [{"technology": "solar_wind", "scenario": "F0", "status": "evaluable", "reason": None}])
    return pd.DataFrame(members), pd.DataFrame(regions)


def _m3(root: Path, m2_members: pd.DataFrame, m2_regions: pd.DataFrame) -> None:
    cells = [("solar", 1, "A", 100.0, 30.0), ("solar", 2, "B", 100.0, 50.0), ("wind", 1, "A", 100.0, 40.0), ("wind", 2, "B", 100.0, 40.0)]
    atoms = []
    for i, member in enumerate(["m0", *MEMBERS.values()]):
        for tech, cell, gid, e, lc in cells:
            atoms.append(
                {"technology": tech, "land_scenario": "central", "member": member, "cell_id": cell, "lat": 0.0, "lon": 0.0, "p_mw": e / 8.0,
                 "e_mwh": e * (1.0 - 0.005 * i), "lcoe_S00": lc * (1.0 + 0.01 * i), "lcoe_S15": float("nan"), "lcoe_S16": float("nan"),
                 "region_gid": gid, "assignment": "assigned", "support_id": f"n{cell}"}
            )  # fmt: skip
    cfg = AdaptiveExpansionConfig(
        rules=["B0", "I"], pooling_modes=["P0", "P1"], fleet_scenarios=["F0"], cost_scenarios=["S00"], land_scenarios=["central"], expected_members=15
    )
    m3.build_adaptive_expansion(ISO, atoms=pd.DataFrame(atoms), m2_members=m2_members, m2_regions=m2_regions, cfg=cfg, root=root)


def _world(root: Path) -> Path:
    _f5(root)
    _m1(root)
    _m3(root, *_m2(root))
    return root


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = _world(tmp_path_factory.mktemp("f7"))
    summary = f7.build_climate_evaluation(ISO, cfg=CFG, root=root)
    tables = {p.stem.rsplit("_", 1)[0]: pd.read_parquet(p) for p in f7.data_dir(ISO, root).glob("f7_*.parquet")}
    return root, summary, tables


def _pick(df: pd.DataFrame, **kw) -> pd.DataFrame:
    for key, v in kw.items():
        df = df[df[key].eq(v)]
    return df


@pytest.mark.unit
def test_the_table_holds_the_whole_member_matrix_of_every_metric_with_m0_outside_the_statistics(world):
    _, _, t = world
    members, ensemble = t["f7_members"], t["f7_ensemble"]
    assert set(members.metric_id) == {m.id for m in CFG.metrics} == set(t["f7_catalog"].metric_id)
    atmos = _pick(members, metric_id="F5.E", technology="solar")
    assert len(atmos) == 16 and (atmos.gcm == "m0").sum() == 1
    assert len(_pick(members, metric_id="M1.S", technology="hydro")) == 45
    row = _pick(ensemble, metric_id="F5.E", technology="solar").iloc[0]
    values = [100.0 + _value(g, s) for g, s in GCM_SSP]
    assert (row.n_expected, row.n_valid, row["median"], row["min"], row["max"]) == (15, 15, np.median(values), min(values), max(values))
    assert row.worst_value == min(values) and row.worst_member == f"{CFG.gcms[0]}|{CFG.ssps[0]}"
    de = _pick(ensemble, metric_id="F5.DE", technology="wind").iloc[0]
    assert (de.n_positive, de.n_negative, de.n_zero) == tuple(sum(f(_value(g, s)) for g, s in GCM_SSP) for f in (lambda v: v > 0, lambda v: v < 0, lambda v: v == 0))
    power = _pick(ensemble, metric_id="F5.P", technology="solar").iloc[0]
    assert pd.isna(power.worst_value) and pd.isna(power.worst_member)


@pytest.mark.unit
def test_states_are_preserved_and_an_unavailable_value_is_null_never_zero(world):
    _, _, t = world
    members = t["f7_members"]
    split = _pick(members, metric_id="H3.C", technology="solar")
    assert len(split) and set(split.state) == {"decomposition_only"} and split.value.isna().all()
    summary = _pick(t["f7_ensemble"], metric_id="H3.C", technology="solar").iloc[0]
    assert summary.summary_status == "no_valid_member" and pd.isna(summary["median"]) and summary.n_excluded == 15
    states = t["f7_hypothesis_states"]
    assert _pick(states, technology="solar", item="h2_decision").value.tolist() == ["not_evaluable"]


@pytest.mark.unit
def test_costs_are_summarised_only_for_the_same_coverage_target(world):
    _, _, t = world
    cost = _pick(t["f7_ensemble"], metric_id="M3.COST", pooling="P1", rule="B0").iloc[0]
    assert cost.summary_status == "summarised" and isinstance(cost.worst_member, str)
    rows = f7._metric_rows(ISO, next(m for m in CFG.metrics if m.id == "M3.COST"), [f7._read(core_paths.output_dir(ISO, "adaptive_expansion", "data", outputs=world[0]) / f"m3_members_{ISO}.parquet")], CFG)
    rows.loc[(rows.gcm == CFG.gcms[0]) & (rows.pooling == "P1"), "target"] *= 2
    out = pd.DataFrame(f7._summarise(ISO, next(m for m in CFG.metrics if m.id == "M3.COST"), rows, CFG))
    other = _pick(out, pooling="P1", rule="B0").iloc[0]
    assert other.summary_status == "not_comparable" and pd.isna(other.worst_value) and pd.isna(other["median"]) and other.n_valid == 15


@pytest.mark.unit
def test_the_run_is_reproducible_and_records_its_sources(world, tmp_path):
    root, summary, t = world
    again = f7.build_climate_evaluation(ISO, cfg=CFG, root=root)
    assert again == summary
    for stem, df in t.items():
        pd.testing.assert_frame_equal(pd.read_parquet(f7.data_dir(ISO, root) / f"{stem}_{ISO}.parquet"), df)
    record = (f7.data_dir(ISO, root) / f"f7_provenance_{ISO}.json").read_text(encoding="utf-8")
    assert "m3_members_ZZZ.parquet" in record and "fleet_risk_country_ZZZ.parquet" in record


def _refused(root: Path, message: str) -> None:
    with pytest.raises(f7.ClimateEvaluationError, match=message):
        f7.build_climate_evaluation(ISO, cfg=CFG, root=root)
    assert not f7.data_dir(ISO, root).exists()


@pytest.mark.unit
@pytest.mark.parametrize("damage, message", [("missing_table", "missing"), ("missing_member", "14 members"), ("duplicate", "not unique"), ("altered_m3", "not the table recorded")])
def test_an_incomplete_or_altered_input_is_refused_and_nothing_is_written(tmp_path, damage, message):
    root = _world(tmp_path)
    m1 = core_paths.output_dir(ISO, "fleet_risk", "data", outputs=root) / f"fleet_risk_country_{ISO}.parquet"
    df = pd.read_parquet(m1)
    if damage == "missing_table":
        m1.unlink()
    elif damage == "missing_member":
        df[~(df.technology.eq("solar") & df.gcm.str.startswith(CFG.gcms[0]) & df.ssp.eq("ssp126"))].to_parquet(m1, index=False)
    elif damage == "duplicate":
        pd.concat([df, df.iloc[[0]]]).to_parquet(m1, index=False)
    else:
        path = core_paths.output_dir(ISO, "adaptive_expansion", "data", outputs=root) / f"m3_rho_{ISO}.parquet"
        rho = pd.read_parquet(path)
        rho.loc[0, "rho"] = 99.0
        rho.to_parquet(path, index=False)
    _refused(root, message)


@pytest.mark.unit
def test_the_phase_is_preregistered_and_follows_m3():
    from tests.unit.test_main import _audit_config

    specs = {s.name: s for s in main._build_phase_specs(ResolutionsConfig(suitability=0.01), 100.0, _audit_config())}
    spec = specs["climate_evaluation"]
    assert spec.preregistered and {"fleet_risk", "supply_gap", "adaptive_expansion"} <= set(spec.requires)


@pytest.mark.unit
def test_every_column_of_the_catalogue_exists_in_the_schema_of_its_producer():
    """The tables of F5, M1 and M2 above are written by hand; this ties their columns to the row models the producing phases validate."""
    from geofrea.adaptive_expansion import contracts as m3c
    from geofrea.fleet_risk import contracts as m1c
    from geofrea.supply_gap import contracts as m2c
    from geofrea.technical_potential.table_schemas import PotentialAggregateRow

    schemas = {
        "potential_aggregates": PotentialAggregateRow,
        "fleet_risk_country": m1c.CountryRow,
        "fleet_risk_regions": m1c.RegionRow,
        "fleet_risk_components": m1c.ComponentRow,
        "supply_gap_members": m2c.MemberRow,
        "supply_gap_regions": m2c.RegionRow,
        "supply_gap_country": m2c.CountryRow,
        "m3_members": m3c.MemberRow,
        "m3_h3_coverage": m3c.H3CoverageRow,
        "m3_rho": m3c.RhoRow,
        "m3_h4": m3c.H4Row,
        "m3_h5": m3c.H5Row,
    }
    for m in CFG.metrics:
        fields = set(schemas[m.table].model_fields)
        assert {c for c in (m.value, m.denominator, m.target) if c} <= fields, m.id
    assert {"technology", "status", "reason", "h1_decision", "h2_decision"} <= set(schemas["fleet_risk_components"].model_fields)
    assert {"technology", "scenario", "status", "reason"} <= set(schemas["supply_gap_country"].model_fields)
