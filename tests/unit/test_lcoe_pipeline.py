"""F6 pipeline on small tables built here: scenarios, summaries with the cost envelope, supply curves, memory, failures (M-F6-01 to M-F6-06, M-F6-13, V-03, A-09)."""

from __future__ import annotations

import ast
import json
import shutil
import tracemalloc
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest
import yaml

from geofrea.core.config_loader import load_parameters, load_technologies
from geofrea.core.tables import TableSchemaError, TableWriter, write_table
from geofrea.lcoe_modeling.inputs import (
    LcoeInputError,
    LcoeMissingInputError,
    cells_per_block,
    resolve_technology_costs,
)
from geofrea.lcoe_modeling.kernel import CellInputs, SampleInputs
from geofrea.lcoe_modeling.pipeline import (
    PROVENANCE_KEY,
    build_lcoe,
    iter_member_blocks,
    lcoe_dir,
)
from geofrea.lcoe_modeling.scenarios import SCENARIO_KEYS, SCENARIO_PARAMETERS, SWING_COLUMNS
from geofrea.lcoe_modeling.supply_curve import supply_curve
from geofrea.technical_potential.pipeline import PROVENANCE_KEY as POTENTIAL_KEY
from geofrea.technical_potential.rescale import solar_rescale_terms, wind_rescale_terms
from geofrea.technical_potential.table_schemas import POTENTIAL_TABLE_SCHEMA_VERSION, PotentialRow
from tests.oracles.rescale import rescale_cf_solar, rescale_cf_wind

REPO = Path(__file__).resolve().parents[2]
PARAMETERS = REPO / "config" / "parameters.json"
TECHNOLOGIES = REPO / "config" / "technologies.yaml"
MEMBERS = ["m0", "m_a", "m_b"]
TECHS = ["solar", "wind"]


@pytest.fixture(scope="module")
def registry():
    return load_technologies(TECHNOLOGIES)


@pytest.fixture(scope="module")
def parameters():
    return load_parameters(PARAMETERS)


def _tech_params(parameters, iso, tech):
    return getattr(parameters.countries[iso].technologies, tech)


# -- inputs ------------------------------------------------------------------------------------------


def _write_inputs(root: Path, resolved, n_cells=30, zero_energy_cell=None, drop=(), nan_distance_cell=None, no_zone_cell=None):
    """F5-like potential table (with provenance), F3-like candidates and an F4-like forcing, for the cells 100..100+n."""
    rng = np.random.default_rng(5)
    ids = np.arange(100, 100 + n_cells)
    p_mw = rng.uniform(20.0, 300.0, n_cells)
    dist_grid = rng.uniform(0.0, 120.0, n_cells)
    dist_road = rng.uniform(0.0, 30.0, n_cells)
    cf0 = rng.uniform(0.15, 0.4, n_cells)
    pieces, forcing = [], []
    for k, member in enumerate(MEMBERS):
        d_t = np.zeros(n_cells) if member == "m0" else rng.uniform(1.0, 3.0, n_cells)
        cf = cf0 * (1.0 - 0.01 * k)
        keep = np.array([(int(c), member) not in drop for c in ids])
        e = p_mw * cf * 8760.0
        if zero_energy_cell is not None and member == "m_a":
            e[ids == zero_energy_cell] = 0.0
        pieces.append(
            pd.DataFrame(
                {
                    "cell_id": ids[keep].astype("int64"),
                    "member": pd.Categorical([member] * int(keep.sum()), categories=MEMBERS),
                    "P_MW": p_mw[keep],
                    "CF": cf[keep],
                    "E_MWh": e[keep],
                }
            )
        )
        forcing.append(
            pd.DataFrame(
                {
                    "cell_id": ids[keep].astype("int64"),
                    "member": pd.Categorical([member] * int(keep.sum()), categories=MEMBERS),
                    "delta_rsds": np.ones(int(keep.sum())),
                    "dT": d_t[keep],
                    "delta_wind": np.ones(int(keep.sum())),
                }
            )
        )
    root.mkdir(parents=True, exist_ok=True)
    meta = {
        POTENTIAL_KEY: json.dumps(
            {"parameters": {resolved.energy_key: resolved.nominal[resolved.energy_key]}}
        )
    }
    potential_path = root / "potential.parquet"
    write_table(
        pd.concat(pieces, ignore_index=True),
        potential_path,
        schema_version=POTENTIAL_TABLE_SCHEMA_VERSION,
        row_model=PotentialRow,
        extra_metadata=meta,
    )
    candidates_path = root / "candidates.parquet"
    if nan_distance_cell is not None:
        dist_grid = dist_grid.copy()
        dist_grid[ids == nan_distance_cell] = np.nan  # no valid distance in the cell
    zone = rng.integers(1, 10, n_cells).astype("int8")  # T1 to T9: T8 and T9 take the T7 rate
    if no_zone_cell is not None:
        zone[ids == no_zone_cell] = 0  # no PVCZ land point within the limit
    pd.DataFrame(
        {
            "cell_id": ids,
            "dist_sub_km": dist_grid,
            "dist_road_km": dist_road,
            "pvcz_zone": zone,
            "elevation_m": np.linspace(
                100.0, 3500.0, n_cells
            ),  # the top fifth lies above the 3000 m of the wind sensitivity (OQ-058)
        }
    ).to_parquet(candidates_path)
    forcing_path = root / "forcing.parquet"
    pd.concat(forcing, ignore_index=True).to_parquet(forcing_path)
    return potential_path, candidates_path, forcing_path


def _stage(tmp_path, tech, restrictive_drop=(), **kw):
    """The directory layout `build_lcoe` reads, from small tables for the ZZZ values of `tech`."""
    registry = load_technologies(TECHNOLOGIES)
    zzz = getattr(load_parameters(PARAMETERS).countries["ZZZ"].technologies, tech)
    connection = load_parameters(PARAMETERS).countries["ZZZ"].connection
    resolved = resolve_technology_costs("ZZZ", tech, registry.technologies[tech], zzz, connection)
    potential, candidates, forcing = _write_inputs(tmp_path / "raw", resolved, **kw)
    pdir, cdir, kdir = tmp_path / "potential", tmp_path / "candidates", tmp_path / "climate"
    for d in (pdir, cdir, kdir):
        d.mkdir()
    potential.replace(pdir / f"potential_{tech}__central__0p05.parquet")
    candidates.replace(cdir / f"candidates_{tech}__central__0p05.parquet")
    # the other land scenarios: the same tables, the restrictive one without the cells in `restrictive_drop`
    central = pd.read_parquet(pdir / f"potential_{tech}__central__0p05.parquet")
    meta = pq.read_schema(pdir / f"potential_{tech}__central__0p05.parquet").metadata
    for scenario in ("restrictive", "permissive"):
        keep = ~central["cell_id"].isin(restrictive_drop if scenario == "restrictive" else ())
        write_table(
            central[keep].reset_index(drop=True),
            pdir / f"potential_{tech}__{scenario}__0p05.parquet",
            schema_version=POTENTIAL_TABLE_SCHEMA_VERSION,
            row_model=PotentialRow,
            extra_metadata={POTENTIAL_KEY: meta[POTENTIAL_KEY.encode()].decode()},
        )
        shutil.copy(
            cdir / f"candidates_{tech}__central__0p05.parquet",
            cdir / f"candidates_{tech}__{scenario}__0p05.parquet",
        )
    forcing.replace(kdir / "forcing__0p05.parquet")
    (kdir / "members__0p05.yaml").write_text(
        yaml.safe_dump({"members": [{"member": m} for m in MEMBERS]}), encoding="utf-8"
    )
    return {"potential_dir": pdir, "candidates_dir": cdir, "climate_dir": kdir}


def _run(tmp_path, tech, gb=1.0, **kw):
    dirs = _stage(tmp_path, tech, **kw)
    registry = load_technologies(TECHNOLOGIES)
    zzz = load_parameters(PARAMETERS).countries["ZZZ"]
    out = tmp_path / "out"
    result = build_lcoe(
        "ZZZ", registry, zzz, [tech], max_batch_gb=gb,
        out_dir=out, **dirs,
    )  # fmt: skip
    return result.technologies[tech], out


def _bounds(resolved, zone):
    """The degradation bounds of a cell: the pair of its PV zone (zones above T7 take T7) or the single pair of wind."""
    model = resolved.group3.degradation
    if model.by_zone is None:
        return model.single
    return model.by_zone[min(int(zone), 7)]


def _hand_lcoe(p, dist_sub, dist_road, e_year1, s, d_bounds=(0.0, 0.0)):
    """M-F6-01 and Group 3 written out year by year with plain floats, independent of the kernel module."""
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


# -- the nominal LCOE of the other land scenarios (D-F6-018) -----------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("tech", TECHS)
def test_the_other_land_scenarios_get_a_nominal_lcoe_table_with_no_draws(tmp_path, tech):
    """The restrictive and permissive scenarios carry `lcoe_nominal` only; for a cell they share with the central scenario it is the central nominal."""
    dropped = (101, 107)
    dirs = _stage(tmp_path, tech, restrictive_drop=dropped)
    registry = load_technologies(TECHNOLOGIES)
    zzz = load_parameters(PARAMETERS).countries["ZZZ"]
    out = tmp_path / "out"
    result = build_lcoe(
        "ZZZ", registry, zzz, [tech], max_batch_gb=1.0,
        out_dir=out, **dirs,
    )  # fmt: skip
    entry = result.technologies[tech]
    assert set(entry.lcoe_nominal_scenarios) == {"restrictive", "permissive"}
    central = (
        pd.read_parquet(entry.lcoe_summary).astype({"member": str}).set_index(["cell_id", "member"])
    )
    for scenario, path in entry.lcoe_nominal_scenarios.items():
        assert path.name == f"lcoe_nominal_{tech}__{scenario}__0p05.parquet"
        table = pd.read_parquet(path).astype({"member": str})
        assert list(table.columns) == ["cell_id", "member", "lcoe_nominal"]  # no statistic, no draw
        expect = central.reset_index()
        if scenario == "restrictive":
            expect = expect[~expect["cell_id"].isin(dropped)]
        assert len(table) == len(expect)
        merged = table.merge(expect, on=["cell_id", "member"], suffixes=("", "_central"))
        assert len(merged) == len(table)
        np.testing.assert_allclose(
            merged["lcoe_nominal"], merged["lcoe_nominal_central"], rtol=1e-13
        )
    assert not (
        set(dropped) & set(pd.read_parquet(entry.lcoe_nominal_scenarios["restrictive"])["cell_id"])
    )


@pytest.mark.unit
def test_a_missing_table_of_another_land_scenario_is_refused_before_the_run(tmp_path):
    dirs = _stage(tmp_path, "wind")
    (dirs["potential_dir"] / "potential_wind__permissive__0p05.parquet").unlink()
    registry = load_technologies(TECHNOLOGIES)
    zzz = load_parameters(PARAMETERS).countries["ZZZ"]
    with pytest.raises(FileNotFoundError, match="permissive"):
        build_lcoe(
            "ZZZ", registry, zzz, ["wind"], max_batch_gb=1.0,
            out_dir=tmp_path / "out", **dirs,
        )  # fmt: skip


@pytest.mark.unit
def test_cells_per_block_follows_the_budget_and_never_falls_below_one():
    assert cells_per_block(1.0, 20) == int(1e9 // (4 * 8 * 20))
    assert cells_per_block(1e-9, 20) == 1
    with pytest.raises(LcoeInputError):
        cells_per_block(0.0, 20)


def _random_cells_and_scenarios(n_cells, seed=3):
    """Random cells and a 17-row scenario block (the rows are arbitrary: they test the blocking, not the economics)."""
    rng = np.random.default_rng(seed)
    cells = CellInputs(
        p_mw=rng.uniform(10, 300, n_cells),
        dist_sub_km=rng.uniform(0, 100, n_cells),
        dist_road_km=rng.uniform(0, 20, n_cells),
        energy_mwh=rng.uniform(1e4, 9e5, n_cells),
        energy_offset=np.ones(n_cells),
        energy_slope=np.zeros(n_cells),
        degradation_low=np.zeros(n_cells),
        degradation_high=np.full(n_cells, 0.01),
    )
    n = 17

    def draw(n_rows):
        return SampleInputs(
            capex_usd_per_kw=rng.uniform(800, 1200, n_rows),
            opex_fixed_frac=rng.uniform(0.02, 0.06, n_rows),
            opex_var_usd_per_mwh=np.full(n_rows, 2.0),
            lifetime_years=rng.integers(15, 26, n_rows).astype(float),
            discount_rate=rng.uniform(0.03, 0.08, n_rows),
            degradation_weight=rng.uniform(0.0, 1.0, n_rows),
            line_cost_usd_per_km=rng.uniform(5e4, 1.5e5, n_rows),
            bay_cost_usd=rng.uniform(1e6, 3e6, n_rows),
            road_cost_usd_per_km=rng.uniform(2.5e4, 7.5e4, n_rows),
            tortuosity_grid=rng.uniform(1.2, 1.3, n_rows),
            tortuosity_road=rng.uniform(1.2, 1.3, n_rows),
            reference_project_mw=np.full(n_rows, 100.0),
            transmission_loss_per_km=np.zeros(n_rows),
            energy_parameter=np.ones(n_rows),
        )

    return cells, draw(n), draw(3)


@pytest.mark.unit
@pytest.mark.parametrize("block", [1, 7, 53, 10_000])
def test_the_scenario_lcoe_does_not_depend_on_the_block_size(block):
    """The cell block size changes the memory, never the numbers."""
    cells, scenarios, cf = _random_cells_and_scenarios(53)

    def collect(size):
        main, side = np.empty((len(cells), 17)), np.empty((len(cells), 3))
        for window, lcoe, lcoe_cf in iter_member_blocks(cells, scenarios, cf, size):
            main[window], side[window] = lcoe, lcoe_cf
        return main, side

    whole, chunked = collect(10_000), collect(block)
    for a, b in zip(whole, chunked, strict=True):
        np.testing.assert_allclose(b, a, rtol=1e-13)


@pytest.mark.unit
def test_the_peak_memory_of_the_scenario_blocks_respects_the_block_budget():
    """A-10, D-F6-005: with a 1 MB budget the allocations of the loop stay below it, far below the whole cells-by-scenarios array."""
    n_cells = 40_000
    cells, scenarios, cf = _random_cells_and_scenarios(n_cells)
    budget_gb = 0.001
    block = cells_per_block(budget_gb, 17)
    assert block == int(budget_gb * 1e9 // (4 * 8 * 17))
    whole_bytes = n_cells * 17 * 8
    tracemalloc.start()
    try:
        base = tracemalloc.get_traced_memory()[0]
        tracemalloc.reset_peak()
        for _ in iter_member_blocks(cells, scenarios, cf, block):
            pass
        peak = tracemalloc.get_traced_memory()[1] - base
    finally:
        tracemalloc.stop()
    assert peak <= budget_gb * 1e9, f"peak {peak} B over the {budget_gb * 1e9:.0f} B budget"
    assert peak < whole_bytes / 3


# -- one summary row recomputed by hand (M-F6-01, V-03) ----------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("tech", TECHS)
def test_a_summary_row_is_reproduced_by_recomputing_the_kernel_by_hand(tmp_path, tech):
    """S00, S15, S16, the eight swings and the residual of one row, from plain year-by-year arithmetic on the stored scenario vectors."""
    result, _out = _run(tmp_path, tech)
    summary = pd.read_parquet(result.lcoe_summary)
    scenarios = pd.read_parquet(result.lcoe_scenarios).set_index("scenario_id")
    potential = pd.read_parquet(
        tmp_path / "potential" / f"potential_{tech}__central__0p05.parquet"
    ).astype({"member": str})
    candidates = pd.read_parquet(
        tmp_path / "candidates" / f"candidates_{tech}__central__0p05.parquet"
    ).set_index("cell_id")
    registry = load_technologies(TECHNOLOGIES)
    zzz = _tech_params(load_parameters(PARAMETERS), "ZZZ", tech)
    resolved = resolve_technology_costs(
        "ZZZ", tech, registry.technologies[tech], zzz, load_parameters(PARAMETERS).countries["ZZZ"].connection
    )
    cell, member = 117, "m_b"
    prow = potential[(potential.cell_id == cell) & (potential.member == member)].iloc[0]
    dg, dr = candidates.loc[cell, "dist_sub_km"], candidates.loc[cell, "dist_road_km"]
    bounds = _bounds(resolved, candidates.loc[cell, "pvcz_zone"])

    def lcoe_of(sid):
        s = {k: float(scenarios.loc[sid, k]) for k in resolved.nominal if k in scenarios.columns}
        return _hand_lcoe(prow.P_MW, dg, dr, prow.E_MWh, s, bounds)  # the energy parameter is nominal in every cost scenario

    row = summary[(summary.cell_id == cell) & (summary.member == member)].iloc[0]
    assert row.lcoe_nominal == pytest.approx(lcoe_of("S00"), rel=1e-11)
    assert row.lcoe_envelope_low == pytest.approx(lcoe_of("S15"), rel=1e-11)
    assert row.lcoe_envelope_high == pytest.approx(lcoe_of("S16"), rel=1e-11)
    one = scenarios[scenarios["kind"] == "one_at_a_time"]
    total = 0.0
    for p in SCENARIO_PARAMETERS:
        rows = one[one["parameter"] == p.key]
        favorable = lcoe_of(rows[rows["side"] == "favorable"].index[0]) if (rows["side"] == "favorable").any() else lcoe_of("S00")
        swing = lcoe_of(rows[rows["side"] == "adverse"].index[0]) - favorable
        assert row[p.swing] == pytest.approx(swing, rel=1e-9, abs=1e-9)
        total += swing
    assert row.interaction_residual == pytest.approx(
        (lcoe_of("S16") - lcoe_of("S15")) - total, rel=1e-6, abs=1e-7
    )
    assert row.n_nonfinite == 0


@pytest.mark.unit
@pytest.mark.parametrize("tech", TECHS)
def test_nominal_lcoe_equals_the_direct_lcoe_of_the_f5_table_and_the_rescale_is_one_there(
    tmp_path, tech
):
    """V-03: at `s0` the rescale factor is 1, so `lcoe_nominal` is the LCOE of the stored F5 energy."""
    result, _ = _run(tmp_path, tech)
    summary = pd.read_parquet(result.lcoe_summary).astype({"member": str})
    potential = pd.read_parquet(
        tmp_path / "potential" / f"potential_{tech}__central__0p05.parquet"
    ).astype({"member": str})
    candidates = pd.read_parquet(
        tmp_path / "candidates" / f"candidates_{tech}__central__0p05.parquet"
    ).set_index("cell_id")
    registry = load_technologies(TECHNOLOGIES)
    resolved = resolve_technology_costs(
        "ZZZ",
        tech,
        registry.technologies[tech],
        _tech_params(load_parameters(PARAMETERS), "ZZZ", tech),
        load_parameters(PARAMETERS).countries["ZZZ"].connection,
    )
    merged = summary.merge(potential, on=["cell_id", "member"], validate="one_to_one")
    for _, r in merged.sample(12, random_state=1).iterrows():
        direct = _hand_lcoe(
            r.P_MW,
            candidates.loc[r.cell_id, "dist_sub_km"],
            candidates.loc[r.cell_id, "dist_road_km"],
            r.E_MWh,
            dict(resolved.nominal),
            _bounds(resolved, candidates.loc[r.cell_id, "pvcz_zone"]),
        )
        assert r.lcoe_nominal == pytest.approx(direct, rel=1e-11)


@pytest.mark.unit
def test_rescale_terms_reproduce_the_f5_rescale_functions_and_are_one_at_the_nominal_value():
    d_t = np.array([0.0, 1.0, 2.5, 4.0])
    cf = np.array([0.2, 0.25, 0.3, 0.35])
    offset, slope = solar_rescale_terms(d_t, -0.005)
    for gamma in (-0.007, -0.005, -0.003):
        np.testing.assert_allclose(
            cf * (offset + slope * gamma), rescale_cf_solar(cf, d_t, -0.005, gamma), rtol=1e-14
        )
    np.testing.assert_allclose(offset + slope * -0.005, 1.0, rtol=1e-14)
    offset, slope = wind_rescale_terms(4, 0.9)
    for eta in (0.8, 0.9, 0.95):
        np.testing.assert_allclose(
            cf * (offset + slope * eta), rescale_cf_wind(cf, 0.9, eta), rtol=1e-14
        )
    np.testing.assert_allclose(offset + slope * 0.9, 1.0, rtol=1e-14)


# -- scenarios, determinism, what is persisted ----------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("tech", TECHS)
def test_the_scenario_table_is_nominal_first_inside_the_ranges_and_deterministic(tmp_path, tech):
    result, _ = _run(tmp_path / "a", tech)
    scenarios = pd.read_parquet(result.lcoe_scenarios)
    registry = load_technologies(TECHNOLOGIES)
    zzz = _tech_params(load_parameters(PARAMETERS), "ZZZ", tech)
    connection = load_parameters(PARAMETERS).countries["ZZZ"].connection
    resolved = resolve_technology_costs("ZZZ", tech, registry.technologies[tech], zzz, connection)
    ranges = {r.name: r for r in resolved.ranges}
    assert scenarios["scenario_id"].iloc[0] == "S00" and scenarios["scenario_id"].iloc[-2:].tolist() == ["S15", "S16"]
    for key in SCENARIO_KEYS:
        assert scenarios.loc[0, key] == ranges[key].nominal
        assert scenarios[key].between(ranges[key].low, ranges[key].high).all()
    assert (scenarios["lifetime_years"] == scenarios["lifetime_years"].round()).all()
    assert result.n_scenarios == len(scenarios)
    again, _ = _run(tmp_path / "b", tech)
    pd.testing.assert_frame_equal(scenarios, pd.read_parquet(again.lcoe_scenarios))
    pd.testing.assert_frame_equal(pd.read_parquet(result.lcoe_summary), pd.read_parquet(again.lcoe_summary))
    pd.testing.assert_frame_equal(pd.read_parquet(result.lcoe_cf_sensitivity), pd.read_parquet(again.lcoe_cf_sensitivity))


@pytest.mark.unit
def test_the_files_the_metadata_and_the_schema_version_of_the_run(tmp_path):
    result, out = _run(tmp_path, "wind")
    assert sorted(p.name for p in out.iterdir()) == [
        "lcoe_cf_sensitivity_wind__0p05.parquet",
        "lcoe_nominal_wind__permissive__0p05.parquet",
        "lcoe_nominal_wind__restrictive__0p05.parquet",
        "lcoe_scenarios_wind__0p05.parquet",
        "lcoe_summary_wind__0p05.parquet",
        "supply_curve_wind__0p05.parquet",
    ]
    summary = pq.read_table(result.lcoe_summary)
    assert summary.column_names == [
        "cell_id", "member", "lcoe_nominal", "lcoe_envelope_low", "lcoe_envelope_high", *SWING_COLUMNS,
        "interaction_residual", "n_nonfinite",
    ]  # fmt: skip
    assert summary.num_rows == 30 * len(MEMBERS) == result.n_rows  # one row per cell-member
    assert summary.schema.metadata[b"geofrea_schema_version"] == b"2.0"
    meta = json.loads(summary.schema.metadata[PROVENANCE_KEY.encode()])
    assert meta["c3_applied"] is False and meta["price_base_year_usd"] == 2024
    assert "seed" not in meta and "n_samples" not in meta and "quantiles" not in meta
    assert meta["scenarios"][0] == "S00" and "S15" in meta["scenarios"] and "percentile" in meta["envelope"]
    assert all(c["holds"] for c in meta["envelope_conditions"].values() if c["blocking"])
    assert not list(out.glob("*.partial"))


@pytest.mark.unit
@pytest.mark.parametrize("tech", TECHS)
def test_the_cf_sensitivity_is_a_separate_table_with_the_ends_of_the_energy_parameter(tmp_path, tech):
    """D4: gamma or eta_loss move the capacity factor only in `lcoe_cf_sensitivity`; the cost envelope keeps them at the central value."""
    result, _ = _run(tmp_path, tech)
    cf = pd.read_parquet(result.lcoe_cf_sensitivity)
    summary = pd.read_parquet(result.lcoe_summary)
    assert list(cf.columns) == ["cell_id", "member", "lcoe_nominal", "cf_nominal", "cf_at_x_min", "cf_at_x_max", "lcoe_at_x_min", "lcoe_at_x_max"]
    np.testing.assert_allclose(cf["lcoe_nominal"], summary["lcoe_nominal"], rtol=1e-13)
    meta = json.loads(pq.read_schema(result.lcoe_cf_sensitivity).metadata[b"geofrea_cf_sensitivity"])
    registry = load_technologies(TECHNOLOGIES)
    zzz = _tech_params(load_parameters(PARAMETERS), "ZZZ", tech)
    resolved = resolve_technology_costs("ZZZ", tech, registry.technologies[tech], zzz, load_parameters(PARAMETERS).countries["ZZZ"].connection)
    x = {r.name: r for r in resolved.ranges}[resolved.energy_key]
    assert meta == {"energy_parameter": resolved.energy_key, "x_min": x.low, "x_nominal": x.nominal, "x_max": x.high}
    moving = cf[cf["member"].astype(str) != "m0"]  # the solar energy at m0 (dT = 0) does not depend on gamma
    assert ((moving["lcoe_at_x_min"] != moving["lcoe_nominal"]) | (moving["lcoe_at_x_max"] != moving["lcoe_nominal"])).all()
    assert (moving["cf_at_x_min"] != moving["cf_at_x_max"]).all()
    scenarios = pd.read_parquet(result.lcoe_scenarios)
    assert scenarios["energy_parameter"].nunique() == 1 and scenarios.loc[0, "energy_parameter"] == x.nominal


@pytest.mark.unit
def test_a_masked_cell_member_has_no_row_in_any_f6_table(tmp_path):
    result, _ = _run(tmp_path, "solar", drop={(105, "m_a"), (110, "m_b")})
    summary = pd.read_parquet(result.lcoe_summary).astype({"member": str})
    assert len(summary) == 30 * 3 - 2
    assert summary[(summary.cell_id == 105) & (summary.member == "m_a")].empty
    supply = pd.read_parquet(result.supply_curve).astype({"member": str})
    assert (
        len(supply[supply.member == "m_a"]) == 29
        and 105 not in supply[supply.member == "m_a"].cell_id.tolist()
    )


@pytest.mark.unit
def test_zero_energy_gives_infinite_lcoe_a_persisted_count_and_leaves_other_cells_alone(tmp_path):
    """D-F6-007: the cell is not an error; every scenario is `+inf`, the swings and the residual are NaN, the count is the number of scenarios."""
    result, _ = _run(tmp_path, "wind", zero_energy_cell=104)
    summary = pd.read_parquet(result.lcoe_summary).astype({"member": str})
    row = summary[(summary.cell_id == 104) & (summary.member == "m_a")].iloc[0]
    assert np.isposinf([row.lcoe_nominal, row.lcoe_envelope_low, row.lcoe_envelope_high]).all()
    assert row.n_nonfinite == result.n_scenarios and row[list(SWING_COLUMNS)].isna().all() and np.isnan(row.interaction_residual)
    others = summary.drop(row.name)
    assert np.isfinite(others.drop(columns=["member"])).all().all()
    assert (others["n_nonfinite"] == 0).all()
    assert result.n_nonfinite_nominal == 1 and result.n_nonfinite_scenarios == result.n_scenarios


@pytest.mark.unit
def test_supply_curve_orders_cells_by_nominal_lcoe_with_cumulative_totals(tmp_path):
    result, _ = _run(tmp_path, "solar")
    supply = pd.read_parquet(result.supply_curve).astype({"member": str})
    summary = pd.read_parquet(result.lcoe_summary).astype({"member": str})
    potential = pd.read_parquet(tmp_path / "potential" / "potential_solar__central__0p05.parquet").astype(
        {"member": str}
    )
    for member, curve in supply.groupby("member"):
        assert curve["rank"].tolist() == list(range(1, 31))
        assert curve["lcoe_nominal"].is_monotonic_increasing
        nominal = summary[summary.member == member].set_index("cell_id")["lcoe_nominal"]
        pm = potential[potential.member == member].set_index("cell_id")
        np.testing.assert_allclose(curve["lcoe_nominal"], nominal.loc[curve.cell_id].to_numpy())
        np.testing.assert_allclose(curve["cum_P_GW"].iloc[-1] * 1e3, pm["P_MW"].sum(), rtol=1e-12)
        np.testing.assert_allclose(curve["cum_E_TWh"].iloc[-1] * 1e6, pm["E_MWh"].sum(), rtol=1e-12)
        assert (np.diff(curve["cum_P_GW"]) >= 0).all()


@pytest.mark.unit
def test_supply_curve_function_ties_by_cell_id_and_puts_infinite_last():
    curve = supply_curve(
        "m0",
        np.array([5, 3, 9, 4]),
        np.array([10.0, 10.0, np.inf, 8.0]),
        np.array([1000.0, 2000.0, 500.0, 100.0]),
        np.array([2e6, 1e6, 0.0, 3e6]),
    )
    assert curve["cell_id"].tolist() == [4, 3, 5, 9]
    assert curve["cum_P_GW"].tolist() == pytest.approx([0.1, 2.1, 3.1, 3.6])
    assert curve["cum_E_TWh"].tolist() == pytest.approx([3.0, 4.0, 6.0, 6.0])


# -- failures ---------------------------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("iso", ["BRA", "PRT", "IND"])
def test_real_countries_fail_loud_listing_only_the_group_3_costs_and_citing_oq_001(
    iso, registry, parameters, tmp_path
):
    """Groups 1, 2 and the degradation are recorded; F6 still lists exactly what is open (the unit costs of Group 3, OQ-001, and the price year
    of a cost that is still to be verified), before reading any input."""
    with pytest.raises(LcoeMissingInputError) as caught:
        build_lcoe(
            iso, registry, parameters.countries[iso], TECHS,
            max_batch_gb=1.0,
            potential_dir=tmp_path / "none", candidates_dir=tmp_path / "none",
            climate_dir=tmp_path / "none", out_dir=tmp_path / "out",
        )  # fmt: skip
    message = str(caught.value)
    connection = parameters.countries[iso].connection
    still_open = [n for n in ("line_cost_per_km", "bay_cost") if getattr(connection, n).value is None]
    assert connection.road_cost_excluded  # COMMAND 85: no sourced road cost, the central scenario bills none
    assert not still_open  # COMMAND 86: every cost has a value and a year
    assert "conversion to 2024 USD" in message  # the unit test has no conversion indices (they live in GEOFREA_DATA_DIR)
    for tech in TECHS:
        assert f"{tech}: road_cost_per_km" not in message  # an excluded road is not a missing item
        for name in ("line_cost_per_km", "bay_cost"):
            cost = getattr(connection, name)
            if cost.value is None:
                assert f"{tech}: {name} (no value, status to_be_sourced; OQ-001)" in message, name
            elif cost.price_year is None:
                assert f"{tech}: {name} price_year (null, status verify" in message, name
            else:
                assert f"{tech}: {name}" not in message, name
        assert f"{tech}: degradation" not in message  # the zone rates and the wind rate are recorded
        for recorded in ("capex_usd_per_kw", "opex_fixed_frac", "opex_var_usd_per_mwh", "lifetime_years"):
            assert f"{tech}: {recorded}" not in message, recorded
    assert "gamma" not in message and "eta_loss" not in message
    assert not (tmp_path / "out").exists()
    assert caught.value.missing and all(m.split(":")[0] in TECHS for m in caught.value.missing)


@pytest.mark.unit
def test_a_cost_price_year_other_than_2024_is_refused_listing_the_parameter(registry, parameters):
    zzz = parameters.countries["ZZZ"].model_copy(deep=True)
    zzz.technologies.wind.capex_usd_per_kw.price_year = 2020
    with pytest.raises(LcoeMissingInputError, match=r"capex_usd_per_kw price_year \(is 2020"):
        resolve_technology_costs(
            "ZZZ", "wind", registry.technologies["wind"], zzz.technologies.wind, zzz.connection
        )


@pytest.mark.unit
def test_a_range_outside_the_kernel_domain_is_refused_not_clipped(registry, parameters):
    zzz = parameters.countries["ZZZ"].model_copy(deep=True)
    zzz.technologies.wind.degradation_rate.range.max = 1.0
    zzz.technologies.wind.discount_rate.range.min = -0.01
    zzz.technologies.wind.lifetime_years.range.min = 0.0
    with pytest.raises(LcoeMissingInputError) as caught:
        resolve_technology_costs(
            "ZZZ", "wind", registry.technologies["wind"], zzz.technologies.wind, zzz.connection
        )
    text = str(caught.value)
    assert "degradation outside [0, 1)" in text
    assert "negative discount rate" in text and "lifetime below one year" in text


@pytest.mark.unit
def test_a_stale_f5_table_is_refused(tmp_path):
    dirs = _stage(tmp_path, "solar")
    path = dirs["potential_dir"] / "potential_solar__central__0p05.parquet"
    table = pq.read_table(path)
    meta = dict(table.schema.metadata)
    meta[POTENTIAL_KEY.encode()] = json.dumps({"parameters": {"gamma": -0.0123}}).encode()
    pq.write_table(table.replace_schema_metadata(meta), path)
    registry = load_technologies(TECHNOLOGIES)
    with pytest.raises(LcoeInputError, match="rerun F5"):
        build_lcoe(
            "ZZZ", registry, load_parameters(PARAMETERS).countries["ZZZ"], ["solar"],
            max_batch_gb=1.0, out_dir=tmp_path / "out", **dirs,
        )  # fmt: skip
    assert not list((tmp_path / "out").glob("*.parquet"))


@pytest.mark.unit
def test_a_cell_missing_from_the_candidates_or_the_forcing_is_refused(tmp_path):
    dirs = _stage(tmp_path, "wind")
    cpath = dirs["candidates_dir"] / "candidates_wind__central__0p05.parquet"
    pd.read_parquet(cpath).query("cell_id != 110").to_parquet(cpath)
    registry = load_technologies(TECHNOLOGIES)
    with pytest.raises(LcoeInputError, match="not in candidates_wind__central"):
        build_lcoe(
            "ZZZ", registry, load_parameters(PARAMETERS).countries["ZZZ"], ["wind"],
            max_batch_gb=1.0, out_dir=tmp_path / "out", **dirs,
        )  # fmt: skip
    dirs = _stage(tmp_path / "again", "wind")
    fpath = dirs["climate_dir"] / "forcing__0p05.parquet"
    forcing = pd.read_parquet(fpath)
    forcing[~((forcing.cell_id == 111) & (forcing.member.astype(str) == "m_b"))].to_parquet(fpath)
    with pytest.raises(LcoeInputError, match="forcing.parquet lacks"):
        build_lcoe(
            "ZZZ", registry, load_parameters(PARAMETERS).countries["ZZZ"], ["wind"],
            max_batch_gb=1.0, out_dir=tmp_path / "out2", **dirs,
        )  # fmt: skip


@pytest.mark.unit
def test_a_missing_f3_f4_or_f5_input_raises_file_not_found_after_the_parameter_check(
    tmp_path, registry, parameters
):
    with pytest.raises(FileNotFoundError, match="F6 input missing"):
        build_lcoe(
            "ZZZ", registry, parameters.countries["ZZZ"], ["wind"],
            max_batch_gb=1.0,
            potential_dir=tmp_path / "x", candidates_dir=tmp_path / "x", climate_dir=tmp_path / "x",
            out_dir=tmp_path / "out",
        )  # fmt: skip


@pytest.mark.unit
def test_a_failed_run_leaves_no_table_that_looks_complete(tmp_path):
    """The writers drop their partial files on an error (A-09): a capacity factor above 1 under the sampled `eta_loss`."""
    dirs = _stage(tmp_path, "wind")
    path = dirs["potential_dir"] / "potential_wind__central__0p05.parquet"
    table = pd.read_parquet(path)
    table.loc[table.index[3], "CF"] = 0.999  # times eta_max / eta_nominal > 1
    meta = pq.read_schema(path).metadata
    write_table(
        table, path, schema_version=POTENTIAL_TABLE_SCHEMA_VERSION, row_model=PotentialRow,
        extra_metadata={POTENTIAL_KEY: meta[POTENTIAL_KEY.encode()].decode()},
    )  # fmt: skip
    registry = load_technologies(TECHNOLOGIES)
    out = tmp_path / "out"
    with pytest.raises(LcoeInputError, match="capacity factor above 1"):
        build_lcoe(
            "ZZZ", registry, load_parameters(PARAMETERS).countries["ZZZ"], ["wind"],
            max_batch_gb=1.0, out_dir=out, **dirs,
        )  # fmt: skip
    assert not list(out.glob("*.parquet")) and not list(out.glob("*.partial"))


# -- the streaming writer ------------------------------------------------------------------------------------


@pytest.mark.unit
def test_table_writer_appends_chunks_validates_them_and_names_the_file_only_on_success(tmp_path):
    from geofrea.lcoe_modeling.table_schemas import LcoeSummaryRow

    frame = pd.DataFrame(
        {
            "cell_id": [1, 2],
            "member": ["m0", "m0"],
            "lcoe_nominal": [1.0, 2.0],
            "lcoe_envelope_low": [0.9, 1.8],
            "lcoe_envelope_high": [1.1, 2.2],
            **{c: [0.1, 0.2] for c in SWING_COLUMNS},
            "interaction_residual": [0.0, 0.0],
            "n_nonfinite": [0, 0],
        }
    )
    path = tmp_path / "t.parquet"
    with TableWriter(path, schema_version="9.9", row_model=LcoeSummaryRow) as writer:
        writer.write(frame)
        writer.write(frame.assign(cell_id=[3, 4]))
        assert not path.exists() and path.with_name("t.parquet.partial").exists()
    assert pq.read_table(path).num_rows == 4
    assert pq.read_schema(path).metadata[b"geofrea_schema_version"] == b"9.9"
    broken = tmp_path / "b.parquet"
    with (
        pytest.raises(RuntimeError, match="boom"),
        TableWriter(broken, schema_version="1", row_model=LcoeSummaryRow) as writer,
    ):
        writer.write(frame)
        raise RuntimeError("boom")
    assert not broken.exists() and not broken.with_name("b.parquet.partial").exists()
    with (
        pytest.raises(TableSchemaError),
        TableWriter(tmp_path / "c.parquet", schema_version="1", row_model=LcoeSummaryRow) as writer,
    ):
        writer.write(frame.drop(columns=["lcoe_envelope_high"]))


@pytest.mark.unit
def test_table_writer_without_rows_needs_an_empty_frame(tmp_path):
    from geofrea.lcoe_modeling.pipeline import _empty_summary_frame
    from geofrea.lcoe_modeling.table_schemas import LcoeSummaryRow

    with (
        pytest.raises(TableSchemaError, match="no rows written"),
        TableWriter(tmp_path / "x.parquet", schema_version="1", row_model=LcoeSummaryRow),
    ):
        pass
    with TableWriter(
        tmp_path / "y.parquet",
        schema_version="1",
        row_model=LcoeSummaryRow,
        empty_frame=_empty_summary_frame(),
    ):
        pass
    assert pq.read_table(tmp_path / "y.parquet").num_rows == 0


# -- code hygiene ---------------------------------------------------------------------------------------------


@pytest.mark.unit
def test_no_technology_name_appears_in_lcoe_modeling(registry):
    """A-04: F6 code contains no technology names; a string literal or identifier equal to a registry key fails the test."""
    names = set(registry.technologies)
    offenders = []
    for path in sorted((REPO / "src" / "geofrea" / "lcoe_modeling").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value.strip().lower() in names
            ):
                offenders.append((path.name, node.lineno, node.value))
            if isinstance(node, ast.Name | ast.Attribute):
                ident = node.id if isinstance(node, ast.Name) else node.attr
                if ident.lower() in names:
                    offenders.append((path.name, node.lineno, ident))
    assert not offenders, offenders


@pytest.mark.unit
def test_lcoe_dir_is_under_the_phase_outputs(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOFREA_DATA_DIR", str(tmp_path))
    assert lcoe_dir("ZZZ") == tmp_path / "outputs" / "ZZZ" / "lcoe_modeling" / "data"


# -- the altitude sensitivity and the members of a technology (OQ-058, M-F4-06) -----------------------------


@pytest.mark.unit
def test_a_technology_with_an_altitude_sensitivity_also_gets_the_supply_curve_without_the_cells_above_it(
    tmp_path,
):
    dirs = _stage(tmp_path, "wind")
    registry = load_technologies(TECHNOLOGIES)
    zzz = load_parameters(PARAMETERS).countries["ZZZ"]
    result = build_lcoe(
        "ZZZ", registry, zzz, ["wind"], max_batch_gb=1.0,
        out_dir=tmp_path / "out", elevation_sensitivity={"wind": 3000.0, "solar": None}, **dirs,
    )  # fmt: skip
    entry = result.technologies["wind"]
    below = pd.read_parquet(entry.supply_curve_below_elevation_sensitivity)
    central = pd.read_parquet(entry.supply_curve)
    assert (
        entry.supply_curve_below_elevation_sensitivity.name
        == "supply_curve_wind__below_3000m__0p05.parquet"
    )
    elevation = pd.read_parquet(
        dirs["candidates_dir"] / "candidates_wind__central__0p05.parquet"
    ).set_index("cell_id")["elevation_m"]
    kept = set(elevation.index[elevation <= 3000.0])
    assert 0 < len(kept) < len(elevation)
    assert set(below["cell_id"]) == kept and set(central["cell_id"]) == set(elevation.index)
    # the same nominal LCOE per member and cell, only fewer cells, and the cumulative columns start again from the cheapest kept cell
    merged = below.merge(central, on=["member", "cell_id"], suffixes=("", "_central"))
    assert (
        len(merged) == len(below)
        and (merged["lcoe_nominal"] == merged["lcoe_nominal_central"]).all()
    )
    for _, curve in below.groupby("member"):
        assert (curve["rank"] == range(1, len(curve) + 1)).all() and curve[
            "cum_E_TWh"
        ].is_monotonic_increasing
    assert (tmp_path / "out" / "supply_curve_wind__0p05.parquet").is_file()
    # without the argument no second curve is written (solar has no sensitivity)
    solar_dirs = _stage(tmp_path / "s", "solar")
    solar = build_lcoe(
        "ZZZ", registry, zzz, ["solar"], max_batch_gb=1.0,
        out_dir=tmp_path / "out_solar", elevation_sensitivity={"wind": 3000.0, "solar": None}, **solar_dirs,
    )  # fmt: skip
    assert solar.technologies["solar"].supply_curve_below_elevation_sensitivity is None


@pytest.mark.unit
def test_f6_computes_only_the_members_that_carry_the_channels_of_the_technology(tmp_path):
    """A member without the wind channel has no F5 wind rows and is not a member of the wind LCOE; solar keeps it."""
    no_wind = "m_a"
    every_cell = tuple((c, no_wind) for c in range(100, 130))
    wind_dirs = _stage(tmp_path / "w", "wind", drop=every_cell)
    solar_dirs = _stage(tmp_path / "s", "solar")
    members = [
        {
            "member": m,
            "channels": {
                "resource_rsds": True,
                "resource_tas": True,
                "resource_wind": m != no_wind,
            },
        }
        for m in MEMBERS
    ]
    for dirs in (wind_dirs, solar_dirs):
        (dirs["climate_dir"] / "members__0p05.yaml").write_text(
            yaml.safe_dump({"members": members}), encoding="utf-8"
        )
    registry = load_technologies(TECHNOLOGIES)
    zzz = load_parameters(PARAMETERS).countries["ZZZ"]
    wind = build_lcoe("ZZZ", registry, zzz, ["wind"], max_batch_gb=1.0, out_dir=tmp_path / "ow", **wind_dirs)  # fmt: skip
    solar = build_lcoe("ZZZ", registry, zzz, ["solar"], max_batch_gb=1.0, out_dir=tmp_path / "os", **solar_dirs)  # fmt: skip
    assert wind.technologies["wind"].n_members == len(MEMBERS) - 1
    assert solar.technologies["solar"].n_members == len(MEMBERS)
    assert no_wind not in set(pd.read_parquet(wind.technologies["wind"].lcoe_summary)["member"])
    assert no_wind in set(pd.read_parquet(solar.technologies["solar"].lcoe_summary)["member"])


@pytest.mark.unit
def test_cells_with_a_missing_distance_or_zone_are_left_out_and_counted(tmp_path):
    """Group 3: a cell with a NaN distance, or (PV) no thermal zone, has no LCOE row and is counted; it is never given a zero connection cost."""
    clean, _ = _run(tmp_path / "clean", "solar")
    result, _ = _run(tmp_path / "holes", "solar", nan_distance_cell=105, no_zone_cell=110)
    summary = pd.read_parquet(result.lcoe_summary)
    assert not {105, 110} & set(summary["cell_id"])
    assert result.n_excluded_cell_members == 2 * len(MEMBERS)
    assert clean.n_excluded_cell_members == 0
    assert result.n_rows == clean.n_rows - 2 * len(MEMBERS)
    assert np.isfinite(summary["lcoe_nominal"]).all()
    # the cells that remain keep their values: the same draws and the same inputs
    kept = pd.read_parquet(clean.lcoe_summary)
    kept = kept[~kept["cell_id"].isin([105, 110])].reset_index(drop=True)
    pd.testing.assert_series_equal(
        kept["lcoe_nominal"], summary["lcoe_nominal"].reset_index(drop=True), check_names=False
    )


@pytest.mark.unit
def test_wind_does_not_need_the_zone_so_a_cell_without_one_stays(tmp_path):
    result, _ = _run(tmp_path / "wind", "wind", no_zone_cell=110)
    assert result.n_excluded_cell_members == 0
    assert 110 in set(pd.read_parquet(result.lcoe_summary)["cell_id"])


# -- COMMAND 98: a member is the unit of resume ------------------------------------------------------------------


class _PowerLoss(BaseException):  # like a Ctrl+C or a kill: not an Exception
    pass


def _build_twice(tmp_path, tech, name, dirs, **kw):
    registry = load_technologies(TECHNOLOGIES)
    zzz = load_parameters(PARAMETERS).countries["ZZZ"]
    return build_lcoe(
        "ZZZ", registry, zzz, [tech], max_batch_gb=1.0,
        out_dir=tmp_path / name, elevation_sensitivity={"wind": 3000.0, "solar": None}, **dirs, **kw,
    )  # fmt: skip


def _fail_at_member(monkeypatch, pipeline, at_call):
    """Make the `at_call`-th member (counting those computed in this run) raise a `_PowerLoss`; the list holds the members computed."""
    real = pipeline.iter_member_blocks
    computed: list[int] = []

    def spy(*args, **kwargs):
        computed.append(len(computed) + 1)
        if at_call is not None and len(computed) == at_call:
            raise _PowerLoss
        yield from real(*args, **kwargs)

    monkeypatch.setattr(pipeline, "iter_member_blocks", spy)
    return computed


def _same_tables(a: Path, b: Path) -> None:
    from geofrea.core.content_hash import content_hash

    names = sorted(p.name for p in a.glob("*.parquet"))
    assert names and names == sorted(p.name for p in b.glob("*.parquet"))
    for name in names:
        assert content_hash(a / name) == content_hash(b / name), name


@pytest.mark.parametrize("tech", TECHS)
def test_an_interruption_between_members_resumes_to_the_continuous_tables(tmp_path, monkeypatch, tech):
    from geofrea.lcoe_modeling import pipeline

    dirs = _stage(tmp_path, tech)
    _build_twice(tmp_path, tech, "continuous", dirs)
    _fail_at_member(monkeypatch, pipeline, 3)
    with pytest.raises(_PowerLoss):
        _build_twice(tmp_path, tech, "a", dirs)
    monkeypatch.undo()
    computed = _fail_at_member(monkeypatch, pipeline, None)
    _build_twice(tmp_path, tech, "a", dirs)
    assert len(computed) == 1  # the two members that were done are not computed again
    _same_tables(tmp_path / "continuous", tmp_path / "a")
    assert not (tmp_path / "interim").exists() or not list((tmp_path / "interim").rglob("*_ckpt"))  # the store is gone


def test_two_interruptions_in_a_row_still_give_the_continuous_tables(tmp_path, monkeypatch):
    from geofrea.lcoe_modeling import pipeline

    dirs = _stage(tmp_path, "wind")
    _build_twice(tmp_path, "wind", "continuous", dirs)
    for at in (2, 2):  # the second run computes one more member (m_a) and is stopped on the next
        _fail_at_member(monkeypatch, pipeline, at)
        with pytest.raises(_PowerLoss):
            _build_twice(tmp_path, "wind", "x", dirs)
        monkeypatch.undo()
    _fail_at_member(monkeypatch, pipeline, None)
    _build_twice(tmp_path, "wind", "x", dirs)
    _same_tables(tmp_path / "continuous", tmp_path / "x")


def test_a_run_whose_members_are_all_stored_reads_no_input(tmp_path, monkeypatch):
    from geofrea.core.checkpoint import CheckpointStore
    from geofrea.lcoe_modeling import pipeline

    dirs = _stage(tmp_path, "wind")
    _build_twice(tmp_path, "wind", "continuous", dirs)
    monkeypatch.setattr(CheckpointStore, "clear", lambda self: None)  # the stop comes after the last member, before the cleanup
    _build_twice(tmp_path, "wind", "first", dirs)
    monkeypatch.undo()

    real_reader = pipeline.read_member_inputs

    def refuse_the_central_scenario(*args, **kwargs):
        if "__central" in kwargs["potential_path"].name:  # the other land scenarios have their own, unstored, tables
            raise AssertionError("an input was read although every member is stored")
        return real_reader(*args, **kwargs)

    monkeypatch.setattr(pipeline, "read_member_inputs", refuse_the_central_scenario)
    _build_twice(tmp_path, "wind", "second", dirs)
    _same_tables(tmp_path / "continuous", tmp_path / "second")


def test_a_cut_member_unit_is_computed_again_on_its_own(tmp_path, monkeypatch):
    from geofrea.lcoe_modeling import pipeline

    dirs = _stage(tmp_path, "wind")
    _build_twice(tmp_path, "wind", "continuous", dirs)
    _fail_at_member(monkeypatch, pipeline, 3)
    with pytest.raises(_PowerLoss):
        _build_twice(tmp_path, "wind", "a", dirs)
    monkeypatch.undo()
    victim = next((tmp_path).rglob("m0_supply.parquet"))
    victim.write_bytes(victim.read_bytes()[:40])
    computed = _fail_at_member(monkeypatch, pipeline, None)
    _build_twice(tmp_path, "wind", "a", dirs)
    assert len(computed) == 2  # m0 on its own and m_b; m_a comes from the store
    _same_tables(tmp_path / "continuous", tmp_path / "a")


def test_a_member_checkpoint_of_other_inputs_is_not_used(tmp_path, monkeypatch, caplog):
    import logging

    from geofrea.lcoe_modeling import pipeline

    dirs = _stage(tmp_path, "wind")
    _fail_at_member(monkeypatch, pipeline, 3)
    with pytest.raises(_PowerLoss):
        _build_twice(tmp_path, "wind", "a", dirs)
    monkeypatch.undo()
    potential = dirs["potential_dir"] / "potential_wind__central__0p05.parquet"
    table = pd.read_parquet(potential)
    meta = pq.read_schema(potential).metadata
    table["P_MW"] = table["P_MW"] * 1.0001  # another F5 table: the stored members were computed from this one's predecessor
    write_table(
        table, potential, schema_version=POTENTIAL_TABLE_SCHEMA_VERSION, row_model=PotentialRow,
        extra_metadata={POTENTIAL_KEY: meta[POTENTIAL_KEY.encode()].decode()},
    )  # fmt: skip
    computed = _fail_at_member(monkeypatch, pipeline, None)
    with caplog.at_level(logging.WARNING):
        _build_twice(tmp_path, "wind", "a", dirs)
    assert len(computed) == 3 and "another computation" in caplog.text
