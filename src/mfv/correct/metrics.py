"""Scores and calibration for the corrected forecast.

- CRPS of a normal distribution truncated at zero (the EMOS predictive
  distribution), in closed form (Thorarinsdottir and Gneiting 2010).
- CRPS from 7 quantiles: twice the trapezoid integral of the quantile scores
  over the levels (frozen rule D5). It leaves out the outer 2.5% tails, so it
  reads slightly lower than a full CRPS of the same distribution.
- Conformalized quantile regression (Romano et al. 2019) for each central
  range: widen or narrow both ends by the conformity-score quantile from a
  separate calibration window, then sort so quantiles never cross.
"""

from __future__ import annotations

import numpy as np
from scipy import special, stats

LEVELS = (0.025, 0.1, 0.25, 0.5, 0.75, 0.9, 0.975)
RANGES = {"50": (2, 4), "80": (1, 5), "95": (0, 6)}  # indices into LEVELS
NOMINAL = {"50": 0.50, "80": 0.80, "95": 0.95}
MEDIAN = 3


def crps_tnorm(mu: np.ndarray, sigma: np.ndarray, y: np.ndarray) -> np.ndarray:
    """CRPS of N(mu, sigma^2) truncated to [0, inf) at observations y >= 0."""
    mu, sigma, y = (np.asarray(a, float) for a in (mu, sigma, y))
    r = mu / sigma
    p = special.ndtr(r)
    z = (y - mu) / sigma
    return (
        sigma
        / p**2
        * (
            z * p * (2 * special.ndtr(z) + p - 2)
            + 2 * stats.norm.pdf(z) * p
            - special.ndtr(np.sqrt(2) * r) / np.sqrt(np.pi)
        )
    )


def tnorm_quantiles(mu: np.ndarray, sigma: np.ndarray, levels=LEVELS) -> np.ndarray:
    """Quantiles of the zero-truncated normal, shape (n, len(levels))."""
    mu, sigma = np.asarray(mu, float)[:, None], np.asarray(sigma, float)[:, None]
    p0 = special.ndtr(-mu / sigma)
    lv = np.asarray(levels)[None, :]
    return mu + sigma * special.ndtri(p0 + lv * (1 - p0))


def crps_quantiles(q: np.ndarray, y: np.ndarray, levels=LEVELS) -> np.ndarray:
    """2 x trapezoid integral of quantile scores over the levels, per row."""
    lv = np.asarray(levels)
    qs = (np.where(y[:, None] < q, 1.0, 0.0) - lv[None, :]) * (q - y[:, None])
    return 2 * np.trapezoid(qs, lv, axis=1)


def sort_quantiles(q: np.ndarray) -> np.ndarray:
    return np.sort(q, axis=1)


def conformal_offsets(q: np.ndarray, y: np.ndarray) -> dict[str, float]:
    """Per central range, the conformity-score quantile that gives nominal coverage."""
    n = len(y)
    out = {}
    for name, (lo, hi) in RANGES.items():
        e = np.maximum(q[:, lo] - y, y - q[:, hi])
        level = min(1.0, np.ceil((n + 1) * NOMINAL[name]) / n)
        out[name] = float(np.quantile(e, level, method="higher"))
    return out


def apply_offsets(q: np.ndarray, off: dict[str, float]) -> np.ndarray:
    adj = q.copy()
    for name, (lo, hi) in RANGES.items():
        adj[:, lo] = q[:, lo] - off[name]
        adj[:, hi] = q[:, hi] + off[name]
    # Keep the median fixed: lower quantiles at or below it, upper at or above,
    # then sort each side so no two quantiles cross.
    med = q[:, [MEDIAN]]
    adj[:, :MEDIAN] = np.minimum(adj[:, :MEDIAN], med)
    adj[:, MEDIAN + 1 :] = np.maximum(adj[:, MEDIAN + 1 :], med)
    adj = sort_quantiles(adj)
    return np.maximum(adj, 0.0)


def coverage(q: np.ndarray, y: np.ndarray) -> dict[str, float]:
    return {
        name: float(np.mean((y >= q[:, lo]) & (y <= q[:, hi]))) for name, (lo, hi) in RANGES.items()
    }


def stated_spread(q: np.ndarray) -> np.ndarray:
    """Normal-equivalent standard deviation from the interquartile range."""
    return (q[:, RANGES["50"][1]] - q[:, RANGES["50"][0]]) / 1.349
