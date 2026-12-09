"""H1 and H2 (M-F7-14): statistics, decision branches, null model, reproducibility. Rules are passed in; none has a default."""

from __future__ import annotations

import numpy as np
import pytest

from geofrea.fleet_risk import hypotheses as HY

pytestmark = pytest.mark.unit

NCOMB = 9


def _world(s_a: float, s_b: float, n: int = 12):
    p = np.full(2 * n, 100.0)
    region = np.array(["A"] * n + ["B"] * n)
    s = np.empty((NCOMB, 2 * n))
    s[:, :n], s[:, n:] = s_a, s_b
    return p, s, region


RULE1 = HY.H1Rule(
    min_region_plants=3,
    min_region_capacity_share=0.1,
    min_cancellation=0.1,
    alpha=0.05,
    n_perm=199,
    seed=7,
)


def test_regional_coherence_by_hand():
    p = np.array([100.0, 100.0, 100.0, 100.0])
    s = np.array([-0.2, -0.2, 0.2, 0.2])
    r = np.array(["a", "a", "b", "b"])
    assert np.isclose(HY.regional_coherence(p, s, r), 1.0)  # each region moves one way
    assert np.isclose(HY.regional_coherence(p, np.array([-0.2, 0.2, -0.2, 0.2]), r), 0.0)
    assert np.isnan(HY.regional_coherence(p, np.zeros(4), r))


def test_h1_without_a_rule_reports_statistics_and_no_decision():
    p, s, r = _world(-0.3, 0.2)
    out = HY.evaluate_h1(p, s, r, None)
    assert out["decision"] == "not_evaluated"
    assert np.allclose(out["cancellation"], 1 - 120 / 600) and np.allclose(out["coherence"], 1.0)
    assert np.allclose(out["s_region"], [[-0.3, 0.2]] * NCOMB)


def test_h1_supported_when_regions_have_opposite_robust_signs_and_coherence_beats_the_null():
    p, s, r = _world(-0.3, 0.2)
    out = HY.evaluate_h1(p, s, r, RULE1, confirmatory=True)
    assert out["decision"] == "supported" and out["robust_negative_and_positive"]
    assert out["robust_sign"] == {"A": -1, "B": 1}
    assert (
        np.all(out["p_values"] <= 1 / 100 + 1e-9) and out["share_combinations_cancellation"] == 1.0
    )


@pytest.mark.parametrize(
    "s_a, s_b",
    [(-0.3, -0.1), (0.3, 0.1)],  # no region of the other sign
)
def test_h1_needs_both_signs(s_a, s_b):
    p, s, r = _world(s_a, s_b)
    assert HY.evaluate_h1(p, s, r, RULE1)["decision"] == "not_supported"


def test_h1_not_supported_when_plants_offset_inside_each_region():
    n = 12
    p = np.full(2 * n, 100.0)
    r = np.array(["A"] * n + ["B"] * n)
    row = np.tile([-0.3, 0.3], n)  # alternating inside both regions: no regional sign at all
    s = np.tile(row, (NCOMB, 1))
    out = HY.evaluate_h1(p, s, r, RULE1)
    assert out["decision"] == "not_supported" and not out["robust_negative_and_positive"]


def test_h1_rule_numbers_change_the_decision_and_regions_below_the_minimum_do_not_count():
    p, s, r = _world(-0.3, 0.2)
    high_floor = HY.H1Rule(3, 0.1, 0.95, 0.05, 99, 7)  # cancellation is 0.8: below the floor
    assert HY.evaluate_h1(p, s, r, high_floor)["decision"] == "not_supported"
    too_big = HY.H1Rule(13, 0.1, 0.1, 0.05, 99, 7)  # no region has 13 plants
    out = HY.evaluate_h1(p, s, r, too_big)
    assert out["decision"] == "not_supported" and len(out["eligible_regions"]) == 0


def test_h1_is_reproducible_with_the_seed_and_validates_the_rule():
    p, s, r = _world(-0.3, 0.2)
    rng = np.random.default_rng(3)
    s = s + rng.normal(0, 0.05, s.shape)
    a, b = HY.evaluate_h1(p, s, r, RULE1), HY.evaluate_h1(p, s, r, RULE1)
    assert np.array_equal(a["p_values"], b["p_values"])
    with pytest.raises(ValueError):
        HY.evaluate_h1(p, s, r, HY.H1Rule(3, 0.1, 0.1, 1.5, 99, 7))


RULE2 = HY.H2Rule(top_fraction=0.1, min_plants=10, min_top_share=0.5, min_excess_over_capacity=0.1)


def _h2_world(kind: str, n: int = 20):
    p = np.full(n, 50.0)
    s = np.full((NCOMB, n), -0.1)
    if kind == "exposure":  # three plants are both large and strongly exposed
        p[:3], s[:, :3] = 500.0, -0.9
    elif (
        kind == "capacity"
    ):  # two plants hold almost all the capacity, every plant has the same sensitivity
        p[:] = 10.0
        p[:2] = 1000.0
    return p, s, np.array([f"r{i % 4}" for i in range(n)])


def test_h2_statistics_without_a_rule():
    p, s, r = _h2_world("exposure")
    out = HY.evaluate_h2(p, s, r, None)
    assert out["decision"] == "not_evaluated" and out["n_robust_negative"] == 20
    assert np.isnan(out["top_share_exposure"]).all()  # no fraction, no top share
    assert np.all(out["gini_plants"] > 0.5)


def test_h2_supported_when_exposure_is_concentrated_beyond_the_capacity():
    p, s, r = _h2_world("exposure")
    out = HY.evaluate_h2(p, s, r, RULE2)
    exposure = np.concatenate([np.full(3, 450.0), np.full(17, 5.0)])
    assert np.allclose(
        out["top_share_exposure"], 900 / exposure.sum()
    )  # the 2 largest of 20 plants
    assert np.allclose(out["top_share_capacity"], 1000 / 2350)
    assert out["decision"] == "supported" and out["share_combinations_holding"] == 1.0


def test_h2_does_not_mistake_a_concentrated_fleet_for_concentrated_exposure():
    p, s, r = _h2_world("capacity")
    out = HY.evaluate_h2(p, s, r, RULE2)
    assert np.all(out["top_share_exposure"] > 0.5)  # high concentration ...
    assert np.allclose(
        out["top_share_exposure"], out["top_share_capacity"]
    )  # ... that the capacity alone explains
    assert out["decision"] == "not_supported"


def test_h2_not_supported_when_exposure_is_even_or_the_group_is_small():
    p, s, r = _h2_world("even")
    assert HY.evaluate_h2(p, s, r, RULE2)["decision"] == "not_supported"
    p, s, r = _h2_world("exposure", n=8)
    out = HY.evaluate_h2(p, s, r, RULE2)
    assert out["decision"] == "not_evaluable" and out["reason"] == "too_few_robust_negative_plants"


def test_h2_uses_only_plants_with_a_robust_negative_sign():
    p, s, r = _h2_world("exposure")
    s[:, 5] = 0.4  # a robust gain is not an exposure candidate
    out = HY.evaluate_h2(p, s, r, RULE2)
    assert out["n_robust_negative"] == 19 and 5 not in out["robust_negative_index"]


def test_h2_rule_numbers_move_the_decision_and_the_fraction_is_validated():
    p, s, r = _h2_world("exposure")
    strict = HY.H2Rule(0.1, 10, 0.9, 0.1)  # top share is 0.63: below this floor
    assert HY.evaluate_h2(p, s, r, strict)["decision"] == "not_supported"
    with pytest.raises(ValueError):
        HY.evaluate_h2(p, s, r, HY.H2Rule(1.5, 10, 0.5, 0.1))


def test_cell_permutation_keeps_the_plants_of_a_cell_together():
    p, s, r = _world(-0.3, 0.2)
    cell = np.array(["a"] * 12 + ["b"] * 12)  # one hydrological cell per region
    by_plant = HY.cell_permutation_pvalues(p, s, r, None, 99, 1)
    by_cell = HY.cell_permutation_pvalues(p, s, r, cell, 99, 1)
    assert np.all(by_plant <= 0.02)  # plants treated as independent: "significant"
    assert np.all(by_cell == 1.0)  # two cells swap and R cannot change: no evidence from two cells


def test_the_p_value_is_descriptive_unless_made_confirmatory():
    p, s, r = _world(-0.3, 0.2)
    cell = np.array(["a"] * 12 + ["b"] * 12)
    out = HY.evaluate_h1(p, s, r, RULE1, cell=cell)
    assert out["p_value_role"] == "descriptive" and out["decision"] == "supported"
    assert out["evidential_status"] == "descriptive_not_confirmatory"
    conf = HY.evaluate_h1(p, s, r, RULE1, cell=cell, confirmatory=True)
    assert conf["p_value_role"] == "confirmatory" and conf["decision"] == "not_supported"


def test_h1_is_threshold_sensitive_when_the_alternatives_disagree():
    n = 6
    p = np.full(2 * n, 100.0)
    r = np.array(["A"] * n + ["B"] * n)
    s = np.empty((NCOMB, 2 * n))
    s[:, :n], s[:, n:] = (
        -0.3,
        0.05,
    )  # cancellation 1 - 0.25/0.75 .. = 0.667 for gross 1.8/0.3 ... see below
    rule = HY.H1Rule(5, 0.05, 0.20, 0.05, 49, 1)
    out = HY.evaluate_h1(p, s, r, rule)
    assert out["decision"] == "supported" and out["classification"] == "robust_supported"
    big = HY.H1Rule(
        5, 0.05, 0.70, 0.05, 49, 1
    )  # the alternatives 0.10 / 0.20 now supported, main is not
    assert HY.evaluate_h1(p, s, r, big)["classification"] == "threshold_sensitive"


def test_h2_not_evaluable_without_exposure_and_ranks_by_exposure_with_ceil():
    p = np.full(20, 50.0)
    s = np.full((NCOMB, 20), 0.1)
    assert HY.evaluate_h2(p, s, np.array(["r"] * 20), RULE2)["decision"] == "not_evaluable"
    p, s, r = _h2_world("exposure", n=21)  # ceil(0.1 * 21) = 3 plants: the three exposed ones
    out = HY.evaluate_h2(p, s, r, RULE2)
    assert np.allclose(out["top_share_capacity"], 1500 / (1500 + 18 * 50))
    assert out["decision"] == "supported"


def test_h2_classification_flags_threshold_sensitivity():
    p, s, r = _h2_world("exposure", n=15)
    out = HY.evaluate_h2(
        p, s, r, HY.H2Rule(0.2, 10, 0.6, 0.2)
    )  # supported, but not evaluable with 20 plants
    assert (
        out["decision"] == "supported"
        and len(out["alternatives"]) == 16
        and out["classification"] == "threshold_sensitive"
    )
