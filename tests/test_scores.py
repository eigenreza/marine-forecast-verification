import math

import numpy as np
import pytest

from mfv.verify import scores as sc


def test_basic_scores_against_hand_values():
    e = np.array([1.0, -1.0, 3.0, 0.0])
    assert sc.rmse(e) == pytest.approx(math.sqrt(11 / 4))
    assert sc.bias(e) == pytest.approx(0.75)
    assert sc.mae(e) == pytest.approx(1.25)
    assert sc.within(e, 2.0) == pytest.approx(0.75)


def test_within_counts_the_boundary():
    assert sc.within(np.array([2.0, -2.0, 2.0001]), 2.0) == pytest.approx(2 / 3)


def test_rmse_is_pooled_not_mean_of_daily():
    day1, day2 = np.array([1.0, -1.0]), np.array([3.0, 0.0])
    stats = sc.DailyStats.from_errors([day1, day2])
    assert stats.pooled_rmse() == pytest.approx(math.sqrt(11 / 4))
    mean_of_daily = (sc.rmse(day1) + sc.rmse(day2)) / 2
    assert stats.pooled_rmse() != pytest.approx(mean_of_daily)


def test_sufficient_stats_recover_bias_mae_and_within():
    stats = sc.DailyStats.from_errors([np.array([1.0, -1.0]), np.array([3.0, 0.0])])
    assert stats.pooled_bias() == pytest.approx(0.75)
    assert stats.pooled_mae() == pytest.approx(1.25)
    assert stats.pooled_within() == pytest.approx(0.75)
    assert stats.n_cells == 4 and stats.n_days == 2


def test_closest_shares_split_ties():
    abs_err = np.array([[0.5, 1.0, 2.0], [1.0, 1.0, 3.0]])  # cells x forecasts
    np.testing.assert_allclose(sc.closest_share(abs_err), [0.75, 0.25, 0.0])


def test_skill_against_reference_is_percent_rmse_difference():
    assert sc.skill_vs_reference(1.8, 2.0) == pytest.approx(-10.0)


def test_vector_rmse():
    du = np.array([3.0, 0.0])
    dv = np.array([4.0, 0.0])
    assert sc.vector_rmse(du, dv) == pytest.approx(math.sqrt(25 / 2))


def test_direction_difference_wraps():
    np.testing.assert_allclose(
        sc.direction_diff(np.array([350.0, 10.0, 180.0]), np.array([10.0, 350.0, 0.0])),
        [-20.0, 20.0, -180.0],
    )


def test_direction_from_components_is_meteorological():
    # Wind blowing from the north (towards the south): v < 0, direction 0 / 360.
    np.testing.assert_allclose(
        sc.direction_from(np.array([0.0, -1.0, 0.0]), np.array([-1.0, 0.0, 1.0])),
        [0.0, 90.0, 180.0],
    )


def test_direction_scores_only_above_five_metres_per_second():
    fdir = np.array([10.0, 50.0])
    sdir = np.array([0.0, 0.0])
    sspeed = np.array([6.0, 4.0])
    mean_abs, mean_signed, n = sc.direction_error(fdir, sdir, sspeed)
    assert (mean_abs, mean_signed, n) == (10.0, 10.0, 1)


def test_wind_class_by_satellite_speed():
    np.testing.assert_array_equal(
        sc.wind_class(np.array([0.0, 4.99, 5.0, 14.9, 19.99, 20.0, 35.0])), [0, 0, 1, 2, 3, 4, 4]
    )


def test_too_few_to_tell():
    assert sc.too_few(n_cells=29, n_days=10)
    assert sc.too_few(n_cells=100, n_days=4)
    assert not sc.too_few(n_cells=30, n_days=5)
    assert not sc.too_few(n_cells=30, n_days=1, single_day=True)
