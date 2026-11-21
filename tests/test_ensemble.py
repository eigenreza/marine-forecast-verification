import math

import numpy as np
import pytest

from mfv.verify.ensemble import crps_ensemble, crps_fair, rank_histogram, spread_error_ratio


def test_fair_crps_hand_example():
    # Members 0 and 2, observation 1: mean |x - y| = 1, pair term 4 / (2 * 2 * 1) = 1.
    assert crps_fair(np.array([[0.0, 2.0]]), np.array([1.0]))[0] == pytest.approx(0.0)
    # Standard (non-fair) estimator: 1 - 4 / (2 * 4) = 0.5.
    assert crps_ensemble(np.array([[0.0, 2.0]]), np.array([1.0]))[0] == pytest.approx(0.5)


def test_crps_of_a_single_member_is_absolute_error():
    assert crps_fair(np.array([[3.0]]), np.array([1.0]))[0] == pytest.approx(2.0)
    assert crps_ensemble(np.array([[3.0]]), np.array([1.0]))[0] == pytest.approx(2.0)


def test_crps_matches_closed_form_for_a_large_normal_ensemble():
    rng = np.random.default_rng(0)
    members = rng.normal(0.0, 1.0, size=(1, 20000))
    y = np.array([0.5])
    phi = math.exp(-0.5 * 0.25) / math.sqrt(2 * math.pi)
    cdf = 0.5 * (1 + math.erf(0.5 / math.sqrt(2)))
    exact = 0.5 * (2 * cdf - 1) + 2 * phi - 1 / math.sqrt(math.pi)
    assert crps_fair(members, y)[0] == pytest.approx(exact, abs=0.01)


def test_crps_ignores_missing_members():
    a = crps_fair(np.array([[0.0, 2.0, np.nan]]), np.array([1.0]))
    assert a[0] == pytest.approx(0.0)


def test_spread_error_ratio_hand_example():
    # Two cells, members {0, 2} and {1, 3}; observations 1 and 2 (ensemble means are exact).
    members = np.array([[0.0, 2.0], [1.0, 3.0]])
    obs = np.array([2.0, 2.0])
    # Unbiased member variance = 2 for both cells; (M + 1) / M = 1.5 -> spread sqrt(3).
    # Ensemble-mean errors: -1 and 0 -> RMSE sqrt(0.5).
    assert spread_error_ratio(members, obs) == pytest.approx(math.sqrt(3) / math.sqrt(0.5))


def test_rank_histogram_extremes_and_ties():
    members = np.array([[1.0, 2.0, 3.0], [1.0, 2.0, 3.0], [1.0, 1.0, 1.0]])
    obs = np.array([0.0, 9.0, 1.0])
    counts = rank_histogram(members, obs, seed=0)
    assert counts.sum() == 3 and len(counts) == 4
    assert counts[0] >= 1 and counts[3] >= 1


def test_rank_histogram_ties_are_spread_by_a_fixed_seed():
    members = np.ones((4000, 3))
    obs = np.ones(4000)
    counts = rank_histogram(members, obs, seed=1)
    assert np.all(np.abs(counts / 4000 - 0.25) < 0.03)
    np.testing.assert_array_equal(counts, rank_histogram(members, obs, seed=1))
