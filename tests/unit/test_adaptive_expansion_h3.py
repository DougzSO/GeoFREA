"""C_m of H3 in M3 (M-M3-07): favourable gross potential of F5 over the combined deficit of M2, P0 and P1, on a two-region synthetic country."""

from __future__ import annotations

import pandas as pd
import pytest
from test_adaptive_expansion_pipeline import M1, M2, _atoms, _cfg, _m2

from geofrea.adaptive_expansion import pipeline as pl

GAPS = {"A": 250.0, "B": 50.0}  # favourable potential of member M2: A = solar 200, B = wind 100


def _regions(gaps=None, classes=None, scenarios=("F0",)) -> tuple[pd.DataFrame, pd.DataFrame]:
    mem, reg = _m2()
    gaps = GAPS if gaps is None else gaps
    member = reg["row_kind"].eq("member")
    reg.loc[member, "regional_deficit_mwh_yr"] = reg.loc[member, "region_gid"].map(gaps)
    for (t, gid), c in (classes or {}).items():
        sel = reg["row_kind"].eq("ensemble") & reg["technology"].eq(t) & reg["region_gid"].eq(gid)
        reg.loc[sel, "regional_class"] = c
    mem["sum_regional_deficits_mwh_yr"] = sum(gaps.values())
    mem = pd.concat([mem.assign(scenario=f) for f in scenarios], ignore_index=True)
    reg = pd.concat([reg.assign(scenario=f) for f in scenarios], ignore_index=True)
    return mem, reg


def _build(tmp_path, *, atoms=None, cfg=None, **kw) -> pd.DataFrame:
    mem, reg = _regions(**kw)
    before = (mem.copy(), reg.copy())
    pl.build_adaptive_expansion(
        "ZZZ",
        atoms=_atoms() if atoms is None else atoms,
        m2_members=mem,
        m2_regions=reg,
        cfg=cfg or _cfg(),
        root=tmp_path,
    )
    pd.testing.assert_frame_equal(mem, before[0])  # M3 never edits the M2 tables
    pd.testing.assert_frame_equal(reg, before[1])
    return pd.read_parquet(pl.data_dir("ZZZ", tmp_path) / "m3_h3_coverage_ZZZ.parquet")


def _row(t, pooling, region=None, technology="solar_wind", member=M2, scenario="F0"):
    sel = t[
        t.pooling.eq(pooling)
        & t.technology.eq(technology)
        & t.member.eq(member)
        & t.fleet_scenario.eq(scenario)
        & (t.region_gid.isna() if region is None else t.region_gid.eq(region))
    ]
    assert len(sel) == 1, len(sel)
    return sel.iloc[0]


def test_p0_is_regional_and_never_compensates_between_regions(tmp_path):
    t = _build(tmp_path)
    a, b, nat = _row(t, "P0", "A"), _row(t, "P0", "B"), _row(t, "P0")
    assert (a.coverage_c, a.uncovered_mwh_yr, a.surplus_mwh_yr) == pytest.approx((0.8, 50.0, 0.0))
    assert (b.coverage_c, b.uncovered_mwh_yr, b.surplus_mwh_yr) == pytest.approx((2.0, 0.0, 50.0))
    assert (nat.uncovered_mwh_yr, nat.surplus_mwh_yr) == pytest.approx((50.0, 50.0))
    assert pd.isna(nat.coverage_c) and pd.isna(nat.implicit_transfer_mwh_yr)


def test_p1_is_the_ratio_of_the_sums_with_transfers_as_a_diagnostic(tmp_path):
    t = _build(tmp_path)
    nat = _row(t, "P1")
    assert nat.coverage_c == pytest.approx(300.0 / 300.0)
    assert (nat.uncovered_mwh_yr, nat.implicit_transfer_mwh_yr) == pytest.approx((0.0, 50.0))
    assert nat.m2_national_deficit_mwh_yr == 160.0  # reported, never the denominator
    assert t[t.pooling.eq("P1")].region_gid.isna().all()


def test_the_technologies_split_the_potential_and_never_repeat_the_gap(tmp_path):
    t = _build(tmp_path)
    s, w = _row(t, "P1", technology="solar"), _row(t, "P1", technology="wind")
    total = _row(t, "P1").favourable_potential_mwh_yr
    assert s.favourable_potential_mwh_yr + w.favourable_potential_mwh_yr == pytest.approx(total)
    split = t[t.technology.ne("solar_wind")]
    assert split.gap_mwh_yr.isna().all() and split.coverage_c.isna().all()
    assert set(split.status) == {"decomposition_only"}
    assert set(t.potential_basis) == {"gross_technical_potential"}


def test_zero_gap_is_not_applicable(tmp_path):
    t = _build(tmp_path, gaps={"A": 0.0, "B": 0.0})
    for row in (_row(t, "P0", "A"), _row(t, "P0"), _row(t, "P1")):
        assert row.status == "not_applicable_zero_gap" and pd.isna(row.coverage_c)


def test_absent_potential_is_never_zero(tmp_path):
    atoms = _atoms()
    t = _build(tmp_path, atoms=atoms[atoms.technology.eq("solar")])
    for row in (_row(t, "P0", "A"), _row(t, "P0"), _row(t, "P1")):
        assert row.status == "potential_not_provided"
        assert pd.isna(row.favourable_potential_mwh_yr) and pd.isna(row.coverage_c)
    assert pd.isna(_row(t, "P0").uncovered_mwh_yr)


def test_a_region_without_class_keeps_its_state_and_a_known_adverse_one_is_zero(tmp_path):
    classes = {("solar", "A"): "adverse", ("solar", "B"): None, ("wind", "B"): "adverse"}
    t = _build(tmp_path, classes=classes)
    a, b = _row(t, "P0", "A"), _row(t, "P0", "B")
    assert (
        a.status == "evaluated" and a.favourable_potential_mwh_yr == 0.0
    )  # adverse, indeterminate
    assert b.status == "class_unavailable" and pd.isna(b.favourable_potential_mwh_yr)
    nat = _row(t, "P0")
    assert nat.uncovered_mwh_yr == pytest.approx(300.0) and nat.gap_without_class_mwh_yr == 50.0
    assert nat.n_regions_not_evaluable == 1


def test_a_region_with_no_fleet_in_either_technology_has_no_support(tmp_path):
    mem, reg = _regions()
    reg = reg[~(reg.row_kind.eq("ensemble") & reg.region_gid.eq("B"))]
    pl.build_adaptive_expansion(
        "ZZZ", atoms=_atoms(), m2_members=mem, m2_regions=reg, cfg=_cfg(), root=tmp_path
    )
    t = pd.read_parquet(pl.data_dir("ZZZ", tmp_path) / "m3_h3_coverage_ZZZ.parquet")
    assert _row(t, "P0", "B").status == "no_fleet_support"


def test_members_and_fleet_scenarios_stay_apart(tmp_path):
    t = _build(
        tmp_path,
        scenarios=("F0", "F1", "F2", "F3"),
        cfg=_cfg(fleet_scenarios=["F0", "F1", "F2", "F3"]),
    )
    assert set(t.fleet_scenario) == {"F0", "F1", "F2", "F3"} and set(t.member) == {M1, M2}
    assert _row(t, "P1", member=M1, scenario="F3").favourable_potential_mwh_yr == pytest.approx(
        270.0
    )
    assert "probability" not in " ".join(t.columns)


def test_missing_regional_gap_is_not_distributed_from_the_national_one(tmp_path):
    mem, reg = _regions()
    reg = reg[reg.row_kind.ne("member")]
    pl.build_adaptive_expansion(
        "ZZZ", atoms=_atoms(), m2_members=mem, m2_regions=reg, cfg=_cfg(), root=tmp_path
    )
    t = pd.read_parquet(pl.data_dir("ZZZ", tmp_path) / "m3_h3_coverage_ZZZ.parquet")
    assert set(t.status) == {"gap_not_available"} and t.gap_mwh_yr.isna().all()


def test_regional_gaps_that_disagree_with_the_m2_sum_are_refused(tmp_path):
    mem, reg = _regions()
    mem["sum_regional_deficits_mwh_yr"] = 1.0
    with pytest.raises(pl.AdaptiveExpansionError, match="differ"):
        pl.build_adaptive_expansion(
            "ZZZ", atoms=_atoms(), m2_members=mem, m2_regions=reg, cfg=_cfg(), root=tmp_path
        )


def test_the_deficit_of_units_without_region_stays_uncovered_and_in_the_denominator(tmp_path):
    mem, reg = _regions()
    extra = reg[reg.row_kind.eq("member") & reg.region_gid.eq("B")].assign(
        region_gid=None, regional_deficit_mwh_yr=40.0
    )
    mem["sum_regional_deficits_mwh_yr"] = 340.0
    pl.build_adaptive_expansion(
        "ZZZ",
        atoms=_atoms(),
        m2_members=mem,
        m2_regions=pd.concat([reg, extra], ignore_index=True),
        cfg=_cfg(),
        root=tmp_path,
    )
    t = pd.read_parquet(pl.data_dir("ZZZ", tmp_path) / "m3_h3_coverage_ZZZ.parquet")
    nat0, nat1 = _row(t, "P0"), _row(t, "P1")
    assert nat0.uncovered_mwh_yr == pytest.approx(90.0) and nat0.n_regions == 2
    assert nat0.gap_without_class_mwh_yr == 40.0
    assert nat1.coverage_c == pytest.approx(300.0 / 340.0)
