"""Analytical tests of the M1 kernels: sensitivity, exposure, index, sign agreement (U-09), H1/H2 statistics, association classes."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from geofrea.fleet_risk import association as A
from geofrea.fleet_risk import hydro_metrics as H

pytestmark = pytest.mark.unit


def test_sensitivity_is_delta_minus_one_and_rejects_negative_ratios():
    assert np.allclose(H.sensitivity(np.array([0.8, 1.0, 1.25])), [-0.2, 0.0, 0.25])
    assert np.isnan(H.sensitivity(np.array([np.nan]))[0])
    with pytest.raises(H.MetricError):
        H.sensitivity(np.array([-0.1]))


def test_exposure_counts_only_reductions_and_is_capacity_not_energy():
    L = H.exposure(np.array([100.0, 50.0, 10.0]), np.array([-0.2, 0.3, 0.0]))
    assert np.allclose(L, [20.0, 0.0, 0.0])


def test_weighted_index_by_hand_and_nan_handling():
    assert np.isclose(
        H.weighted_index(np.array([100.0, 300.0]), np.array([-0.2, 0.1])), (-20 + 30) / 400
    )
    assert np.isclose(
        H.weighted_index(np.array([100.0, 300.0]), np.array([-0.2, np.nan])), -0.2
    )  # undefined S leaves the denominator too
    assert np.isnan(H.weighted_index(np.array([1.0]), np.array([np.nan])))
    with pytest.raises(H.MetricError):
        H.weighted_index(np.array([-1.0]), np.array([0.1]))


def test_two_thirds_sign_agreement_boundaries():
    s = np.array(
        [
            [-1, -1, 1, 1],
            [-1, -1, 1, -1],
            [-1, 1, 1, np.nan],
            [1, 1, -1, 1],
            [1, -1, -1, np.nan],
            [1, 1, 1, np.nan],
        ],
        dtype=float,
    )
    # col0: 3 neg / 3 pos (0.5) -> none; col1: 3 neg/6 -> none; col2: 4 pos/6 = 2/3 -> positive (boundary counts); col3: 1 neg of 3 voters, 2 pos = 2/3 -> positive
    sign, share = H.sign_agreement(s)
    assert list(sign) == [0, 0, 1, 1]
    assert np.isclose(share[2], 4 / 6) and np.isclose(share[3], 2 / 3)
    sign2, _ = H.sign_agreement(np.full((3, 1), np.nan))
    assert sign2[0] == 0


def test_cancellation_index_h1():
    region = np.array(["a", "a", "b"])
    p = np.array([100.0, 100.0, 100.0])
    # regions a (-40) and b (+20): net -20, gross 60 -> 1 - 20/60
    assert np.isclose(H.cancellation_index(p, np.array([-0.2, -0.2, 0.2]), region), 1 - 20 / 60)
    assert np.isclose(
        H.cancellation_index(p, np.array([-0.1, -0.1, -0.1]), region), 0.0
    )  # same sign everywhere: no cancellation
    assert np.isnan(H.cancellation_index(p, np.zeros(3), region))


def test_concentration_statistics_h2():
    assert np.isclose(H.gini(np.array([1.0, 1.0, 1.0, 1.0])), 0.0)
    assert np.isclose(H.gini(np.array([0.0, 0.0, 0.0, 4.0])), 0.75)
    assert np.isclose(H.top_share(np.array([70.0, 10.0, 10.0, 10.0]), 0.25), 0.7)
    assert np.isnan(H.top_share(np.zeros(3), 0.5))
    with pytest.raises(H.MetricError):
        H.top_share(np.array([1.0]), 0.0)
    with pytest.raises(TypeError):
        H.top_share(np.array([1.0]))  # no default threshold: it is pre-registered


def test_exposure_interval_basin_level():
    lo, hi = H.exposure_interval(
        np.array([100.0, 100.0]), np.array([-0.3, 0.1]), np.array([0.2, 0.4])
    )
    assert np.isclose(lo, 0.0) and np.isclose(hi, 30.0)
    with pytest.raises(H.MetricError):
        H.exposure_interval(np.array([1.0]), np.array([0.5]), np.array([0.1]))


def test_calibration_is_the_p95_of_exact_plants_and_refuses_tiny_samples():
    d = np.arange(1, 101, dtype=float)
    assert np.isclose(A.calibrate_max_distance(d), np.quantile(d, 0.95))
    with pytest.raises(A.AssociationError):
        A.calibrate_max_distance(np.arange(5, dtype=float))


def plants():
    return pd.DataFrame(
        {
            "country_iso3": ["X", "X", "X", "X", "X", "X"],
            "capacity_mw": [100.0, 50.0, 40.0, 30.0, 20.0, 10.0],
            "location_accuracy": ["exact", "exact", "exact", "approximate", "approximate", "exact"],
            "dist_nearest_m": [300.0, 900.0, 300.0, 5000.0, 5000.0, np.nan],
            "n_basins_within_limit": [1, 1, 2, 0, 0, 0],
            "n_basins_candidate": [1, 1, 2, 1, 3, 0],
        }
    )


def test_classes_reliable_approximate_unassociated():
    k = A.classify(plants(), max_distance_m=500.0)
    assert list(k) == [
        "reliable",
        "unassociated",
        "unassociated",
        "approximate",
        "unassociated",
        "unassociated",
    ]
    # exact but too far (900 m); exact with two basins within the limit (ambiguous); approximate with several candidate basins; no reach at all


def test_approximate_coordinates_are_never_reliable():
    p = plants()
    p["dist_nearest_m"] = 1.0
    p["n_basins_within_limit"] = 1
    k = A.classify(p, 500.0)
    assert (k[p["location_accuracy"] == "approximate"] != "reliable").all()


def test_coverage_reports_count_and_capacity_for_every_class_even_when_empty():
    p = plants()
    c = A.coverage(p, A.classify(p, 500.0))
    assert set(c["_class"]) == set(A.CLASSES) and len(c) == 3
    r = c.set_index("_class")
    assert np.isclose(r.loc["reliable", "share_capacity"], 100 / 250) and np.isclose(
        r["share_capacity"].sum(), 1.0
    )
    assert r.loc["reliable", "n"] == 1 and r["n"].sum() == 6


def test_missing_columns_stop_the_classification():
    with pytest.raises(A.AssociationError):
        A.classify(plants().drop(columns=["dist_nearest_m"]), 500.0)
