"""Moving-block bootstrap over days.

Errors on neighbouring days are correlated (weather regimes last several
days), so whole runs of consecutive days are resampled. Every resample
re-pools daily sufficient statistics, so pooled scores are recomputed exactly.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

BLOCK_DAYS = 7
N_RESAMPLES = 2000
SEED = 20260512
ALPHA = 0.05


def block_indices(
    n_days: int, n_resamples: int = N_RESAMPLES, block: int = BLOCK_DAYS, seed: int = SEED
) -> np.ndarray:
    """Day indices for each resample, shape (n_resamples, n_days)."""
    if n_days < 1:
        raise ValueError("need at least one day")
    block = min(block, n_days)
    rng = np.random.default_rng(seed)
    n_blocks = -(-n_days // block)
    starts = rng.integers(0, n_days - block + 1, size=(n_resamples, n_blocks))
    idx = (starts[:, :, None] + np.arange(block)).reshape(n_resamples, n_blocks * block)
    return idx[:, :n_days]


def interval(
    stat: Callable[[np.ndarray], np.ndarray],
    n_days: int,
    n_resamples: int = N_RESAMPLES,
    block: int = BLOCK_DAYS,
    seed: int = SEED,
    alpha: float = ALPHA,
) -> tuple[float, float]:
    """Percentile interval of ``stat`` evaluated on resampled day indices.

    ``stat`` receives the (n_resamples, n_days) index array and returns one
    value per resample.
    """
    values = stat(block_indices(n_days, n_resamples, block, seed))
    lo, hi = np.nanpercentile(values, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return float(lo), float(hi)


def pooled_rmse_interval(sse: np.ndarray, n: np.ndarray, **kw) -> tuple[float, float]:
    sse, n = np.asarray(sse, float), np.asarray(n, float)
    return interval(lambda idx: np.sqrt(sse[idx].sum(1) / n[idx].sum(1)), len(sse), **kw)


def pooled_mean_interval(total: np.ndarray, n: np.ndarray, **kw) -> tuple[float, float]:
    """Interval of a pooled mean (bias, MAE, share within 2 m/s) from daily totals."""
    total, n = np.asarray(total, float), np.asarray(n, float)
    return interval(lambda idx: total[idx].sum(1) / n[idx].sum(1), len(total), **kw)


def rmse_difference_interval(
    sse_a: np.ndarray, sse_b: np.ndarray, n: np.ndarray, **kw
) -> tuple[float, float]:
    """Interval of RMSE(A) - RMSE(B) on paired days (same cells, same day draws)."""
    a, b, n = (np.asarray(x, float) for x in (sse_a, sse_b, n))

    def stat(idx: np.ndarray) -> np.ndarray:
        nn = n[idx].sum(1)
        return np.sqrt(a[idx].sum(1) / nn) - np.sqrt(b[idx].sum(1) / nn)

    return interval(stat, len(a), **kw)


def is_clear(lo: float, hi: float) -> bool:
    """A difference is clear only when its interval excludes zero."""
    return lo > 0 or hi < 0
