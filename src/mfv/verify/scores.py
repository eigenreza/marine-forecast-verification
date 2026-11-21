"""Verification scores for wind speed and direction.

Errors are forecast minus satellite. Scores over a period are pooled over all
cells (from daily sufficient statistics), never averaged over daily scores.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

WITHIN_MS = 2.0
CLASS_EDGES = (5.0, 10.0, 15.0, 20.0)
CLASS_LABELS = ("0-5", "5-10", "10-15", "15-20", "over 20")
DIRECTION_MIN_SPEED = 5.0
MIN_CELLS = 30
MIN_DAYS = 5


def rmse(e: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(e))))


def bias(e: np.ndarray) -> float:
    return float(np.mean(e))


def mae(e: np.ndarray) -> float:
    return float(np.mean(np.abs(e)))


def within(e: np.ndarray, limit: float = WITHIN_MS) -> float:
    """Share of cells with |error| <= limit."""
    return float(np.mean(np.abs(e) <= limit))


@dataclass
class DailyStats:
    """Per-day sufficient statistics of errors (arrays with one value per day)."""

    n: np.ndarray
    sum_e: np.ndarray
    sum_e2: np.ndarray
    sum_abs: np.ndarray
    n_within: np.ndarray

    @classmethod
    def from_errors(cls, daily: Sequence[np.ndarray], limit: float = WITHIN_MS) -> DailyStats:
        arrs = [np.asarray(e, float) for e in daily]
        return cls(
            n=np.array([e.size for e in arrs]),
            sum_e=np.array([e.sum() for e in arrs]),
            sum_e2=np.array([np.square(e).sum() for e in arrs]),
            sum_abs=np.array([np.abs(e).sum() for e in arrs]),
            n_within=np.array([(np.abs(e) <= limit).sum() for e in arrs]),
        )

    @property
    def n_cells(self) -> int:
        return int(self.n.sum())

    @property
    def n_days(self) -> int:
        return int((self.n > 0).sum())

    def pooled_rmse(self) -> float:
        return float(np.sqrt(self.sum_e2.sum() / self.n.sum()))

    def pooled_bias(self) -> float:
        return float(self.sum_e.sum() / self.n.sum())

    def pooled_mae(self) -> float:
        return float(self.sum_abs.sum() / self.n.sum())

    def pooled_within(self) -> float:
        return float(self.n_within.sum() / self.n.sum())


def closest_share(abs_err: np.ndarray) -> np.ndarray:
    """Share of cells where each forecast had the smallest |error|; ties split equally.

    ``abs_err`` is (cells, forecasts).
    """
    a = np.asarray(abs_err, float)
    best = np.isclose(a, a.min(axis=1, keepdims=True), rtol=0, atol=1e-9)
    return (best / best.sum(axis=1, keepdims=True)).mean(axis=0)


def skill_vs_reference(score: float, reference: float) -> float:
    """Percent difference in RMSE against the reference forecast (negative is better)."""
    return 100.0 * (score / reference - 1.0)


def vector_rmse(du: np.ndarray, dv: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(du) + np.square(dv))))


def direction_from(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Meteorological direction the wind blows from, degrees clockwise from north."""
    return np.mod(np.degrees(np.arctan2(-np.asarray(u, float), -np.asarray(v, float))), 360.0)


def direction_diff(forecast_dir: np.ndarray, satellite_dir: np.ndarray) -> np.ndarray:
    """Forecast minus satellite direction, wrapped to [-180, 180)."""
    return np.mod(np.asarray(forecast_dir) - np.asarray(satellite_dir) + 180.0, 360.0) - 180.0


def direction_error(
    forecast_dir: np.ndarray, satellite_dir: np.ndarray, satellite_speed: np.ndarray
) -> tuple[float, float, int]:
    """Mean absolute and mean signed direction error where satellite speed > 5 m/s."""
    keep = np.asarray(satellite_speed) > DIRECTION_MIN_SPEED
    d = direction_diff(np.asarray(forecast_dir)[keep], np.asarray(satellite_dir)[keep])
    if d.size == 0:
        return float("nan"), float("nan"), 0
    return float(np.mean(np.abs(d))), float(np.mean(d)), int(d.size)


def wind_class(speed: np.ndarray) -> np.ndarray:
    """Wind-speed class index 0..4 for [0,5), [5,10), [10,15), [15,20), [20, inf) m/s."""
    return np.digitize(np.asarray(speed, float), CLASS_EDGES)


def too_few(n_cells: int, n_days: int, single_day: bool = False) -> bool:
    """True when a score rests on too few satellite cells or days to be shown as a number."""
    if n_cells < MIN_CELLS:
        return True
    return (not single_day) and n_days < MIN_DAYS
