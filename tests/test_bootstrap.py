import numpy as np
import pytest

from mfv.verify.bootstrap import (
    BLOCK_DAYS,
    block_indices,
    pooled_rmse_interval,
    rmse_difference_interval,
)


def test_block_indices_are_deterministic_for_a_seed():
    a = block_indices(30, n_resamples=50, block=7, seed=1)
    b = block_indices(30, n_resamples=50, block=7, seed=1)
    c = block_indices(30, n_resamples=50, block=7, seed=2)
    np.testing.assert_array_equal(a, b)
    assert not np.array_equal(a, c)
    assert a.shape == (50, 30)


def test_block_indices_are_runs_of_consecutive_days():
    idx = block_indices(30, n_resamples=20, block=7, seed=3)
    for row in idx:
        for start in range(0, 28, 7):
            block = row[start : start + 7]
            np.testing.assert_array_equal(np.diff(block), 1)
    assert idx.min() >= 0 and idx.max() <= 29


def test_short_series_uses_whole_series_blocks():
    idx = block_indices(4, n_resamples=5, block=7, seed=0)
    for row in idx:
        np.testing.assert_array_equal(row, [0, 1, 2, 3])


def test_default_block_length_is_a_week():
    assert BLOCK_DAYS == 7


def test_constant_daily_errors_give_a_point_interval():
    sse = np.full(20, 40.0)
    n = np.full(20, 10)
    lo, hi = pooled_rmse_interval(sse, n, n_resamples=200, seed=0)
    assert lo == pytest.approx(2.0) and hi == pytest.approx(2.0)


def test_interval_contains_the_estimate_and_is_reproducible():
    rng = np.random.default_rng(0)
    n = rng.integers(50, 200, size=60)
    sse = n * rng.uniform(1.0, 4.0, size=60)
    est = np.sqrt(sse.sum() / n.sum())
    lo, hi = pooled_rmse_interval(sse, n, n_resamples=500, seed=7)
    assert lo < est < hi
    assert (lo, hi) == pooled_rmse_interval(sse, n, n_resamples=500, seed=7)


def test_paired_difference_is_clear_when_one_forecast_is_always_better():
    rng = np.random.default_rng(1)
    n = np.full(40, 100)
    sse_a = n * rng.uniform(1.0, 1.2, size=40)
    sse_b = sse_a * 1.5
    _lo, hi = rmse_difference_interval(sse_a, sse_b, n, n_resamples=500, seed=0)
    assert hi < 0  # A minus B is negative with an interval excluding zero


def test_paired_difference_is_not_clear_for_identical_forecasts_with_noise():
    rng = np.random.default_rng(2)
    n = np.full(40, 100)
    base = n * rng.uniform(1.0, 3.0, size=40)
    sse_a = base * rng.uniform(0.9, 1.1, size=40)
    sse_b = base * rng.uniform(0.9, 1.1, size=40)
    lo, hi = rmse_difference_interval(sse_a, sse_b, n, n_resamples=500, seed=0)
    assert lo < 0 < hi
