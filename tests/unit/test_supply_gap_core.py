"""M2 (`supply_gap`) core: reference energy, energy variation, aggregates, scenarios, coverage, demand, H3 kernels.

Synthetic fixtures only: nothing here is an empirical result. Every expected number is computed by hand in the test.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from geofrea.supply_gap import kernels as K
from geofrea.supply_gap.config import SupplyGapConfig, load_config
from geofrea.supply_gap.contracts import (
    TABLE_COUNTRY,
    TABLE_COVERAGE,
    TABLE_DEMAND,
    TABLE_MEMBERS,
    TABLE_REGIONS,
    TABLE_SCENARIOS,
)
from geofrea.supply_gap.pipeline import SupplyGapError, build_supply_gap

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
CFG = load_config(REPO / "config" / "supply_gap.yaml")
GCMS = ("gfdl", "ipsl", "mpi", "mri", "ukesm")
SSPS = ("ssp126", "ssp370", "ssp585")
NA = "not_applicable"


def _unit(uid, tech, cap, region, status="operating", eligible=True, reason="eligible", **kw):
    return {
        "country": "AAA", "technology": tech, "gem_unit_id": uid, "status": status, "capacity_mw": cap, "region": region, "region_gid": f"g_{region}",
        "eligible": eligible, "eligibility": reason, "lat": kw.get("lat", 0.5), "lon": kw.get("lon", 10.5),
    }  # fmt: skip


def _members(uid, values, ghm=NA):
    """`values` maps (gcm, ssp) -> s; one row each."""
    return [
        {"gem_unit_id": uid, "ghm": ghm, "gcm": g, "ssp": s, "s": v} for (g, s), v in values.items()
    ]


def _all_members(s):
    return {(g, ss): s for g in GCMS for ss in SSPS}


def _world():
    """Solar: a 100 MW (west, S = -0.10, CF 0.20) and b 50 MW (east, S = +0.20, CF 0.30). Wind: c 40 MW (west, S = -0.05, CF 0.40).
    Planned: d solar construction 20 MW (east, S +0.10, CF 0.25); e wind pre-construction 30 MW (west, S -0.20, CF 0.35); f solar announced 10 MW (east, S 0.0, CF 0.2)."""
    units = pd.DataFrame(
        [
            _unit("a", "solar", 100.0, "west"),
            _unit("b", "solar", 50.0, "east"),
            _unit("c", "wind", 40.0, "west"),
            _unit("d", "solar", 20.0, "east", status="construction"),
            _unit("e", "wind", 30.0, "west", status="pre-construction"),
            _unit("f", "solar", 10.0, "east", status="announced"),
            _unit("x", "solar", 99.0, "east", status="cancelled"),
            _unit("y", "solar", 98.0, "east", status="shelved - inferred 2 y"),
        ]
    )
    rows = []
    for uid, s in (
        ("a", -0.10),
        ("b", 0.20),
        ("c", -0.05),
        ("d", 0.10),
        ("e", -0.20),
        ("f", 0.0),
        ("x", -0.5),
        ("y", -0.5),
    ):
        rows += _members(uid, _all_members(s))
    cf = pd.DataFrame(
        {"gem_unit_id": list("abcdefxy"), "cf_m0": [0.20, 0.30, 0.40, 0.25, 0.35, 0.20, 0.2, 0.2]}
    )
    return units, pd.DataFrame(rows), cf


def _run(tmp_path, units=None, members=None, cf=None, **kw):
    u, m, c = _world()
    build_supply_gap(
        "AAA",
        units=u if units is None else units,
        members=m if members is None else members,
        cf_ref=c if cf is None else cf,
        cfg=kw.pop("cfg", CFG),
        root=tmp_path,
        **kw,
    )
    return {
        s: pd.read_parquet(tmp_path / "AAA" / "supply_gap" / "data" / f"{s}_AAA.parquet")
        for s in (
            TABLE_MEMBERS,
            TABLE_REGIONS,
            TABLE_SCENARIOS,
            TABLE_COVERAGE,
            TABLE_COUNTRY,
            TABLE_DEMAND,
        )
    }


def _row(df, **kw):
    q = df
    for k, v in kw.items():
        q = q[q[k].eq(v)]
    assert len(q) == 1, (kw, len(q))
    return q.iloc[0]


# ---- kernels ----


def test_reference_energy_is_capacity_times_cf_times_hours_and_converts_to_twh():
    e = K.reference_energy_mwh(np.array([100.0, 50.0]), np.array([0.2, 0.3]), 8760)
    assert e[0] == pytest.approx(100 * 0.2 * 8760) and e[1] == pytest.approx(50 * 0.3 * 8760)
    assert K.to_twh(e.sum()) == pytest.approx((175200 + 131400) / 1e6)


def test_a_cf_outside_zero_one_or_missing_gives_no_energy_and_a_negative_capacity_raises():
    e = K.reference_energy_mwh(np.array([10.0, 10.0, 10.0]), np.array([1.2, -0.1, np.nan]), 8760)
    assert np.isnan(e).all()
    with pytest.raises(K.KernelError):
        K.reference_energy_mwh(np.array([-1.0]), np.array([0.2]), 8760)
    with pytest.raises(K.KernelError):
        K.reference_energy_mwh(np.array([1.0]), np.array([0.2]), 0)


def test_energy_variation_has_the_sign_of_the_sensitivity_and_rejects_below_minus_one():
    d = K.energy_variation_mwh(np.array([1000.0, 1000.0, np.nan]), np.array([-0.1, 0.2, 0.1]))
    assert d[0] == pytest.approx(-100.0) and d[1] == pytest.approx(200.0) and np.isnan(d[2])
    with pytest.raises(K.KernelError):
        K.energy_variation_mwh(np.array([1.0]), np.array([-1.5]))


def test_gross_split_keeps_losses_and_gains_apart_before_the_net():
    loss, gain, net, n = K.gross_split(np.array([-100.0, 300.0, -50.0, np.nan]))
    assert (loss, gain, net, n) == (150.0, 300.0, 150.0, 3)


def test_the_unit_conversion_of_the_basic_case_is_exact():
    assert K.to_twh(1.0e6) == 1.0 and K.to_twh(0.0) == 0.0


# ---- the two-plant analytical case, by hand ----


def test_two_solar_plants_analytical_case_f0(tmp_path):
    t = _run(tmp_path)
    m = _row(
        t[TABLE_MEMBERS],
        technology="solar",
        scenario="F0",
        row_kind="member",
        gcm="gfdl",
        ssp="ssp126",
    )
    e_a, e_b = 100 * 0.20 * 8760, 50 * 0.30 * 8760
    assert m["e_ref_mwh_yr"] == pytest.approx(e_a + e_b)
    assert m["gross_loss_mwh_yr"] == pytest.approx(0.10 * e_a)
    assert m["gross_gain_mwh_yr"] == pytest.approx(0.20 * e_b)
    assert m["delta_e_net_mwh_yr"] == pytest.approx(0.20 * e_b - 0.10 * e_a)
    assert m["national_deficit_mwh_yr"] == 0.0  # the net is a gain
    # regions: west loses, east gains; the regional deficit of west is not hidden by the gain of east
    w = _row(
        t[TABLE_REGIONS],
        technology="solar",
        scenario="F0",
        row_kind="member",
        region="west",
        gcm="gfdl",
        ssp="ssp126",
    )
    assert w["delta_e_net_mwh_yr"] == pytest.approx(-0.10 * e_a) and w[
        "regional_deficit_mwh_yr"
    ] == pytest.approx(0.10 * e_a)
    assert w["s_region"] == pytest.approx(-0.10)
    assert (
        m["sum_regional_deficits_mwh_yr"] == pytest.approx(0.10 * e_a)
        and m["national_deficit_mwh_yr"] == 0.0
    )


def test_regions_add_up_to_the_country_in_every_member_and_scenario(tmp_path):
    t = _run(tmp_path)
    mem, reg = t[TABLE_MEMBERS], t[TABLE_REGIONS]
    r = (
        reg[reg["row_kind"].eq("member")]
        .groupby(["technology", "scenario", "gcm", "ssp"])[
            ["e_ref_mwh_yr", "delta_e_net_mwh_yr", "gross_loss_mwh_yr", "gross_gain_mwh_yr"]
        ]
        .sum()
    )
    n = mem[mem["row_kind"].eq("member")].set_index(["technology", "scenario", "gcm", "ssp"])
    for col in r.columns:
        assert np.allclose(r[col].to_numpy(), n.loc[r.index, col].to_numpy(), rtol=1e-12)


def test_solar_wind_total_is_the_sum_of_the_two_technologies_in_energy_only(tmp_path):
    t = _run(tmp_path)
    mem = t[TABLE_MEMBERS]
    kw = {"scenario": "F0", "row_kind": "member", "gcm": "ipsl", "ssp": "ssp370"}
    s, w, tot = (_row(mem, technology=x, **kw) for x in ("solar", "wind", "solar_wind"))
    assert tot["delta_e_net_mwh_yr"] == pytest.approx(
        s["delta_e_net_mwh_yr"] + w["delta_e_net_mwh_yr"]
    )
    assert tot["e_ref_mwh_yr"] == pytest.approx(s["e_ref_mwh_yr"] + w["e_ref_mwh_yr"])
    reg = t[TABLE_REGIONS]
    assert (
        reg[reg["technology"].eq("solar_wind")]["s_region"].isna().all()
    )  # the indices of M1 are never summed across technologies
    assert reg[reg["technology"].eq("solar_wind")]["regional_class"].isna().all()


def test_a_unit_without_an_energy_basis_is_never_labelled_an_observed_generation(tmp_path):
    t = _run(tmp_path)
    assert set(t[TABLE_MEMBERS]["energy_basis"]) == {"modelled_reference_energy"}
    prov = json.loads(
        (tmp_path / "AAA" / "supply_gap" / "data" / "supply_gap_provenance_AAA.json").read_text()
    )
    assert prov["evidential_status"] == "modelled_reference_energy_not_observed_generation"
    assert prov["hydro"]["in_main_total"] is False


# ---- scenarios ----


def test_scenarios_are_nested_and_use_only_the_registered_statuses(tmp_path):
    t = _run(tmp_path)
    fs = t[TABLE_SCENARIOS]
    n = {
        s: int(_row(fs, technology="solar", scenario=s)["n_units"])
        for s in ("F0", "F1", "F2", "F3")
    }
    assert n == {
        "F0": 2,
        "F1": 3,
        "F2": 3,
        "F3": 4,
    }  # b, a | + d | + (no solar pre-construction) | + f
    nw = {
        s: int(_row(fs, technology="wind", scenario=s)["n_units"]) for s in ("F0", "F1", "F2", "F3")
    }
    assert nw == {"F0": 1, "F1": 1, "F2": 2, "F3": 2}
    f1 = _row(fs, technology="solar", scenario="F1")
    assert f1["n_added_vs_previous"] == 1 and f1["capacity_added_mw"] == pytest.approx(20.0)
    cap = {s: _row(fs, technology="solar", scenario=s)["capacity_mw"] for s in n}
    assert cap["F0"] <= cap["F1"] <= cap["F2"] <= cap["F3"]


def test_cancelled_shelved_and_inferred_statuses_are_in_no_scenario(tmp_path):
    t = _run(tmp_path)
    cov = t[TABLE_COVERAGE]
    f3 = cov[cov["scenario"].eq("F3") & cov["technology"].eq("solar")]
    assert (
        f3["n_total"].iloc[0] == 4
    )  # a, b, d, f; the cancelled `x` and the inferred `y` are not in the universe
    assert _row(f3, coverage_class="included")["n"] == 4


def test_planned_energy_uses_the_same_formula_as_the_operating_one(tmp_path):
    t = _run(tmp_path)
    mem = t[TABLE_MEMBERS]
    f0 = _row(mem, technology="solar", scenario="F0", row_kind="member", gcm="mri", ssp="ssp585")
    f1 = _row(mem, technology="solar", scenario="F1", row_kind="member", gcm="mri", ssp="ssp585")
    e_d = 20 * 0.25 * 8760
    assert f1["e_ref_mwh_yr"] - f0["e_ref_mwh_yr"] == pytest.approx(e_d)
    assert f1["delta_e_net_mwh_yr"] - f0["delta_e_net_mwh_yr"] == pytest.approx(0.10 * e_d)


def test_a_planned_unit_with_approximate_coordinates_stays_in_coverage_and_out_of_the_sums(
    tmp_path,
):
    u, m, c = _world()
    u.loc[u["gem_unit_id"].eq("d"), ["eligible", "eligibility"]] = [False, "coordinates_not_exact"]
    t = _run(tmp_path, units=u, members=m, cf=c)
    cov = t[TABLE_COVERAGE]
    row = _row(
        cov[cov["technology"].eq("solar") & cov["scenario"].eq("F1")],
        coverage_class="coordinates_not_exact",
    )
    assert row["n"] == 1 and row["capacity_mw"] == 20.0
    f0 = _row(
        t[TABLE_MEMBERS],
        technology="solar",
        scenario="F0",
        row_kind="member",
        gcm="mri",
        ssp="ssp585",
    )
    f1 = _row(
        t[TABLE_MEMBERS],
        technology="solar",
        scenario="F1",
        row_kind="member",
        gcm="mri",
        ssp="ssp585",
    )
    assert f1["e_ref_mwh_yr"] == pytest.approx(f0["e_ref_mwh_yr"])


def test_the_scenarios_of_a_config_that_is_not_nested_are_refused():
    with pytest.raises(ValueError):
        SupplyGapConfig(
            scenario_statuses={
                "F0": ["operating"],
                "F1": ["operating"],
                "F2": ["operating", "construction"],
                "F3": ["operating", "construction", "x"],
            }
        )
    with pytest.raises(ValueError):
        SupplyGapConfig(
            scenario_statuses={"F0": ["operating"], "F1": ["operating", "construction"]}
        )


def test_an_empty_configuration_refuses_to_build_a_scenario(tmp_path):
    u, m, c = _world()
    with pytest.raises(SupplyGapError):
        build_supply_gap("AAA", units=u, members=m, cf_ref=c, cfg=SupplyGapConfig(), root=tmp_path)


# ---- deduplication ----


def test_identical_repeats_collapse_and_distinct_ids_never_merge():
    u = pd.DataFrame(
        [
            _unit("a", "solar", 10.0, "w"),
            _unit("a", "solar", 10.0, "w"),
            _unit("b", "solar", 10.0, "w"),
        ]
    )
    clean, conf, n = K.dedupe_units(u)
    assert (
        sorted(clean["gem_unit_id"]) == ["a", "b"] and conf.empty and n == 1
    )  # b has the same attributes as a and is not merged


def test_conflicting_attributes_of_one_id_are_reported_and_leave_every_scenario(tmp_path):
    u, m, c = _world()
    u = pd.concat(
        [u, pd.DataFrame([_unit("a", "solar", 77.0, "west")])], ignore_index=True
    )  # a second `a` with another capacity
    t = _run(tmp_path, units=u, members=m, cf=c)
    cov = t[TABLE_COVERAGE]
    f0 = cov[cov["technology"].eq("solar") & cov["scenario"].eq("F0")]
    assert _row(f0, coverage_class="unit_id_conflict")["n"] == 1
    mem = _row(
        t[TABLE_MEMBERS],
        technology="solar",
        scenario="F0",
        row_kind="member",
        gcm="gfdl",
        ssp="ssp126",
    )
    assert mem["e_ref_mwh_yr"] == pytest.approx(50 * 0.30 * 8760)  # only `b` remains
    prov = json.loads(
        (tmp_path / "AAA" / "supply_gap" / "data" / "supply_gap_provenance_AAA.json").read_text()
    )
    assert prov["units"]["n_conflict_rows"] == 2


# ---- coverage and evaluability ----


def test_coverage_partitions_the_units_of_a_scenario_and_shows_empty_classes(tmp_path):
    u, m, c = _world()
    u.loc[u["gem_unit_id"].eq("b"), ["eligible", "eligibility"]] = [False, "no_region"]
    t = _run(tmp_path, units=u, members=m, cf=c)
    cov = t[TABLE_COVERAGE]
    f0 = cov[cov["technology"].eq("solar") & cov["scenario"].eq("F0")]
    assert f0["n"].sum() == f0["n_total"].iloc[0] == 2
    assert f0["capacity_mw"].sum() == pytest.approx(150.0)
    assert (
        _row(f0, coverage_class="no_region")["n"] == 1
        and _row(f0, coverage_class="included")["n"] == 1
    )
    assert _row(f0, coverage_class="no_coordinates")["n"] == 0  # an empty class is shown
    assert f0["share_capacity"].sum() == pytest.approx(1.0)


def test_a_unit_without_a_reference_cf_or_a_sensitivity_is_counted_not_filled(tmp_path):
    u, m, c = _world()
    c = c[~c["gem_unit_id"].eq("a")]  # no reference CF for a
    m = m[~m["gem_unit_id"].eq("b")]  # no sensitivity for b
    t = _run(tmp_path, units=u, members=m, cf=c)
    cov = t[TABLE_COVERAGE]
    f0 = cov[cov["technology"].eq("solar") & cov["scenario"].eq("F0")]
    assert (
        _row(f0, coverage_class="no_reference_cf")["n"] == 1
        and _row(f0, coverage_class="no_defined_sensitivity")["n"] == 1
    )
    ctry = _row(t[TABLE_COUNTRY], technology="solar", scenario="F0")
    assert ctry["status"] == "not_evaluable" and ctry["reason"] == "no_included_units"


def test_a_cf_above_one_is_not_an_energy(tmp_path):
    u, m, c = _world()
    c.loc[c["gem_unit_id"].eq("a"), "cf_m0"] = 1.3
    t = _run(tmp_path, units=u, members=m, cf=c)
    f0 = t[TABLE_COVERAGE]
    f0 = f0[f0["technology"].eq("solar") & f0["scenario"].eq("F0")]
    assert _row(f0, coverage_class="no_reference_cf")["n"] == 1


def test_the_member_count_is_checked_against_the_contract_and_the_robust_rule_uses_what_is_found(
    tmp_path,
):
    u, m, c = _world()
    t = _run(tmp_path, units=u, members=m, cf=c)
    ens = _row(t[TABLE_MEMBERS], technology="solar", scenario="F0", row_kind="ensemble")
    assert ens["n_members_found"] == 15 and ens["n_members_expected"] == 15
    assert _row(t[TABLE_COUNTRY], technology="solar", scenario="F0")["reason"] is None
    m2 = m[~(m["gcm"].eq("ukesm") & m["ssp"].eq("ssp585"))]
    t2 = _run(tmp_path / "b", units=u, members=m2, cf=c)
    assert (
        _row(t2[TABLE_MEMBERS], technology="solar", scenario="F0", row_kind="ensemble")[
            "n_members_found"
        ]
        == 14
    )
    assert (
        "differs_from_expected"
        in _row(t2[TABLE_COUNTRY], technology="solar", scenario="F0")["reason"]
    )


def test_a_member_where_one_unit_has_no_value_reports_the_missing_unit(tmp_path):
    u, m, c = _world()
    m.loc[m["gem_unit_id"].eq("a") & m["gcm"].eq("gfdl") & m["ssp"].eq("ssp126"), "s"] = np.nan
    t = _run(tmp_path, units=u, members=m, cf=c)
    r = _row(
        t[TABLE_MEMBERS],
        technology="solar",
        scenario="F0",
        row_kind="member",
        gcm="gfdl",
        ssp="ssp126",
    )
    assert r["n_units"] == 1 and r["n_units_without_value"] == 1
    assert r["e_ref_mwh_yr"] == pytest.approx(
        50 * 0.30 * 8760
    )  # only the unit with a value enters the sums of that member


# ---- classes, robust sign (U-09, DEC-128) ----


def test_a_region_class_needs_two_thirds_of_the_members_and_indeterminate_is_not_low_risk(tmp_path):
    assert K.region_class(np.array([0.1] * 10 + [-0.1] * 5))[0] == "favourable"  # 10 of 15 = 2/3
    assert K.region_class(np.array([-0.1] * 10 + [0.1] * 5))[0] == "adverse"
    assert (
        K.region_class(np.array([0.1] * 9 + [-0.1] * 6))[0] == "indeterminate"
    )  # 9 of 15 is below 2/3
    assert K.region_class(np.array([np.nan] * 3))[0] == "indeterminate"
    assert K.region_class(np.zeros(15))[0] == "indeterminate"
    t = _run(tmp_path)
    reg = t[TABLE_REGIONS]
    cls = {
        r: _row(reg, technology="solar", scenario="F0", row_kind="ensemble", region=r)[
            "regional_class"
        ]
        for r in ("west", "east")
    }
    assert cls == {"west": "adverse", "east": "favourable"}
    assert "low_risk" not in set(reg["regional_class"].dropna())


def test_the_robust_sign_of_the_net_follows_the_two_thirds_rule(tmp_path):
    assert K.robust_sign(np.array([-1.0] * 10 + [1.0] * 5))[0] == -1
    assert K.robust_sign(np.array([-1.0] * 9 + [1.0] * 6))[0] == 0
    t = _run(tmp_path)
    ens = _row(t[TABLE_MEMBERS], technology="solar", scenario="F0", row_kind="ensemble")
    assert ens["robust_sign"] == 1 and ens["share_positive"] == 1.0
    assert ens["delta_e_worst_mwh_yr"] == pytest.approx(
        ens["delta_e_net_mwh_yr"]
    )  # identical members: the worst case is the median


# ---- demand: D3, D1, coverage C ----


def test_d3_demand_equals_the_reference_energy_and_the_gap_is_the_supply_lost(tmp_path):
    u, m, c = _world()
    m.loc[m["gem_unit_id"].eq("b"), "s"] = -0.30  # now the net of solar is a loss in every member
    t = _run(tmp_path, units=u, members=m, cf=c)
    d = _row(
        t[TABLE_DEMAND],
        demand_scenario="supply_only_counterfactual",
        scenario="F0",
        row_kind="member",
        gcm="gfdl",
        ssp="ssp126",
    )
    e = 100 * 0.20 * 8760 + 50 * 0.30 * 8760 + 40 * 0.40 * 8760
    loss = 0.10 * 100 * 0.20 * 8760 + 0.30 * 50 * 0.30 * 8760 + 0.05 * 40 * 0.40 * 8760
    assert d["demand_twh_yr"] == pytest.approx(e / 1e6) and d["gap_twh_yr"] == pytest.approx(
        loss / 1e6
    )
    assert d["supply_twh_yr"] == pytest.approx((e - loss) / 1e6)
    assert d["gap_relative"] == pytest.approx(loss / e)
    assert d["coverage_status"] == "potential_not_provided" and pd.isna(d["coverage_c"])


def test_zero_gap_is_not_applicable_and_never_infinite(tmp_path):
    u, m, c = _world()
    m["s"] = 0.05  # every unit gains
    pot = pd.DataFrame(
        {
            "technology": ["solar"],
            "region": ["east"],
            "gcm": ["gfdl"],
            "ssp": ["ssp126"],
            "energy_mwh_yr": [1.0e6],
        }
    )
    t = _run(tmp_path, units=u, members=m, cf=c, potential=pot)
    d = t[TABLE_DEMAND]
    r = _row(
        d,
        demand_scenario="supply_only_counterfactual",
        scenario="F0",
        row_kind="member",
        gcm="gfdl",
        ssp="ssp126",
    )
    assert (
        r["gap_twh_yr"] == 0.0
        and r["coverage_status"] == "not_applicable_zero_gap"
        and pd.isna(r["coverage_c"])
    )
    assert np.isfinite(d["coverage_c"].dropna().astype(float)).all()
    assert K.coverage_ratio(5.0, 0.0) == (None, "not_applicable_zero_gap")


def test_coverage_c_is_the_favourable_potential_over_the_gap(tmp_path):
    u, m, c = _world()
    m.loc[m["gem_unit_id"].eq("a"), "s"] = -0.30
    m.loc[m["gem_unit_id"].eq("b"), "s"] = (
        0.01  # west adverse, east favourable; solar net is a loss
    )
    pot = pd.DataFrame(
        [
            {"technology": t_, "region": r, "gcm": g, "ssp": s, "energy_mwh_yr": v}
            for g in GCMS
            for s in SSPS
            for t_, r, v in (
                ("solar", "east", 4.0e5),
                ("solar", "west", 9.0e9),
                ("wind", "east", 1.0e5),
            )
        ]
    )  # west is adverse: its potential does not count; wind has no favourable region
    t = _run(tmp_path, units=u, members=m, cf=c, potential=pot)
    r = _row(
        t[TABLE_DEMAND],
        demand_scenario="supply_only_counterfactual",
        scenario="F0",
        row_kind="member",
        gcm="gfdl",
        ssp="ssp126",
    )
    e_a, e_b, e_c = 100 * 0.20 * 8760, 50 * 0.30 * 8760, 40 * 0.40 * 8760
    gap = 0.30 * e_a + 0.05 * e_c - 0.01 * e_b
    assert r["potential_favourable_twh_yr"] == pytest.approx(4.0e5 / 1e6)
    assert r["coverage_c"] == pytest.approx(4.0e5 / gap) and r["coverage_status"] == "evaluated"


def test_coverage_ratio_rejects_a_negative_gap_and_the_cost_ratio_has_no_threshold():
    with pytest.raises(K.KernelError):
        K.coverage_ratio(1.0, -1.0)
    assert K.coverage_ratio(None, 3.0) == (None, "potential_not_provided")
    r = K.cost_ratio(103.0, 100.0)
    assert r == {
        "rho": pytest.approx(1.03),
        "status": "evaluated",
        "comparability_audit_required": False,
    }
    assert K.cost_ratio(250.0, 100.0)["rho"] == 2.5 and "verdict" not in K.cost_ratio(
        250.0, 100.0
    )  # a continuous value, never pass or fail
    lo = K.cost_ratio(90.0, 100.0)
    assert (
        lo["rho"] == pytest.approx(0.9) and lo["comparability_audit_required"] is True
    )  # reported as it is and sent to audit
    assert K.cost_ratio(5.0, 0.0)["status"] == "undefined_zero_least_cost"
    with pytest.raises(K.KernelError):
        K.cost_ratio(float("nan"), 1.0)


def test_official_context_rows_keep_their_variable_and_boundary_and_never_get_a_gap(tmp_path):
    off = pd.DataFrame(
        [
            {
                "country": "AAA",
                "source": "plan A",
                "variable": "total_consumption",
                "accounting_boundary": "all_sectors_incl_self_generation",
                "year": 2035,
                "value_twh_yr": 900.0,
            },
            {
                "country": "AAA",
                "source": "plan A",
                "variable": "grid_supplied",
                "accounting_boundary": "grid_only",
                "year": 2035,
                "value_twh_yr": 820.0,
            },
            {
                "country": "BBB",
                "source": "plan B",
                "variable": "total_consumption",
                "accounting_boundary": "x",
                "year": 2032,
                "value_twh_yr": 1.0,
            },
        ]
    )
    t = _run(tmp_path, official_demand=off)
    d = t[TABLE_DEMAND]
    ctx = d[d["row_kind"].eq("context")]
    assert len(ctx) == 2 and set(ctx["variable"]) == {
        "total_consumption",
        "grid_supplied",
    }  # not summed, the other country is not read
    assert (
        ctx["gap_twh_yr"].isna().all()
        and ctx["coverage_status"].eq("context_only_no_gap").all()
        and (~ctx["harmonised"]).all()
    )
    assert set(ctx["demand_twh_yr"]) == {900.0, 820.0}
    assert d[d["row_kind"].ne("context")]["demand_scenario"].eq("supply_only_counterfactual").all()


def test_missing_demand_is_empty_not_zero(tmp_path):
    t = _run(tmp_path)
    assert not t[TABLE_DEMAND]["row_kind"].eq("context").any()
    prov = json.loads(
        (tmp_path / "AAA" / "supply_gap" / "data" / "supply_gap_provenance_AAA.json").read_text()
    )
    assert (
        prov["demand"]["official_context"]["rows"] == 0
        and prov["demand"]["official_context"]["harmonised"] is False
    )
    with pytest.raises(SupplyGapError):
        _run(
            tmp_path / "n",
            official_demand=pd.DataFrame(
                [
                    {
                        "country": "AAA",
                        "source": "s",
                        "variable": "v",
                        "accounting_boundary": "b",
                        "year": 2030,
                        "value_twh_yr": -1.0,
                    }
                ]
            ),
        )
    with pytest.raises(SupplyGapError):
        _run(tmp_path / "c", official_demand=pd.DataFrame([{"country": "AAA"}]))


# ---- hydro ----


def _hydro_world():
    u, m, c = _world()
    u = pd.concat(
        [
            u,
            pd.DataFrame(
                [_unit("h1", "hydro", 200.0, "west"), _unit("h2", "hydro", 100.0, "east")]
            ),
        ],
        ignore_index=True,
    )
    rows = []
    for ghm in ("g1", "g2", "g3"):
        for uid, s in (("h1", -0.20), ("h2", 0.10)):
            rows += _members(uid, _all_members(s), ghm=ghm)
    return u, pd.concat([m, pd.DataFrame(rows)], ignore_index=True), c


def test_hydro_without_an_official_source_stays_in_the_indicators_of_m1_only(tmp_path):
    u, m, c = _hydro_world()
    t = _run(tmp_path, units=u, members=m, cf=c)
    assert (
        not t[TABLE_MEMBERS]["technology"]
        .isin(["hydro_proxy", "hydro", "solar_wind_hydro_proxy"])
        .any()
    )
    cov = t[TABLE_COVERAGE]
    h = cov[cov["technology"].eq("hydro") & cov["scenario"].eq("F0")]
    assert _row(h, coverage_class="hydro_energy_no_official_source")["n"] == 2
    assert (
        json.loads(
            (
                tmp_path / "AAA" / "supply_gap" / "data" / "supply_gap_provenance_AAA.json"
            ).read_text()
        )["hydro"]["status"]
        == "not_available"
    )


def test_hydro_proxy_is_separate_labelled_tier3_and_not_in_the_main_total(tmp_path):
    u, m, c = _hydro_world()
    ref = pd.DataFrame(
        {
            "gem_unit_id": ["h1", "h2"],
            "cf_ref": [0.5, 0.5],
            "source_level": "national_mean",
            "source": "national mean (test)",
        }
    )
    t = _run(tmp_path, units=u, members=m, cf=c, hydro_reference=ref)
    mem = t[TABLE_MEMBERS]
    main = _row(
        mem, technology="solar_wind", scenario="F0", row_kind="member", gcm="gfdl", ssp="ssp126"
    )
    base = _run(tmp_path / "b", units=u, members=m, cf=c)[TABLE_MEMBERS]
    base_main = _row(
        base, technology="solar_wind", scenario="F0", row_kind="member", gcm="gfdl", ssp="ssp126"
    )
    assert main["delta_e_net_mwh_yr"] == pytest.approx(
        base_main["delta_e_net_mwh_yr"]
    )  # the proxy changes nothing of the main result
    h = _row(
        mem,
        technology="hydro_proxy",
        scenario="F0",
        row_kind="member",
        ghm="g1",
        gcm="gfdl",
        ssp="ssp126",
    )
    assert h["energy_basis"] == "hydro_proportional_national_mean_tier3_proxy"
    assert h["delta_e_net_mwh_yr"] == pytest.approx(
        -0.20 * 200 * 0.5 * 8760 + 0.10 * 100 * 0.5 * 8760
    )
    both = _row(
        mem,
        technology="solar_wind_hydro_proxy",
        scenario="F0",
        row_kind="member",
        ghm="g1",
        gcm="gfdl",
        ssp="ssp126",
    )
    assert both["delta_e_net_mwh_yr"] == pytest.approx(
        main["delta_e_net_mwh_yr"] + h["delta_e_net_mwh_yr"]
    )
    assert set(mem[mem["technology"].isin(["solar", "wind", "solar_wind"])]["energy_basis"]) == {
        "modelled_reference_energy"
    }


def test_hydro_reference_levels_are_never_blended_and_must_be_known(tmp_path):
    u, m, c = _hydro_world()
    mixed = pd.DataFrame(
        {
            "gem_unit_id": ["h1", "h2"],
            "cf_ref": [0.5, 0.5],
            "source_level": ["national_mean", "plant_level_official"],
            "source": "x",
        }
    )
    with pytest.raises(SupplyGapError):
        _run(tmp_path, units=u, members=m, cf=c, hydro_reference=mixed)
    bad = mixed.assign(source_level="guess")
    with pytest.raises(SupplyGapError):
        _run(tmp_path / "b", units=u, members=m, cf=c, hydro_reference=bad)
    plant = mixed.assign(source_level="plant_level_official")
    t = _run(tmp_path / "c", units=u, members=m, cf=c, hydro_reference=plant)
    assert set(
        t[TABLE_MEMBERS][t[TABLE_MEMBERS]["technology"].eq("hydro_proxy")]["energy_basis"]
    ) == {"hydro_proportional_plant_level"}


def test_a_not_evaluable_hydro_component_keeps_its_m1_reason_and_never_blocks_solar_wind(tmp_path):
    u, m, c = _hydro_world()
    u.loc[u["technology"].eq("hydro"), ["eligible", "eligibility"]] = [
        False,
        "no_registered_association_limit",
    ]
    t = _run(tmp_path, units=u, members=m, cf=c)
    cov = t[TABLE_COVERAGE]
    h = cov[cov["technology"].eq("hydro") & cov["scenario"].eq("F0")]
    assert (
        _row(h, coverage_class="no_registered_association_limit")["n"] == 2
        and _row(h, coverage_class="no_registered_association_limit")["capacity_mw"] == 300.0
    )
    assert _row(t[TABLE_COUNTRY], technology="solar_wind", scenario="F0")["status"] == "evaluable"


# ---- determinism, tables, config ----


def test_same_inputs_same_bytes_and_the_input_digests_are_recorded(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    _run(a)
    _run(b)
    for stem in (
        TABLE_MEMBERS,
        TABLE_REGIONS,
        TABLE_DEMAND,
        TABLE_COVERAGE,
        TABLE_SCENARIOS,
        TABLE_COUNTRY,
    ):
        pd.testing.assert_frame_equal(
            pd.read_parquet(a / "AAA" / "supply_gap" / "data" / f"{stem}_AAA.parquet"),
            pd.read_parquet(b / "AAA" / "supply_gap" / "data" / f"{stem}_AAA.parquet"),
        )
    p = json.loads(
        (a / "AAA" / "supply_gap" / "data" / "supply_gap_provenance_AAA.json").read_text()
    )
    pb = json.loads(
        (b / "AAA" / "supply_gap" / "data" / "supply_gap_provenance_AAA.json").read_text()
    )
    assert p["input_digests"] == pb["input_digests"] and len(p["input_digests"]["units"]) == 64


def test_the_registered_configuration_is_the_approved_one():
    assert (
        CFG.hours_per_year == 8760
        and CFG.expected_members == 15
        and CFG.fleet_reference == "operating_fleet_snapshot_2026_09"
    )
    assert CFG.scenario_statuses == {
        "F0": ["operating"], "F1": ["operating", "construction"], "F2": ["operating", "construction", "pre-construction"],
        "F3": ["operating", "construction", "pre-construction", "announced"],
    }  # fmt: skip
    assert (
        set(CFG.excluded_statuses) == {"cancelled", "shelved", "mothballed", "retired"}
        and CFG.inferred_marker == "inferred"
    )
    assert CFG.d1_sources == {
        "BRA": "EPE PDE 2036",
        "PRT": "DGEG RMSA-E 2025",
        "IND": "CEA 20th EPS",
    }
    assert (
        not K.in_scenario(
            pd.Series(
                ["Operating", " construction ", "shelved - inferred 2 y", "cancelled", "announced"]
            ),
            CFG.scenario_statuses["F2"],
            "inferred",
        )
        .tolist()[2:]
        .count(True)
    )


def test_every_table_row_matches_its_schema_and_the_unit_columns_are_in_the_names(tmp_path):
    t = _run(tmp_path)
    for name in (TABLE_MEMBERS, TABLE_REGIONS):
        assert any(c.endswith("_mwh_yr") for c in t[name].columns)
    assert (
        "e_ref_twh_yr" in t[TABLE_SCENARIOS].columns and "demand_twh_yr" in t[TABLE_DEMAND].columns
    )
