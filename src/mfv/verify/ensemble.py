"""Ensemble scores: CRPS, spread against error, rank histogram.

Member arrays are (cells, members); missing members are NaN and ignored.
"""

from __future__ import annotations

import numpy as np


def _sorted_members(members: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    x = np.sort(np.asarray(members, float), axis=1)  # NaN sorts last
    m = np.sum(np.isfinite(x), axis=1)
    return x, m


def _pair_sum(x: np.ndarray, m: np.ndarray) -> np.ndarray:
    """Sum over all ordered pairs |x_i - x_j| for sorted rows with m valid members."""
    i = np.arange(x.shape[1])[None, :]
    weight = np.where(i < m[:, None], 2.0 * (2 * i - m[:, None] + 1), 0.0)
    return np.sum(np.nan_to_num(x) * weight, axis=1)


def _abs_term(x: np.ndarray, obs: np.ndarray, m: np.ndarray) -> np.ndarray:
    return np.nansum(np.abs(x - np.asarray(obs, float)[:, None]), axis=1) / m


def crps_ensemble(members: np.ndarray, obs: np.ndarray) -> np.ndarray:
    """Standard ensemble CRPS: mean|X - y| - 0.5 mean|X - X'|."""
    x, m = _sorted_members(members)
    return _abs_term(x, obs, m) - _pair_sum(x, m) / (2.0 * m * m)


def crps_fair(members: np.ndarray, obs: np.ndarray) -> np.ndarray:
    """Fair ensemble CRPS (unbiased for the member count): pair term divided by 2 M (M - 1)."""
    x, m = _sorted_members(members)
    pair = np.where(m > 1, _pair_sum(x, m) / (2.0 * m * np.maximum(m - 1, 1)), 0.0)
    return _abs_term(x, obs, m) - pair


def spread_error_ratio(members: np.ndarray, obs: np.ndarray) -> float:
    """sqrt(mean of (M + 1) / M x unbiased member variance) / RMSE of the ensemble mean."""
    x = np.asarray(members, float)
    m = np.sum(np.isfinite(x), axis=1)
    var = np.nanvar(x, axis=1, ddof=1)
    spread = np.sqrt(np.mean(var * (m + 1) / m))
    err = np.sqrt(np.mean(np.square(np.nanmean(x, axis=1) - np.asarray(obs, float))))
    return float(spread / err)


def spread_and_error(members: np.ndarray, obs: np.ndarray) -> tuple[float, float]:
    """The two parts of the ratio, for plotting spread against error."""
    x = np.asarray(members, float)
    m = np.sum(np.isfinite(x), axis=1)
    var = np.nanvar(x, axis=1, ddof=1)
    spread = float(np.sqrt(np.mean(var * (m + 1) / m)))
    err = float(np.sqrt(np.mean(np.square(np.nanmean(x, axis=1) - np.asarray(obs, float)))))
    return spread, err


def rank_histogram(members: np.ndarray, obs: np.ndarray, seed: int = 20260512) -> np.ndarray:
    """Counts of the observation's rank among the members (0..M), ties broken at random."""
    x = np.asarray(members, float)
    y = np.asarray(obs, float)[:, None]
    below = np.sum(x < y, axis=1)
    ties = np.sum(x == y, axis=1)
    rng = np.random.default_rng(seed)
    rank = below + rng.integers(0, ties + 1)
    return np.bincount(rank, minlength=x.shape[1] + 1)
