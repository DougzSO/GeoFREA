"""M3 builder on a small synthetic country: two regions, two technologies, a reference member and two future members (DEC-130 to DEC-142)."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from geofrea.adaptive_expansion import pipeline as pl
from geofrea.adaptive_expansion.config import AdaptiveExpansionConfig

M0 = "m0"
M1 = "v2_gfdl-esm4_r1i1p1f1_ssp370_2041_2070"
M2 = "v2_ukesm1-0-ll_r1i1p1f2_ssp126_2041_2070"
G1, S1 = "gfdl-esm4_r1i1p1f1", "ssp370"
G2, S2 = "ukesm1-0-ll_r1i1p1f2", "ssp126"

# (technology, cell, region, energy, lcoe)
BASE = [
    ("solar", 1, "A", 100.0, 50.0),
    ("solar", 2, "A", 100.0, 20.0),
    ("solar", 3, "B", 100.0, 10.0),
    ("wind", 1, "A", 100.0, 30.0),
    ("wind", 2, "B", 100.0, 40.0),
]


def _atoms() -> pd.DataFrame:
    rows = []
    for member, e_scale, l_scale in ((M0, 1.0, 1.0), (M1, 0.9, 1.0), (M2, 1.0, 1.2)):
        for t, c, r, e, lc in BASE:
            rows.append(
                {
                    "technology": t,
                    "land_scenario": "central",
                    "member": member,
                    "cell_id": c,
                    "lat": 0.0,
                    "lon": 0.0,
                    "p_mw": e / 8.0,
                    "e_mwh": e * e_scale,
                    "lcoe_S00": lc * l_scale,
                    "lcoe_S15": float("nan"),
                    "lcoe_S16": float("nan"),
                    "region_gid": r,
                    "assignment": "assigned",
                    "support_id": f"n{c}",
                }
            )
    return pd.DataFrame(rows)


def _m2():
    mem = pd.DataFrame(
        [
            {
                "technology": "solar_wind",
                "row_kind": "member",
                "scenario": "F0",
                "gcm": g,
                "ssp": s,
                "national_deficit_mwh_yr": d,
            }
            for g, s, d in ((G1, S1, 160.0), (G2, S2, 160.0))
        ]
    )
    reg_rows = []
    for g, s in ((G1, S1), (G2, S2)):
        for gid, d in (("A", 150.0), ("B", 50.0)):
            reg_rows.append(
                {
                    "technology": "solar_wind",
                    "row_kind": "member",
                    "scenario": "F0",
                    "region_gid": gid,
                    "gcm": g,
                    "ssp": s,
                    "regional_deficit_mwh_yr": d,
                    "regional_class": None,
                }
            )
    for t, gid, c in (
        ("solar", "A", "favourable"),
        ("solar", "B", "adverse"),
        ("wind", "A", "indeterminate"),
        ("wind", "B", "favourable"),
    ):
        reg_rows.append(
            {
                "technology": t,
                "row_kind": "ensemble",
                "scenario": "F0",
                "region_gid": gid,
                "gcm": "ensemble",
                "ssp": "ensemble",
                "regional_deficit_mwh_yr": None,
                "regional_class": c,
            }
        )
    return mem, pd.DataFrame(reg_rows)


def _cfg(**kw):
    base = {
        "rules": ["B0", "I"],
        "pooling_modes": ["P0", "P1"],
        "fleet_scenarios": ["F0"],
        "cost_scenarios": ["S00"],
        "land_scenarios": ["central"],
        "expected_members": 2,
    }
    base.update(kw)
    return AdaptiveExpansionConfig(**base)


@pytest.fixture()
def built(tmp_path):
    mem, reg = _m2()
    pl.build_adaptive_expansion(
        "ZZZ", atoms=_atoms(), m2_members=mem, m2_regions=reg, cfg=_cfg(), root=tmp_path
    )
    d = pl.data_dir("ZZZ", tmp_path)
    return {p.stem.rsplit("_", 1)[0]: pd.read_parquet(p) for p in d.glob("m3_*.parquet")}, d


def _row(df, **kw):
    sel = df
    for key, v in kw.items():
        sel = sel[sel[key].eq(v)]
    assert len(sel) == 1, (kw, len(sel))
    return sel.iloc[0]


def test_manual_solutions_of_member_two(built):
    t, _ = built
    mm = t["m3_members"]
    b0p1 = _row(mm, member=M2, pooling="P1", rule="B0")
    assert b0p1.covered_mwh_yr == pytest.approx(160.0) and b0p1.total_cost_usd_yr == pytest.approx(
        2640.0
    )
    assert b0p1.status == "fully_covered" and b0p1.cost_per_mwh == pytest.approx(16.5)
    ip1 = _row(mm, member=M2, pooling="P1", rule="I")
    assert ip1.total_cost_usd_yr == pytest.approx(5280.0)  # solar A cell 2 (24) and wind B (48)
    b0p0 = _row(mm, member=M2, pooling="P0", rule="B0")
    assert b0p0.gap_mwh_yr == pytest.approx(200.0) and b0p0.total_cost_usd_yr == pytest.approx(
        4800.0
    )
    assert b0p0.pooling_label == "no_inter_region_compensation"
    assert (
        _row(mm, member=M2, pooling="P1", rule="B0").pooling_label
        == "copper_plate_pooling_hypothesis"
    )


def test_conservation_and_pooling_order(built):
    t, _ = built
    mm = t["m3_members"]
    assert (mm.covered_mwh_yr + mm.uncovered_mwh_yr - mm.gap_mwh_yr).abs().max() < 1e-9
    for m in (M1, M2):
        for rule in ("B0", "I"):
            p0 = _row(mm, member=m, pooling="P0", rule=rule)
            p1 = _row(mm, member=m, pooling="P1", rule=rule)
            assert p0.gap_mwh_yr >= p1.gap_mwh_yr
            assert p0.total_cost_usd_yr >= p1.total_cost_usd_yr - 1e-9


def test_rho_at_least_one_at_same_energy(built):
    t, _ = built
    rho = t["m3_rho"]
    assert len(rho) == 4 and (rho.rho.dropna() >= 1.0 - 1e-12).all()
    r = _row(rho, member=M2, pooling="P1")
    assert r.rho == pytest.approx(5280.0 / 2640.0) and r.status == "ok"
    assert r.extra_uncovered_by_i_mwh_yr == pytest.approx(0.0)


def test_atoms_hold_only_used_cells_and_regions_carry_classes(built):
    t, _ = built
    at = t["m3_portfolio_atoms"]
    assert (at.x > 0).all() and (at.x <= 1.0 + 1e-12).all()
    i_atoms = at[at.rule.eq("I")]
    assert set(i_atoms.region_class) == {"favourable"}
    assert set(at.overlap_state) == {"gross_potential"}  # no audit input: never `net new`
    assert set(at.cost_scenario) == {"S00"}
    reg = t["m3_regions"]
    a = _row(reg, member=M2, pooling="P0", rule="B0", region_gid="A")
    assert "solar=favourable" in a.region_class and "wind=indeterminate" in a.region_class


def test_transfers_are_a_diagnostic_of_p1(built):
    t, _ = built
    tr = t["m3_transfers"]
    sel = tr[tr.member.eq(M2) & tr.rule.eq("B0")]
    assert sel.transfer_mwh_yr.sum() == pytest.approx(50.0)
    assert set(sel.from_region) == {"B"} and set(sel.to_region) == {"A"}
    assert set(tr.convention) == {pl.TRANSFER_CONVENTION}


def test_h4b_is_at_equal_gap_and_decomposes(built):
    t, _ = built
    h = t["m3_h4"]
    r = _row(h, member=M2, pooling="P1", rule="B0")
    assert r.status == "comparable" and r.gap_mwh_yr == pytest.approx(160.0)
    # same potential as m0, LCOE x1.2: only the cost effect
    assert r.effect_potential == pytest.approx(0.0) and r.effect_cost == pytest.approx(
        2640.0 - 2200.0
    )
    assert r.interaction_residual == pytest.approx(0.0)
    r1 = _row(
        h, member=M1, pooling="P1", rule="B0"
    )  # less energy, same LCOE: only the potential effect (the gap is still covered)
    assert r1.effect_cost == pytest.approx(0.0)
    assert r1.total_difference == pytest.approx(
        r1.effect_potential + r1.effect_cost + r1.interaction_residual
    )


def test_h5_keeps_channels_apart_and_not_evaluable_without_factors(built):
    t, _ = built
    h5 = t["m3_h5"]
    assert {"technological", "climatic_c1"} <= set(h5.channel)
    c1 = h5[h5.channel.eq("climatic_c1")]
    assert set(c1.status) == {"not_evaluable"}
    loss = h5[
        (h5.component.eq("gross_loss_mwh_yr"))
        & h5.member.eq(M1)
        & h5.stage.eq("before_selection")
        & h5.technology.eq("solar")
    ]
    assert loss.value.iloc[0] == pytest.approx(30.0)  # 3 cells x 100 MWh x 10 %
    hy = h5[h5.technology.eq("hydro")]
    assert len(hy) == 1 and hy.status.iloc[0] == "not_evaluable"  # hydro is never summed with MWh


def test_climate_channel_with_factors(tmp_path):
    mem, reg = _m2()
    cf = []
    for m in (M1, M2):
        for t, c, *_ in BASE:
            cf.append(
                {
                    "technology": t,
                    "member": m,
                    "cell_id": c,
                    "rsds_factor": 0.95,
                    "temp_factor": 0.98,
                    "wind_factor": 0.9,
                    "dt_k": 2.0,
                }
            )
    pl.build_adaptive_expansion(
        "ZZZ",
        atoms=_atoms(),
        m2_members=mem,
        m2_regions=reg,
        cfg=_cfg(),
        climate_factors=pd.DataFrame(cf),
        root=tmp_path,
    )
    h5 = pd.read_parquet(pl.data_dir("ZZZ", tmp_path) / "m3_h5_ZZZ.parquet")
    sol = h5[
        h5.channel.eq("climatic_c1")
        & h5.technology.eq("solar")
        & h5.member.eq(M1)
        & h5.stage.eq("before_selection")
    ]
    assert sol.value.sum() == pytest.approx(1.0) and set(sol.basis) == {"log_decomposition_exact"}
    wind = h5[
        h5.channel.eq("climatic_c1")
        & h5.technology.eq("wind")
        & h5.member.eq(M1)
        & h5.stage.eq("before_selection")
    ]
    assert set(wind.basis) == {"factor_level_not_energy_decomposed"}


def test_overlap_audit_states(tmp_path):
    mem, reg = _m2()
    ov = pd.DataFrame(
        [
            {
                "technology": "solar",
                "fleet_scenario": "F0",
                "cell_id": 3,
                "n_units": 2,
                "capacity_mw": 5.0,
            }
        ]
    )
    pl.build_adaptive_expansion(
        "ZZZ",
        atoms=_atoms(),
        m2_members=mem,
        m2_regions=reg,
        cfg=_cfg(),
        overlap_cells=ov,
        unlocated_fleet={("solar", "F0"): False, ("wind", "F0"): True},
        root=tmp_path,
    )
    d = pl.data_dir("ZZZ", tmp_path)
    at = pd.read_parquet(d / "m3_portfolio_atoms_ZZZ.parquet")
    s3 = at[at.technology.eq("solar") & at.cell_id.eq(3)]
    assert set(s3.overlap_state) == {"overlap_identified"}
    s2 = at[at.technology.eq("solar") & at.cell_id.eq(2)]
    assert set(s2.overlap_state) == {"net_new_potential_verified"}
    w = at[at.technology.eq("wind")]
    assert set(w.overlap_state) == {"net_new_potential_not_evaluable"}
    o = pd.read_parquet(d / "m3_overlap_ZZZ.parquet")
    assert o.potential_basis.eq("gross_technical_potential").all() and o.cell_potential_mw.iloc[
        0
    ] == pytest.approx(12.5)


def test_zero_gap_insufficient_potential_and_missing_gap(tmp_path):
    mem, reg = _m2()
    mem.loc[mem.gcm.eq(G1), "national_deficit_mwh_yr"] = 0.0
    reg.loc[reg.gcm.eq(G1) & reg.technology.eq("solar_wind"), "regional_deficit_mwh_yr"] = 0.0
    mem.loc[mem.gcm.eq(G2), "national_deficit_mwh_yr"] = 10_000.0
    pl.build_adaptive_expansion(
        "ZZZ", atoms=_atoms(), m2_members=mem, m2_regions=reg, cfg=_cfg(), root=tmp_path
    )
    mm = pd.read_parquet(pl.data_dir("ZZZ", tmp_path) / "m3_members_ZZZ.parquet")
    assert set(mm[mm.member.eq(M1)].status) == {"zero_gap"}
    z = _row(mm, member=M1, pooling="P1", rule="B0")
    assert z.total_cost_usd_yr == 0.0 and z.uncovered_mwh_yr == 0.0
    big = _row(mm, member=M2, pooling="P1", rule="B0")
    assert big.status == "partially_covered" and big.covered_mwh_yr == pytest.approx(500.0)
    assert big.uncovered_mwh_yr == pytest.approx(9_500.0)
    rho = pd.read_parquet(pl.data_dir("ZZZ", tmp_path) / "m3_rho_ZZZ.parquet")
    zr = _row(rho, member=M1, pooling="P1")
    assert zr.status == "not_applicable" and pd.isna(zr.rho)
    h4 = pd.read_parquet(pl.data_dir("ZZZ", tmp_path) / "m3_h4_ZZZ.parquet")
    assert set(h4[h4.member.eq(M1)].status) == {"zero_gap"}


def test_deterministic_and_provenance(tmp_path):
    mem, reg = _m2()
    a, b = tmp_path / "a", tmp_path / "b"
    pl.build_adaptive_expansion(
        "ZZZ",
        atoms=_atoms().sample(frac=1.0, random_state=3),
        m2_members=mem,
        m2_regions=reg,
        cfg=_cfg(),
        root=a,
    )
    pl.build_adaptive_expansion(
        "ZZZ", atoms=_atoms(), m2_members=mem, m2_regions=reg, cfg=_cfg(), root=b
    )
    pa = json.loads((pl.data_dir("ZZZ", a) / "m3_provenance_ZZZ.json").read_text())
    pb = json.loads((pl.data_dir("ZZZ", b) / "m3_provenance_ZZZ.json").read_text())
    assert (
        pa["output_digests"] == pb["output_digests"]
        and pa["input_digests"]["atoms"] == pb["input_digests"]["atoms"]
    )
    assert pa["solver"].startswith("none") and pa["potential_basis"] == "gross_technical_potential"
    assert pa["cost_metric"] == "lcoe_weighted_annual_energy_cost"
    assert set(pa["row_counts"]) >= {
        "m3_members",
        "m3_portfolio_atoms",
        "m3_regions",
        "m3_rho",
        "m3_transfers",
        "m3_h4",
        "m3_h5",
        "m3_coverage_fleet",
    }


def test_regional_potential_support_ratio_and_supply_curve(built):
    t, _ = built
    rp = t["m3_regional_potential"]
    a = _row(rp, technology="solar", member=M0, region_gid="A")
    assert a.n_cells_005 == 2 and a.n_native_cells == 2 and a.cells_per_native == pytest.approx(1.0)
    sc = t["m3_supply_curve"]
    nat = sc[(sc.technology == "solar") & (sc.member == M0) & sc.region_gid.isna()].sort_values(
        "share_of_potential"
    )
    assert nat.marginal_lcoe_usd_mwh.is_monotonic_increasing and nat.share_of_potential.iloc[
        -1
    ] == pytest.approx(1.0)


def test_empty_rules_refused(tmp_path):
    mem, reg = _m2()
    with pytest.raises(pl.AdaptiveExpansionError, match="no rule"):
        pl.build_adaptive_expansion(
            "ZZZ",
            atoms=_atoms(),
            m2_members=mem,
            m2_regions=reg,
            cfg=AdaptiveExpansionConfig(),
            root=tmp_path,
        )


def test_a_fleet_scenario_without_any_selection_states_it_in_h5_instead_of_omitting_the_rows(tmp_path):
    mem, reg = _m2()
    mem["national_deficit_mwh_yr"] = 0.0
    reg.loc[reg.technology.eq("solar_wind"), "regional_deficit_mwh_yr"] = 0.0
    pl.build_adaptive_expansion("ZZZ", atoms=_atoms(), m2_members=mem, m2_regions=reg, cfg=_cfg(), root=tmp_path)
    h5 = pd.read_parquet(pl.data_dir("ZZZ", tmp_path) / "m3_h5_ZZZ.parquet")
    after = h5[h5.stage.eq("after_selection")]
    assert len(after) == 2 * 2 * 2 * 4  # members x rules x technologies x components
    assert set(after.status) == {"no_selection"} and after.value.isna().all()


# --- H5 climatic components: a stable matrix of components per member (OQ-141) -------------------------------------------------------------------------

SOLAR_COMPONENTS = {"radiation_log_share", "temperature_log_share"}
WIND_COMPONENTS = {"mean_ln_delta_wind", "mean_dt_k"}
RESERVED_AS_STATE = {"not_evaluable", "no_selection", "radiation_temperature"}


def _factors(**override) -> pd.DataFrame:
    rows = []
    for m in (M1, M2):
        for t, c, *_ in BASE:
            row = {"technology": t, "member": m, "cell_id": c, "rsds_factor": 0.95, "temp_factor": 0.98, "wind_factor": 0.9, "dt_k": 2.0}
            row.update(override)
            rows.append(row)
    return pd.DataFrame(rows)


def _wind_only_atoms() -> pd.DataFrame:
    """Solar is far more expensive than wind, so rule B0 covers the gap with wind alone and selects no solar atom."""
    atoms = _atoms()
    atoms.loc[atoms.technology.eq("solar"), "lcoe_S00"] = 1000.0
    return atoms


def _h5(tmp_path, atoms, factors, **cfg) -> pd.DataFrame:
    mem, reg = _m2()
    pl.build_adaptive_expansion("ZZZ", atoms=atoms, m2_members=mem, m2_regions=reg, cfg=_cfg(**cfg), climate_factors=factors, root=tmp_path)
    return pd.read_parquet(pl.data_dir("ZZZ", tmp_path) / "m3_h5_ZZZ.parquet")


def _climatic(h5: pd.DataFrame) -> pd.DataFrame:
    return h5[h5.channel.eq("climatic_c1") & h5.member.ne("ensemble")]


def _components_per_key(h5: pd.DataFrame) -> dict:
    keys = ["technology", "fleet_scenario", "member", "stage", "rule"]
    return {k: set(g.component) for k, g in _climatic(h5).groupby(keys)}


def test_a_technology_without_selected_atoms_keeps_both_components_with_a_null_value_and_no_selection(tmp_path):
    h5 = _h5(tmp_path, _wind_only_atoms(), _factors())
    c1 = _climatic(h5)
    empty = c1[c1.technology.eq("solar") & c1.stage.eq("after_selection") & c1.status.eq("no_selection")]
    assert len(empty), "the case under test did not occur: some solar selection must be empty"
    assert set(empty.component) == SOLAR_COMPONENTS and empty.value.isna().all() and set(empty.basis) == {"not_evaluable"}
    assert set(c1.component) == SOLAR_COMPONENTS | WIND_COMPONENTS
    assert not RESERVED_AS_STATE & set(h5.component)
    for (tech, *_), comps in _components_per_key(h5).items():
        assert comps == (SOLAR_COMPONENTS if tech == "solar" else WIND_COMPONENTS)


def test_every_member_has_the_same_components_whether_or_not_it_selects_the_technology(tmp_path):
    h5 = _h5(tmp_path, _wind_only_atoms(), _factors())
    c1 = _climatic(h5)
    for (tech, fleet, rule, stage), g in c1.groupby(["technology", "fleet_scenario", "rule", "stage"]):
        expected = SOLAR_COMPONENTS if tech == "solar" else WIND_COMPONENTS
        counts = g.groupby("component").member.nunique()
        assert set(counts.index) == expected and set(counts) == {2}, (tech, fleet, rule, stage)


def test_the_calculable_shares_keep_the_exact_log_formula_and_value(tmp_path):
    import math

    h5 = _h5(tmp_path, _atoms(), _factors())
    sol = _climatic(h5)
    sol = sol[sol.technology.eq("solar") & sol.status.eq("evaluated")]
    assert len(sol)
    lr, lt = math.log(0.95), math.log(0.98)
    expected = {"radiation_log_share": lr / (lr + lt), "temperature_log_share": lt / (lr + lt)}
    for comp, value in expected.items():
        assert sol[sol.component.eq(comp)].value.to_numpy() == pytest.approx(value)
    wind = _climatic(h5)
    wind = wind[wind.technology.eq("wind") & wind.status.eq("evaluated")]
    assert wind[wind.component.eq("mean_dt_k")].value.to_numpy() == pytest.approx(2.0)
    assert wind[wind.component.eq("mean_ln_delta_wind")].value.to_numpy() == pytest.approx(math.log(0.9))


def test_without_the_climate_factors_every_component_is_stated_not_evaluable_never_named_as_a_state(tmp_path):
    h5 = _h5(tmp_path, _atoms(), None)
    c1 = _climatic(h5)
    assert set(c1.status) == {"not_evaluable"} and c1.value.isna().all()
    assert set(c1.component) == SOLAR_COMPONENTS | WIND_COMPONENTS
    assert not RESERVED_AS_STATE & set(h5.component)


def test_factors_missing_for_selected_atoms_are_not_evaluable_and_not_no_selection(tmp_path):
    h5 = _h5(tmp_path, _atoms(), _factors(rsds_factor=float("nan")))
    sol = _climatic(h5)
    sol = sol[sol.technology.eq("solar") & sol.stage.eq("after_selection")]
    chosen = sol[sol.status.eq("not_evaluable")]
    assert len(chosen) and set(chosen.component) == SOLAR_COMPONENTS and chosen.value.isna().all()
    assert not RESERVED_AS_STATE & set(h5.component)


def test_no_selection_is_never_a_zero_and_the_hydro_row_is_unchanged(tmp_path):
    h5 = _h5(tmp_path, _wind_only_atoms(), _factors())
    c1 = _climatic(h5)
    assert not (c1.status.eq("no_selection") & c1.value.notna()).any()
    hy = h5[h5.technology.eq("hydro")]
    assert len(hy) == 1 and hy.component.iloc[0] == "prevalence_robust_negative"


def _legacy_digest(df):
    import hashlib

    cols = sorted(df.columns)
    d = df[cols].sort_values(cols, kind="mergesort", na_position="last").reset_index(drop=True)
    return hashlib.sha256(d.to_csv(index=False).encode("utf-8")).hexdigest()


@pytest.mark.parametrize("n", [0, 1, 5, 100, 1000])
def test_the_digest_is_the_sorted_csv_hash_whatever_the_chunk_size(n, monkeypatch):
    """The chunked digest equals the hash of the whole sorted CSV (ties, NaN and None last, booleans, floats), across chunk boundaries."""
    monkeypatch.setattr(pl, "_DIGEST_CHUNK_ROWS", 7)
    rng = np.random.default_rng(0)
    df = pd.DataFrame(
        {
            "z": rng.choice(["b", "a", None, "c"], n),
            "a": rng.choice([1.0, np.nan, 2.5, -1.0], n),
            "m": rng.integers(0, 3, n),
            "t": rng.choice([True, False], n),
            "u": rng.choice([None, "q"], n),
            "x": rng.random(n).round(1),
        }
    )
    assert pl._digest(df) == _legacy_digest(df)
    assert pl._digest(df.iloc[::-1]) == _legacy_digest(df)


def test_member_blocks_keep_input_order_and_add_the_atom_id():
    atoms = pd.DataFrame(
        {
            "technology": ["wind", "solar", "wind", "solar"],
            "land_scenario": ["central"] * 4,
            "member": ["m1", "m0", "m1", "m0"],
            "cell_id": [7, 3, 5, 9],
        }
    )
    block, positions = pl._member_blocks(atoms)
    b = block("central", "m1")
    assert list(b["cell_id"]) == [7, 5]
    assert list(b["atom_id"]) == pl._atom_ids(b)
    assert block("central", "missing") is None
    assert sorted(positions) == [("central", "m0"), ("central", "m1")]
