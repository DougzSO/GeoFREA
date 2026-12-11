"""M3 kernels against manual solutions (DEC-130 to DEC-142). Synthetic only."""

from __future__ import annotations

import math

import numpy as np
import pytest

from geofrea.adaptive_expansion import kernels as k
from geofrea.adaptive_expansion.config import AdaptiveExpansionConfig, load_config
from geofrea.adaptive_expansion.contracts import (
    CLASS_ADVERSE,
    CLASS_FAVOURABLE,
    CLASS_INDETERMINATE,
    CLASS_NO_SUPPORT,
    CLASS_UNAVAILABLE,
)

E = np.array([10.0, 20.0, 30.0, 40.0])
L = np.array([50.0, 30.0, 40.0, 30.0])
KEYS = np.array([k.atom_id("solar", i) for i in (1, 2, 3, 4)])


def test_b0_matches_manual_fractional_fill():
    # order: atom2 (30, id2), atom4 (30, id4), atom3 (40), atom1 (50); target 35 = 20 + 15 of atom4
    f = k.fill_fractional(E, L, KEYS, 35.0)
    assert f.x.tolist() == pytest.approx([0.0, 1.0, 0.0, 0.375])
    assert f.covered == pytest.approx(35.0)
    assert f.cost == pytest.approx(20 * 30 + 15 * 30)
    assert (f.n_used, f.n_saturated) == (2, 1)


def test_tie_break_is_by_atom_id_and_deterministic():
    keys = np.array([k.atom_id("wind", i) for i in (9, 3, 5)])
    e = np.array([5.0, 5.0, 5.0])
    lc = np.array([10.0, 10.0, 10.0])
    f1 = k.fill_fractional(e, lc, keys, 5.0)
    f2 = k.fill_fractional(e[::-1], lc[::-1], keys[::-1], 5.0)
    assert f1.x.tolist() == [0.0, 1.0, 0.0]  # id 3 wins
    assert f2.x.tolist() == [0.0, 1.0, 0.0][::-1]


def test_ineligible_atoms_are_excluded():
    e = np.array([0.0, 10.0, 10.0, float("nan")])
    lc = np.array([float("inf"), 20.0, float("inf"), 5.0])
    f = k.fill_fractional(e, lc, np.arange(4), 100.0)
    assert f.reachable == pytest.approx(10.0)
    assert f.x.tolist() == [0.0, 1.0, 0.0, 0.0]


def test_solution_statuses_and_conservation():
    full = k.solve(E, L, KEYS, 50.0)
    assert full.status == "fully_covered" and full.covered + full.uncovered == pytest.approx(50.0)
    part = k.solve(E, L, KEYS, 500.0)
    assert part.status == "partially_covered" and part.covered == pytest.approx(100.0)
    assert part.covered + part.uncovered == pytest.approx(500.0)
    zero = k.solve(E, L, KEYS, 0.0)
    assert zero.status == "zero_gap" and zero.cost == 0.0
    none = k.solve(np.zeros(3), np.ones(3), np.arange(3), 10.0)
    assert none.status == "uncoverable" and none.uncovered == pytest.approx(10.0)
    assert k.solve(E, L, KEYS, None).status == "not_evaluable"
    assert k.solve(E, L, KEYS, float("nan")).status == "not_evaluable"


def test_rule_i_is_subset_and_rho_at_least_one():
    mask = np.array([True, False, True, False])  # excludes the two cheapest atoms
    i = k.solve(E, L, KEYS, 30.0, mask)
    assert i.x[1] == 0.0 and i.x[3] == 0.0
    cost_b0, cov = k.cost_at_energy(E, L, KEYS, i.covered)
    assert cov == pytest.approx(i.covered)
    rho, st = k.rho_values(i.cost, cost_b0, i.covered)
    assert st == "ok" and rho >= 1.0


def test_rho_never_infinite_and_flags_below_one():
    assert k.rho_values(5.0, 0.0, 0.0) == (None, "not_applicable")
    assert k.rho_values(None, 1.0, 1.0)[1] == "not_evaluable"
    rho, st = k.rho_values(0.5, 1.0, 1.0)
    assert st == "comparability_audit_required" and rho == pytest.approx(0.5)


def test_rho_descriptive_share():
    assert k.share_at_least([1.0, 1.1, 1.3, None], 0.05) == pytest.approx(2 / 3)
    assert k.share_at_least([], 0.05) is None


def test_p0_covers_no_more_than_p1_and_deficit_is_larger():
    e = np.array([10.0, 10.0, 10.0, 10.0])
    lc = np.array([1.0, 2.0, 3.0, 4.0])
    keys = np.array([k.atom_id("solar", i) for i in range(4)])
    reg = np.array(["A", "A", "B", "B"], dtype=object)
    p0 = k.solve_p0(e, lc, keys, reg, {"A": 25.0, "B": 5.0})
    assert p0["A"].covered == pytest.approx(20.0) and p0["A"].status == "partially_covered"
    assert p0["B"].covered == pytest.approx(5.0) and p0["B"].status == "fully_covered"
    p1 = k.solve_p1(e, lc, keys, 30.0)  # national deficit is below the sum of regional deficits
    assert (
        p1.covered == pytest.approx(30.0) and p1.cost <= sum(s.cost for s in p0.values()) + 10.0 * 3
    )
    assert sum(s.uncovered for s in p0.values()) > p1.uncovered


def test_implied_transfers_conserve_and_are_diagnostic():
    rows = k.implied_transfers({"A": 30.0, "B": 0.0, "C": 5.0}, {"A": 10.0, "B": 12.0, "C": 8.0})
    out = {}
    for r, s, v in rows:
        out[r] = out.get(r, 0.0) + v
        assert r != s
    assert sum(v for _, _, v in rows) == pytest.approx(min(20.0, 15.0))
    assert out == {"A": pytest.approx(15.0)}
    assert k.implied_transfers({"A": 1.0}, {"A": 2.0}) == []


def test_region_classes_never_low_risk_and_never_inferred():
    rc = k.resolve_region_class
    assert rc(False, True, CLASS_FAVOURABLE) == CLASS_UNAVAILABLE
    assert rc(True, False, None) == CLASS_NO_SUPPORT
    assert rc(True, True, None) == CLASS_UNAVAILABLE
    assert rc(True, True, "strange") == CLASS_UNAVAILABLE
    assert rc(True, True, CLASS_ADVERSE) == CLASS_ADVERSE
    assert rc(True, True, CLASS_INDETERMINATE) == CLASS_INDETERMINATE
    m = k.favourable_mask(
        [CLASS_FAVOURABLE, CLASS_ADVERSE, CLASS_INDETERMINATE, CLASS_NO_SUPPORT, CLASS_UNAVAILABLE]
    )
    assert m.tolist() == [True, False, False, False, False]


def test_h4b_decomposition_and_edge_cases():
    d = k.h4b_decomposition(c_mm=130.0, c_mr=110.0, c_rm=120.0, c_rr=100.0, gap=50.0)
    assert d["status"] == "comparable"
    assert (d["effect_potential"], d["effect_cost"], d["total_difference"]) == (10.0, 20.0, 30.0)
    assert d["interaction_residual"] == pytest.approx(0.0)
    d2 = k.h4b_decomposition(140.0, 110.0, 120.0, 100.0, 50.0)
    assert d2["interaction_residual"] == pytest.approx(10.0)
    assert k.h4b_decomposition(1.0, 1.0, 1.0, 1.0, 0.0)["status"] == "zero_gap"
    assert k.h4b_decomposition(130.0, 110.0, None, None, 50.0)["status"] == "not_comparable"
    assert k.h4b_decomposition(None, 110.0, 120.0, 100.0, 50.0)["status"] == "uncoverable"


def test_native_support_bilinear_and_support_id():
    ids, w, st, sid = k.native_support(0.0, 0.0)  # midway between four centres
    assert st == "native_support" and len(ids) == 4 and sum(w) == pytest.approx(1.0)
    assert w == pytest.approx((0.25, 0.25, 0.25, 0.25)) and sid == "n" + "-".join(
        map(str, sorted(ids))
    )
    ids1, w1, _, _ = k.native_support(89.75 - 0.5 * 10, -179.75 + 0.5 * 20)  # exactly on a centre
    assert ids1 == (10 * 720 + 20,) and w1 == pytest.approx((1.0,))
    near = k.native_support(0.05, 0.05)
    assert near[3] != k.native_support(0.2, 0.2)[3] or near[0] == k.native_support(0.2, 0.2)[0]
    assert k.native_support(95.0, 0.0)[2] == "outside_native_lattice"
    assert k.native_support(0.0, 200.0)[3] is None


def test_overlap_states_never_net_without_proof():
    assert k.overlap_state(False, 3, False) == "gross_potential"
    assert k.overlap_state(True, 2, True) == "overlap_identified"
    assert k.overlap_state(True, 0, True) == "net_new_potential_not_evaluable"
    assert k.overlap_state(True, 0, False) == "net_new_potential_verified"


def test_log_shares_exact_and_domain():
    sh, ok = k.log_shares({"rad": 0.9, "temp": 0.95})
    assert ok and sum(sh.values()) == pytest.approx(1.0)
    assert sh["rad"] == pytest.approx(math.log(0.9) / math.log(0.9 * 0.95))
    sh2, ok2 = k.log_shares({"rad": -0.1, "temp": 1.0})
    assert not ok2 and all(math.isnan(v) for v in sh2.values())
    assert k.dominant_channel({"b": -0.3, "a": 0.3, "c": None}) == "a"
    iso = k.isolated_effects(-0.10, -0.06, -0.03)
    assert iso["interaction"] == pytest.approx(-0.01)


def test_config_axes_are_validated(tmp_path):
    assert load_config(tmp_path / "missing.yaml") == AdaptiveExpansionConfig()
    p = tmp_path / "c.yaml"
    p.write_text("rules: [B0, EPS]\npooling_modes: [P0]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not implemented"):
        load_config(p)
    p.write_text("rules: [I]\npooling_modes: [P0]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="mandatory"):
        load_config(p)
    p.write_text("rules: [B0]\npooling_modes: [P1]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="P0"):
        load_config(p)
    p.write_text("rules: [B0]\nsolver: x\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(p)
