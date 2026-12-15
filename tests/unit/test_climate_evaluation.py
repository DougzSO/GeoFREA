"""F7 (M-F7-01): the synthesis of the persisted tables by climate member. Synthetic tables only; M3 writes its own tables."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import main
from geofrea.adaptive_expansion import pipeline as m3
from geofrea.adaptive_expansion.config import AdaptiveExpansionConfig
from geofrea.adaptive_expansion.contracts import RHO_AUDIT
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
                k = 100 * (tech == "hydro") + 10 * ghms.index(ghm) + GCM_SSP.index((g, s))
                country.append({**base, "s_country": _value(g, s) / 100, "capacity_negative_mw": 5000.0 + k, "exposure_capacity_mw": 7000.0 + k, "cancellation_index": None})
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
                "delta_e_net_mwh_yr": -160.0 - GCM_SSP.index((g, s)),
                "delta_e_relative": -0.16 - GCM_SSP.index((g, s)) / 1000,
                "gross_loss_mwh_yr": 460.0 + 3 * GCM_SSP.index((g, s)),
                "gross_gain_mwh_yr": 300.0 + 2 * GCM_SSP.index((g, s)),
                "national_deficit_mwh_yr": 160.0,  # constant: it is the coverage target of the costs of M3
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


# --- content of every source (F5, M1, M2, M3) against an independent reading of the source tables ------------------------------------

# unit, direction of the worst value and members per combination (45 where the source has a hydrological model), written out here
EXPECTED = {
    "F5.P": ("GW", "none"), "F5.E": ("TWh/yr", "low"), "F5.CF": ("ratio", "low"), "F5.DE": ("%", "low"),
    "M1.S": ("ratio", "low"), "M1.SR": ("ratio", "low"), "M1.NEG": ("MW", "high"), "M1.EXP": ("MW-equivalent", "high"), "M1.CAN": ("ratio", "none"),
    "M2.EREF": ("MWh/yr", "none"), "M2.NET": ("MWh/yr", "low"), "M2.REL": ("ratio", "low"), "M2.LOSS": ("MWh/yr", "high"),
    "M2.GAIN": ("MWh/yr", "low"), "M2.DEF": ("MWh/yr", "high"), "M2.SRD": ("MWh/yr", "high"), "M2.RDEF": ("MWh/yr", "high"),
    "M3.COV": ("MWh/yr", "low"), "M3.UNC": ("MWh/yr", "high"), "M3.COST": ("USD2024/yr (LCOE-weighted)", "high"), "M3.UCOST": ("USD2024/MWh", "high"),
    "H3.C": ("ratio", "low"), "H3.UNC": ("MWh/yr", "high"), "H3.SUR": ("MWh/yr", "none"), "H3.TR": ("MWh/yr", "none"), "H3.RHO": ("ratio", "high"),
    "H4.D": ("USD2024/yr", "high"), "H4.POT": ("USD2024/yr", "high"), "H4.CST": ("USD2024/yr", "high"), "H4.INT": ("USD2024/yr", "none"),
    "H5.CH": (None, "none"),
}  # fmt: skip


def _source_tables(root: Path, metric) -> list[pd.DataFrame]:
    folder = core_paths.output_dir(ISO, metric.source, "data", outputs=root)
    if metric.source != "technical_potential":
        return [pd.read_parquet(folder / f"{metric.table}_{ISO}.parquet")]
    return [pd.read_parquet(folder / scaled_name(metric.source, f"{metric.table}_{t}.parquet")).assign(technology=t) for t in ("solar", "wind")]


def _source_values(root: Path, metric) -> list[tuple[float, float]]:
    """(value, denominator) of every member row of the source, -inf standing for a value that is not available."""
    out = []
    for df in _source_tables(root, metric):
        if "row_kind" in df:
            df = df[df.row_kind == "member"]
        if "hydro_typology" in df:
            df = df[df.hydro_typology == "all"]
        if metric.table == "m3_h5":
            df = df[df.member != "ensemble"]
        value = pd.to_numeric(df[metric.value], errors="coerce")
        den = pd.to_numeric(df[metric.denominator], errors="coerce") if metric.denominator else value * np.nan
        out += [(v if np.isfinite(v) else -np.inf, d if np.isfinite(d) else -np.inf) for v, d in zip(value.astype(float), den.astype(float), strict=True)]
    return sorted(out)


@pytest.mark.unit
@pytest.mark.parametrize("metric", CFG.metrics, ids=lambda m: m.id)
def test_every_value_unit_and_statistic_of_a_metric_is_the_one_of_its_source(world, metric):
    root, _, t = world
    rows = _pick(t["f7_members"], metric_id=metric.id)
    unit, adverse = EXPECTED[metric.id]
    assert sorted((v if pd.notna(v) else -np.inf, d if pd.notna(d) else -np.inf) for v, d in zip(rows.value, rows.denominator, strict=True)) == _source_values(root, metric)
    assert set(rows.source_field) == {metric.value}
    if unit:
        assert set(rows.unit) == {unit}
    else:  # the unit of a channel of H5 is written by M3 in each row
        source = _source_tables(root, metric)[0]
        assert set(rows.unit) == set(source[source.member != "ensemble"].unit)
    assert rows[rows.value.isna()].state.ne("").all()
    summaries = _pick(t["f7_ensemble"], metric_id=metric.id)
    assert set(summaries.adverse_direction) == {adverse}
    keys = list(f7.AXES)
    future = rows[rows.gcm != "m0"]
    assert len(summaries) == len(future.drop_duplicates(keys))
    for row in summaries.to_dict("records"):
        group = future[np.logical_and.reduce([future[k].eq(row[k]) for k in keys])]
        assert len(group) == row["n_expected"] == (45 if group.ghm.ne("not_applicable").any() else 15)
        valid = group[group.state.isin(metric.valid) & group.value.notna()]
        assert (row["n_valid"], row["n_excluded"]) == (len(valid), len(group) - len(valid))
        if row["summary_status"] != "summarised":
            assert pd.isna(row["median"]) and pd.isna(row["min"]) and pd.isna(row["worst_value"])
            continue
        v = valid.value.to_numpy()
        assert (row["median"], row["min"], row["max"], row["range"]) == (np.median(v), v.min(), v.max(), np.ptp(v))
        assert (row["n_positive"], row["n_negative"], row["n_zero"]) == ((v > 0).sum(), (v < 0).sum(), (v == 0).sum())
        if adverse != "none":
            assert row["worst_value"] == (v.min() if adverse == "low" else v.max())


@pytest.mark.unit
def test_every_source_file_is_recorded_with_its_hash_and_the_tables_are_provisional(world):
    root, _, _ = world
    record = json.loads((f7.data_dir(ISO, root) / f"f7_provenance_{ISO}.json").read_text(encoding="utf-8"))
    names = {(m.source, m.table) for m in CFG.metrics}
    assert {s for s, _ in names} == {"technical_potential", "fleet_risk", "supply_gap", "adaptive_expansion"}
    for name, digest in record["sources"].items():
        found = list(root.rglob(name))
        assert len(found) == 1 and hashlib.sha256(found[0].read_bytes()).hexdigest() == digest
    assert len(record["sources"]) >= len(names)
    assert record["official_eligible"] is False and record["status"] == "provisional"


@pytest.mark.unit
@pytest.mark.parametrize("metric_id", ["M3.COST", "M3.UCOST", "H4.D", "H4.POT", "H4.CST", "H4.INT"])
def test_no_aggregate_mixes_coverage_targets(world, metric_id):
    root, _, _ = world
    metric = next(m for m in CFG.metrics if m.id == metric_id)
    assert metric.target
    source = f7._read(core_paths.output_dir(ISO, "adaptive_expansion", "data", outputs=root) / f"{metric.table}_{ISO}.parquet")
    rows = f7._metric_rows(ISO, metric, [source], CFG)
    rows.loc[rows.gcm == CFG.gcms[0], "target"] = rows.target.abs().max() + 1.0e6
    mixed = [r for r in f7._summarise(ISO, metric, rows, CFG) if r["n_valid"] > 3]  # with members of both targets
    assert mixed
    for row in mixed:
        assert row["summary_status"] == "not_comparable"
        assert all(row[k] is None for k in ("median", "min", "max", "range", "n_positive", "n_negative", "n_zero", "worst_value", "worst_member"))


@pytest.mark.unit
def test_the_restriction_premium_leaves_out_the_members_marked_for_audit(world):
    root, _, _ = world
    metric = next(m for m in CFG.metrics if m.id == "H3.RHO")
    source = f7._read(core_paths.output_dir(ISO, "adaptive_expansion", "data", outputs=root) / f"m3_rho_{ISO}.parquet")
    rows = f7._metric_rows(ISO, metric, [source], CFG)
    first = rows[(rows.gcm != "m0") & (rows.state == "ok")].iloc[0]
    same = np.logical_and.reduce([rows[k].eq(first[k]) for k in f7.AXES]) & rows.gcm.ne("m0")
    audited = same & rows.gcm.eq(first.gcm) & rows.ssp.eq(first.ssp)
    rows.loc[audited, ["value", "state"]] = [999.0, RHO_AUDIT]
    row = next(r for r in f7._summarise(ISO, metric, rows, CFG) if all(r[k] == first[k] for k in f7.AXES))
    assert row["worst_value"] < 999.0 and row["max"] < 999.0 and row["n_excluded"] >= 1 and row["worst_excludes_unavailable"]
    assert f"{RHO_AUDIT}=1" in row["state_counts"]


# --- H5 with members that select no solar atom (OQ-141) --------------------------------------------------------------------------------------------


def _world_with_empty_solar_selection(root: Path) -> Path:
    """The M3 of the world above with solar far more expensive than wind (rule B0 selects no solar atom) and the climate factors present."""
    _f5(root)
    _m1(root)
    m2_members, m2_regions = _m2(root)
    cells = [("solar", 1, "A", 100.0, 3000.0), ("solar", 2, "B", 100.0, 5000.0), ("wind", 1, "A", 100.0, 40.0), ("wind", 2, "B", 100.0, 40.0)]
    atoms, factors = [], []
    for i, member in enumerate(["m0", *MEMBERS.values()]):
        for tech, cell, gid, e, lc in cells:
            atoms.append(
                {"technology": tech, "land_scenario": "central", "member": member, "cell_id": cell, "lat": 0.0, "lon": 0.0, "p_mw": e / 8.0,
                 "e_mwh": e * (1.0 - 0.005 * i), "lcoe_S00": lc * (1.0 + 0.01 * i), "lcoe_S15": float("nan"), "lcoe_S16": float("nan"),
                 "region_gid": gid, "assignment": "assigned", "support_id": f"n{cell}"}
            )  # fmt: skip
            if member != "m0":
                factors.append({"technology": tech, "member": member, "cell_id": cell, "rsds_factor": 0.95, "temp_factor": 0.98, "wind_factor": 0.9, "dt_k": 2.0})
    cfg = AdaptiveExpansionConfig(
        rules=["B0", "I"], pooling_modes=["P0", "P1"], fleet_scenarios=["F0"], cost_scenarios=["S00"], land_scenarios=["central"], expected_members=15
    )
    m3.build_adaptive_expansion(ISO, atoms=pd.DataFrame(atoms), m2_members=m2_members, m2_regions=m2_regions, cfg=cfg, climate_factors=pd.DataFrame(factors), root=root)
    return root


@pytest.mark.unit
def test_members_without_a_solar_selection_pass_f7_with_their_state_and_a_dropped_row_is_still_refused(tmp_path):
    root = _world_with_empty_solar_selection(tmp_path)
    h5_path = core_paths.output_dir(ISO, "adaptive_expansion", "data", outputs=root) / f"m3_h5_{ISO}.parquet"
    h5 = pd.read_parquet(h5_path)
    empty = h5[h5.technology.eq("solar") & h5.status.eq("no_selection")]
    assert len(empty) and set(empty.component) == {"radiation_log_share", "temperature_log_share"}, "the case under test did not occur"
    f7.build_climate_evaluation(ISO, cfg=CFG, root=root)
    members = pd.read_parquet(next(f7.data_dir(ISO, root).glob("f7_members_*.parquet")))
    solar = members[members.metric_id.eq("H5.CH") & members.technology.eq("solar") & members.state.eq("no_selection")]
    assert len(solar) and solar.value.isna().all()
    victim = empty.iloc[0]
    kept = h5[~((h5.technology == victim.technology) & (h5.member == victim.member) & (h5.fleet_scenario == victim.fleet_scenario) & (h5.rule == victim.rule) & (h5.stage == victim.stage) & (h5.component == victim.component))]
    assert len(kept) == len(h5) - 1
    kept.to_parquet(h5_path, index=False)
    record = h5_path.with_name(f"m3_provenance_{ISO}.json")  # the table is re-recorded so that the matrix check, not the hash check, is the one under test
    provenance = json.loads(record.read_text(encoding="utf-8"))
    provenance["output_digests"]["m3_h5"] = f7._content_digest(pd.read_parquet(h5_path))
    record.write_text(json.dumps(provenance), encoding="utf-8")
    shutil.rmtree(f7.data_dir(ISO, root))
    with pytest.raises(f7.ClimateEvaluationError, match="H5.CH: 14 members"):
        f7.build_climate_evaluation(ISO, cfg=CFG, root=root)
