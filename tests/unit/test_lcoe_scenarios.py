"""The deterministic cost scenarios, the envelope, the eight swings and the monotonicity conditions of F6 (M-F6-06, M-F6-13; D2 to D5)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from geofrea.core.config_loader import load_parameters, load_technologies
from geofrea.lcoe_modeling import inputs as inputs_module
from geofrea.lcoe_modeling.connection import ConversionIndices
from geofrea.lcoe_modeling.inputs import LcoeMissingInputError, resolve_technology_costs
from geofrea.lcoe_modeling.kernel import (
    ENERGY_PARAMETER_KEY,
    KERNEL_PARAMETER_KEYS,
    CellInputs,
    SampleInputs,
    lcoe_block,
)
from geofrea.lcoe_modeling.monotonicity import verify_envelope
from geofrea.lcoe_modeling.scenarios import (
    SCENARIO_KEYS,
    SCENARIO_PARAMETERS,
    SWING_COLUMNS,
    EnvelopeError,
    ParameterRange,
    ScenarioError,
    build_scenarios,
    check_envelope,
    samples_from_scenarios,
    summarize_scenarios,
)
from geofrea.lcoe_modeling.table_schemas import LCOE_TABLE_SCHEMA_VERSION

REPO = Path(__file__).resolve().parents[2]
COUNTRIES = ("BRA", "PRT", "IND")
TECHS = ("solar", "wind")
YEARS = range(2000, 2031)


@pytest.fixture(scope="module")
def parameters():
    return load_parameters(REPO / "config" / "parameters.json")


@pytest.fixture(scope="module")
def registry():
    return load_technologies(REPO / "config" / "technologies.yaml")


@pytest.fixture
def flat_indices(monkeypatch):
    """Conversion indices that change no amount (flat deflator, rate 1): the counts and the structure of the scenarios do not depend on the real indices."""
    flat = ConversionIndices(
        "XXX", {y: 100.0 for y in YEARS}, {y: 1.0 for y in YEARS}, "flat test indices", "2026-12-10", {y: 100.0 for y in YEARS}
    )
    monkeypatch.setattr(inputs_module, "load_conversion_indices", lambda path, iso: flat)
    monkeypatch.setattr(inputs_module, "data_root", lambda: Path("."))


def _resolve(parameters, registry, iso, tech):
    country = parameters.countries[iso]
    return resolve_technology_costs(iso, tech, registry.technologies[tech], getattr(country.technologies, tech), country.connection)


def _table(resolved):
    by_name = {r.name: r for r in resolved.ranges}
    return build_scenarios({k: by_name[k] for k in SCENARIO_KEYS}, resolved.nominal, resolved.energy_key)


def _pairs(resolved):
    model = resolved.group3.degradation
    return [model.single] if model.single is not None else list(model.by_zone.values())


# -- D2: the scenarios of each country and technology -------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("iso", COUNTRIES)
@pytest.mark.parametrize("tech", TECHS)
def test_the_scenario_count_and_identity_per_country_and_technology(flat_indices, parameters, registry, iso, tech):
    """17 rows in BRA and PRT, 16 in IND (its line cost has its lower limit at the nominal value, so S09 would repeat S00); the identifiers are stable."""
    table = _table(_resolve(parameters, registry, iso, tech))
    ids = table["scenario_id"].tolist()
    full = [f"S{i:02d}" for i in range(17)]
    assert ids == (full if iso != "IND" else [i for i in full if i != "S09"])
    assert len(table) == (16 if iso == "IND" else 17)
    assert table["scenario_id"].is_unique
    vectors = table[[*KERNEL_PARAMETER_KEYS, ENERGY_PARAMETER_KEY]]
    assert not vectors.duplicated().any()  # no repeated vector


@pytest.mark.unit
@pytest.mark.parametrize("iso", COUNTRIES)
@pytest.mark.parametrize("tech", TECHS)
def test_nominal_limits_and_one_at_a_time_rows(flat_indices, parameters, registry, iso, tech):
    resolved = _resolve(parameters, registry, iso, tech)
    table = _table(resolved)
    ranges = {r.name: r for r in resolved.ranges}
    base = table.iloc[0]
    assert base["scenario_id"] == "S00" and base["kind"] == "nominal"
    for key in (*KERNEL_PARAMETER_KEYS,):
        assert base[key] == resolved.nominal[key]
    assert base[ENERGY_PARAMETER_KEY] == resolved.nominal[resolved.energy_key]
    fixed = [k for k in KERNEL_PARAMETER_KEYS if k not in SCENARIO_KEYS]
    assert set(fixed) >= {"road_cost_usd_per_km", "tortuosity_road"}  # D5: the road is not in the central cost, the envelope or the one-at-a-time rows
    for _, row in table[table["kind"] == "one_at_a_time"].iterrows():
        changed = [k for k in KERNEL_PARAMETER_KEYS if row[k] != base[k]]
        assert changed == [row["parameter"]]  # exactly one parameter moves
        limit = ranges[row["parameter"]].low if row["bound"] == "low" else ranges[row["parameter"]].high
        assert row[row["parameter"]] == limit
        assert row[ENERGY_PARAMETER_KEY] == base[ENERGY_PARAMETER_KEY]  # D4: gamma and eta_loss stay central
    for corner, side in (("S15", "favorable"), ("S16", "adverse")):
        row = table[table["scenario_id"] == corner].iloc[0]
        for p in SCENARIO_PARAMETERS:
            rng = ranges[p.key]
            favorable, adverse = (rng.low, rng.high) if p.direction > 0 else (rng.high, rng.low)
            assert row[p.key] == (favorable if side == "favorable" else adverse), (corner, p.key)
        for key in fixed:
            assert row[key] == base[key]
        assert row[ENERGY_PARAMETER_KEY] == base[ENERGY_PARAMETER_KEY]
    # D2: the indian line cost has its lower limit at the nominal value, which is why S09 is absent there
    if iso == "IND":
        line = ranges["line_cost_usd_per_km"]
        assert line.low == line.nominal
    lifetime = table[table["parameter"] == "lifetime_years"]
    assert lifetime["side"].tolist() == ["adverse"] and lifetime["lifetime_years"].tolist() == [25.0]


@pytest.mark.unit
@pytest.mark.parametrize("iso", COUNTRIES)
@pytest.mark.parametrize("tech", TECHS)
def test_the_lifetime_and_the_degradation_have_their_nominal_value_at_the_favorable_limit(flat_indices, parameters, registry, iso, tech):
    """D3: the swing of these two is adverse minus nominal because the nominal value is the favorable limit; checked on the loaded values."""
    resolved = _resolve(parameters, registry, iso, tech)
    ranges = {r.name: r for r in resolved.ranges}
    assert (ranges["lifetime_years"].nominal, ranges["lifetime_years"].high) == (30.0, 30.0)
    assert ranges["degradation_weight"].nominal == ranges["degradation_weight"].low == 0.0
    report = verify_envelope({k: ranges[k] for k in SCENARIO_KEYS}, resolved.nominal, resolved.energy_key, _pairs(resolved))
    assert {c.name: c.holds for c in report.conditions}["nominal_at_favorable_limit"]


# -- D3: the eight swings, the residual and the non-finite rule ---------------------------------------------------


def _toy_ranges():
    nominal = {k: 1.0 for k in KERNEL_PARAMETER_KEYS}
    nominal.update({"lifetime_years": 30.0, "degradation_weight": 0.0, "opex_fixed_frac": 0.02, "discount_rate": 0.05, "energy": 0.0})
    nominal["energy"] = 1.0
    ranges = {k: ParameterRange(k, nominal[k], nominal[k] * 0.5, nominal[k] * 2.0) for k in SCENARIO_KEYS}
    ranges["lifetime_years"] = ParameterRange("lifetime_years", 30.0, 25.0, 30.0)
    ranges["degradation_weight"] = ParameterRange("degradation_weight", 0.0, 0.0, 1.0)
    nominal_full = {**nominal, "energy": 1.0}
    return ranges, nominal_full


@pytest.mark.unit
def test_eight_swings_and_the_interaction_residual_on_a_constructed_block():
    ranges, nominal = _toy_ranges()
    table = build_scenarios(ranges, nominal, "energy")
    assert len(table) == 17
    rng = np.random.default_rng(1)
    base = rng.uniform(50.0, 80.0, 6)
    block = np.empty((6, len(table)))
    ids = table["scenario_id"].tolist()
    block[:, ids.index("S00")] = base
    for i, sid in enumerate(ids):
        if sid not in ("S00", "S15", "S16"):
            block[:, i] = base + (i + 1) * (1 if table.loc[i, "side"] == "adverse" else -1)
    block[:, ids.index("S15")] = base - 40.0
    block[:, ids.index("S16")] = base + 60.0
    summary = summarize_scenarios(block, table)
    assert tuple(summary.swings) == SWING_COLUMNS and len(SWING_COLUMNS) == 8
    expected = np.zeros(6)
    for p in SCENARIO_PARAMETERS:
        rows = table[table["parameter"] == p.key]
        adverse = block[:, rows[rows["side"] == "adverse"].index[0]]
        favorable = block[:, ids.index("S00")] if p.one_sided else block[:, rows[rows["side"] == "favorable"].index[0]]
        np.testing.assert_allclose(summary.swings[p.swing], adverse - favorable)
        expected += adverse - favorable
    np.testing.assert_allclose(summary.interaction_residual, 100.0 - expected)  # (S16 - S15) minus the sum of the eight
    np.testing.assert_allclose(summary.envelope_low, base - 40.0)
    np.testing.assert_allclose(summary.envelope_high, base + 60.0)
    assert (summary.n_nonfinite == 0).all()


@pytest.mark.unit
def test_non_finite_scenarios_are_counted_and_make_the_swing_and_the_residual_nan_not_inf():
    ranges, nominal = _toy_ranges()
    table = build_scenarios(ranges, nominal, "energy")
    block = np.tile(np.linspace(50.0, 60.0, len(table)), (3, 1))
    block[:, table["scenario_id"].tolist().index("S15")] = 49.0
    block[:, table["scenario_id"].tolist().index("S16")] = 61.0
    block[1, :] = np.inf  # a zero-energy cell: every scenario is +inf
    block[2, table["scenario_id"].tolist().index("S16")] = np.inf  # an adverse corner with no energy
    summary = summarize_scenarios(block, table)
    assert summary.n_nonfinite.tolist() == [0, len(table), 1]
    assert np.isfinite(summary.interaction_residual[0]) and np.isnan(summary.interaction_residual[1:]).all()
    assert all(np.isnan(v[1]) for v in summary.swings.values())
    assert np.isposinf(summary.envelope_high[1:]).all() and np.isposinf(summary.nominal[1])
    with pytest.raises(ScenarioError):
        summarize_scenarios(np.where(np.eye(3, len(table)) == 1, np.nan, block), table)  # a NaN LCOE is never summarised


@pytest.mark.unit
def test_a_scenario_outside_the_corners_is_refused():
    ranges, nominal = _toy_ranges()
    table = build_scenarios(ranges, nominal, "energy")
    block = np.tile(np.linspace(50.0, 60.0, len(table)), (2, 1))
    block[:, table["scenario_id"].tolist().index("S15")] = 49.0
    block[:, table["scenario_id"].tolist().index("S16")] = 61.0
    check_envelope(block, table)
    block[1, 3] = 70.0  # above S16
    with pytest.raises(EnvelopeError, match="not a bound"):
        check_envelope(block, table)


# -- the corners bound the box; monotonicity on the loaded ranges --------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("iso", COUNTRIES)
@pytest.mark.parametrize("tech", TECHS)
def test_the_conditions_of_the_envelope_hold_on_the_loaded_ranges(flat_indices, parameters, registry, iso, tech):
    resolved = _resolve(parameters, registry, iso, tech)  # resolution already refuses a failing condition
    assert resolved.envelope is not None
    names = {"structure", "nominal_at_favorable_limit", "wacc", "lifetime", "sweeps"}
    assert set(resolved.envelope) == names
    assert all(v["holds"] for v in resolved.envelope.values())
    assert resolved.envelope["wacc"]["margin"] > 1.0 and resolved.envelope["lifetime"]["margin"] > 0.1  # a comfortable margin, not a knife edge


def _probe_cells(pairs):
    rows = [(lo, hi, dist) for lo, hi in pairs for dist in (0.0, 15.0, 90.0, 400.0)]
    n = len(rows)
    return CellInputs(
        p_mw=np.linspace(2.0, 300.0, n),
        dist_sub_km=np.array([r[2] for r in rows]),
        dist_road_km=np.array([r[2] / 3 for r in rows]),
        energy_mwh=np.linspace(2.0, 300.0, n) * 2400.0,
        energy_offset=np.ones(n),
        energy_slope=np.zeros(n),
        degradation_low=np.array([r[0] for r in rows]),
        degradation_high=np.array([r[1] for r in rows]),
    )


@pytest.mark.unit
@pytest.mark.parametrize("iso", COUNTRIES)
@pytest.mark.parametrize("tech", TECHS)
def test_s15_and_s16_bound_every_vector_of_the_box(flat_indices, parameters, registry, iso, tech):
    """Vectors drawn inside the box of the approved ranges (the test draws them; the pipeline draws nothing) stay within [S15, S16] on every probe cell."""
    resolved = _resolve(parameters, registry, iso, tech)
    ranges = {r.name: r for r in resolved.ranges}
    table = _table(resolved)
    cells = _probe_cells(_pairs(resolved))
    corners = lcoe_block(cells, samples_from_scenarios(table))
    ids = table["scenario_id"].tolist()
    low, high = corners[:, ids.index("S15")], corners[:, ids.index("S16")]
    rng = np.random.default_rng(20261210)
    n = 600
    values = {k: np.full(n, float(resolved.nominal[k])) for k in KERNEL_PARAMETER_KEYS}
    values[ENERGY_PARAMETER_KEY] = np.full(n, float(resolved.nominal[resolved.energy_key]))
    for key in SCENARIO_KEYS:
        r = ranges[key]
        if key == "lifetime_years":
            values[key] = rng.integers(int(r.low), int(r.high) + 1, n).astype("float64")
        else:
            values[key] = rng.uniform(r.low, r.high, n)
    inside = lcoe_block(cells, SampleInputs.from_mapping(values, n))
    assert (inside >= low[:, None] * (1 - 1e-12)).all() and (inside <= high[:, None] * (1 + 1e-12)).all()
    assert (corners[:, ids.index("S00")] >= low).all() and (corners[:, ids.index("S00")] <= high).all()


@pytest.mark.unit
def test_a_range_that_breaks_the_wacc_condition_is_reported_and_the_run_is_refused(flat_indices, parameters, registry):
    """Fixed O&M far above any recorded value with a high degradation: the sufficient condition of the WACC fails, so the corners are not exact limits."""
    resolved = _resolve(parameters, registry, "BRA", "solar")
    ranges = {r.name: r for r in resolved.ranges}
    ranges["opex_fixed_frac"] = ParameterRange("opex_fixed_frac", 0.02, 0.01, 40.0)
    report = verify_envelope({k: ranges[k] for k in SCENARIO_KEYS}, resolved.nominal, resolved.energy_key, [(0.3, 0.6)])
    assert not report.holds
    assert any(f.startswith(("wacc", "lifetime", "sweeps")) for f in report.failures)
    country = parameters.countries["BRA"]
    bad = country.technologies.solar.model_copy(
        update={"opex_fixed_frac": country.technologies.solar.opex_fixed_frac.model_copy(update={"range": country.technologies.solar.opex_fixed_frac.range.model_copy(update={"max": 40.0})})}
    )
    with pytest.raises(LcoeMissingInputError, match="envelope condition"):
        resolve_technology_costs("BRA", "solar", registry.technologies["solar"], bad, country.connection)


@pytest.mark.unit
def test_a_domain_violation_is_reported_before_the_analytic_conditions():
    ranges, nominal = _toy_ranges()
    ranges["capex_usd_per_kw"] = ParameterRange("capex_usd_per_kw", 1.0, -5.0, 2.0)
    report = verify_envelope(ranges, nominal, "energy", [(0.0, 0.01)])
    assert not report.holds and [c.name for c in report.conditions] == ["structure", "nominal_at_favorable_limit"]


@pytest.mark.unit
def test_a_synthetic_country_with_an_interior_lifetime_is_not_refused_and_the_note_is_kept(parameters, registry):
    """ZZZ has its nominal lifetime inside the range: the swing stays adverse minus nominal, the condition is a note (not blocking)."""
    resolved = _resolve(parameters, registry, "ZZZ", "wind")
    note = resolved.envelope["nominal_at_favorable_limit"]
    assert note["blocking"] is False and note["holds"] is False
    assert resolved.envelope["wacc"]["holds"] and resolved.envelope["lifetime"]["holds"]


# -- contracts and removals ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_the_table_schema_version_is_2_0():
    assert LCOE_TABLE_SCHEMA_VERSION == "2.0"


@pytest.mark.unit
def test_nothing_is_drawn_in_the_operational_f6_code():
    package = REPO / "src" / "geofrea" / "lcoe_modeling"
    for name in ("sampling.py", "design.py", "summary.py"):
        assert not (package / name).exists(), name
    text = "\n".join(p.read_text(encoding="utf-8") for p in package.glob("*.py"))
    assert not re.search(r"\bqmc\b|LatinHypercube|default_rng|np\.random|RandomState|draw_lhs|summarize_draws|build_design", text)


@pytest.mark.unit
def test_no_dead_reference_to_the_removed_statistics_or_the_design_matrix_remains_in_the_code():
    allowed = {"scripts/audit"}  # the historical DEC-110 runner and validator keep the contract they ran under
    pattern = re.compile(r"design_matrix|lcoe_p10|lcoe_p50|lcoe_p90|lcoe_mean|lcoe_var\b|sampler_seed|sampler_size|\.sampler\b|SamplerConfig|adopted_size")
    hits = []
    for root in ("src", "main.py", "scripts", "config"):
        base = REPO / root
        files = [base] if base.is_file() else [p for p in base.rglob("*") if p.suffix in {".py", ".yaml", ".json"} and "__pycache__" not in p.parts]
        for path in files:
            rel = path.relative_to(REPO).as_posix()
            if any(rel.startswith(a) for a in allowed) or rel == "config/parameters.json" or rel == "src/geofrea/core/config_schemas.py":
                continue
            if pattern.search(path.read_text(encoding="utf-8")):
                hits.append(rel)
    assert hits == []


@pytest.mark.unit
def test_the_road_sensitivity_stays_outside_the_scenarios(flat_indices, parameters, registry):
    """D5: the road is excluded from the central cost, the envelope and the one-at-a-time rows; `road_cost_high` stays a separate, defined sensitivity."""
    resolved = _resolve(parameters, registry, "BRA", "wind")
    table = _table(resolved)
    assert (table["road_cost_usd_per_km"] == 0.0).all() and (table["tortuosity_road"] == resolved.nominal["tortuosity_road"]).all()
    assert resolved.group3.road_cost_excluded and resolved.group3.road_high_usd_per_km is not None
    assert "road_cost_usd_per_km" not in SCENARIO_KEYS and "tortuosity_road" not in SCENARIO_KEYS
    assert pd.Series(SWING_COLUMNS).str.contains("road").sum() == 0
