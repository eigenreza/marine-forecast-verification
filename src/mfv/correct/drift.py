"""Drift monitoring (thresholds frozen in D5).

Input drift: population stability index (PSI) of each key input over the latest
7 days against the training window, warning at 0.10 and alert at 0.25, with the
two-sample Kolmogorov-Smirnov statistic alongside. Skill drift: the corrected
forecast's 14-day RMSE more than 15% above its 90-day mean, or its 80% range
coverage below 72% over 14 days.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
from scipy import stats

KEY_INPUTS = ("aifs_speed", "ifs_speed", "meps_speed", "aifs_ens_spread", "ifs_ens_spread")
PSI_WARN = 0.10
PSI_ALERT = 0.25
RMSE_RISE = 0.15
COVERAGE80_MIN = 0.72
N_BINS = 10


def psi(expected: np.ndarray, actual: np.ndarray, n_bins: int = N_BINS) -> float:
    """PSI over deciles of the expected (training) distribution."""
    expected = expected[np.isfinite(expected)]
    actual = actual[np.isfinite(actual)]
    if len(expected) < n_bins or len(actual) < n_bins:
        return float("nan")
    edges = np.unique(np.quantile(expected, np.linspace(0, 1, n_bins + 1)))
    edges[0], edges[-1] = -np.inf, np.inf
    e = np.histogram(expected, edges)[0] / len(expected)
    a = np.histogram(actual, edges)[0] / len(actual)
    e, a = np.clip(e, 1e-4, None), np.clip(a, 1e-4, None)
    return float(np.sum((a - e) * np.log(a / e)))


def level(value: float) -> str:
    if not np.isfinite(value):
        return "n/a"
    if value >= PSI_ALERT:
        return "alert"
    if value >= PSI_WARN:
        return "warning"
    return "ok"


def input_drift(train_rows: pd.DataFrame, recent_rows: pd.DataFrame) -> list[dict]:
    out = []
    for c in KEY_INPUTS:
        a = train_rows[c].to_numpy(float)
        b = recent_rows[c].to_numpy(float)
        p = psi(a, b)
        a_f, b_f = a[np.isfinite(a)], b[np.isfinite(b)]
        ks = stats.ks_2samp(a_f, b_f) if len(a_f) and len(b_f) else None
        out.append(
            {
                "input": c,
                "psi": None if not np.isfinite(p) else round(p, 4),
                "level": level(p),
                "ks_statistic": round(float(ks.statistic), 4) if ks else None,
                "n_train": len(a_f),
                "n_recent": len(b_f),
            }
        )
    return out


def skill_drift(daily_corrected: pd.DataFrame, latest: date) -> dict:
    """Rolling skill of the corrected forecast, lead day 1, all regions."""
    q = daily_corrected[(daily_corrected.lead_day == 1) & (daily_corrected.region == "all")].copy()
    q["day"] = pd.to_datetime(q["day"])
    end = pd.Timestamp(latest)
    last14 = q[q.day > end - pd.Timedelta(days=14)]
    last90 = q[q.day > end - pd.Timedelta(days=90)]
    if last14.n.sum() == 0 or last90.n.sum() == 0:
        return {"status": "n/a", "reason": "no out-of-sample corrected days yet"}
    rmse14 = float(np.sqrt(last14.sum_med_e2.sum() / last14.n.sum()))
    rmse90 = float(np.sqrt(last90.sum_med_e2.sum() / last90.n.sum()))
    cov80 = float(last14.n_in80.sum() / last14.n.sum())
    rise = rmse14 / rmse90 - 1
    alert = rise > RMSE_RISE or cov80 < COVERAGE80_MIN
    return {
        "status": "alert" if alert else "ok",
        "rmse_14d": round(rmse14, 3),
        "rmse_90d": round(rmse90, 3),
        "rmse_rise": round(rise, 3),
        "coverage80_14d": round(cov80, 3),
        "days_14": int(last14.day.nunique()),
        "days_90": int(last90.day.nunique()),
    }


def report(train_rows: pd.DataFrame, latest: date, daily_corrected: pd.DataFrame | None) -> dict:
    from mfv.correct.experiment import held_out

    recent = held_out([latest - timedelta(days=i) for i in range(7)])
    return {
        "latest": latest.isoformat(),
        "inputs": input_drift(train_rows, recent),
        "skill": skill_drift(daily_corrected, latest)
        if daily_corrected is not None
        else {"status": "n/a"},
    }
