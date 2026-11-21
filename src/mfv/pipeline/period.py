"""Period scores from daily sufficient statistics, with bootstrap intervals.

Every score is pooled over all cells of the period. Intervals come from the
moving-block bootstrap over days (7-day blocks, 2,000 resamples, fixed seed);
differences against the physics forecast use the same day draws on the same
cells, and are "clear" only when their interval excludes zero.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from mfv.verify import bootstrap as bs
from mfv.verify.scores import too_few

REFERENCE = "ifs"


@dataclass(frozen=True)
class Selection:
    comparison: str = "regional"
    obs_set: str = "main"
    lead_day: int = 1
    region: str = "all"
    class_basis: str = "satellite"
    wind_class: str = "all"


def _select(daily: pd.DataFrame, sel: Selection, start=None, end=None) -> pd.DataFrame:
    q = daily[
        (daily.comparison == sel.comparison)
        & (daily.obs_set == sel.obs_set)
        & (daily.lead_day == sel.lead_day)
        & (daily.region == sel.region)
        & (daily.class_basis == sel.class_basis)
        & (daily.wind_class == sel.wind_class)
    ]
    if start is not None:
        q = q[q.day >= pd.Timestamp(start)]
    if end is not None:
        q = q[q.day <= pd.Timestamp(end)]
    return q


def _wide(q: pd.DataFrame, col: str, days: pd.Index, models: list[str]) -> np.ndarray:
    p = q.pivot_table(index="day", columns="model", values=col, aggfunc="sum").reindex(days)
    return p.reindex(columns=models).fillna(0.0).to_numpy(float)


def period_scores(
    daily: pd.DataFrame,
    sel: Selection,
    start=None,
    end=None,
    n_resamples: int = bs.N_RESAMPLES,
    seed: int = bs.SEED,
) -> pd.DataFrame:
    """One row per forecast with pooled scores, counts and 95% intervals."""
    q = _select(daily, sel, start, end)
    if q.empty:
        return pd.DataFrame()
    models = sorted(q.model.unique())
    days = pd.Index(sorted(q.day.unique()))
    n = _wide(q, "n", days, models)
    sum_e = _wide(q, "sum_e", days, models)
    sum_e2 = _wide(q, "sum_e2", days, models)
    sum_abs = _wide(q, "sum_abs", days, models)
    within = _wide(q, "n_within", days, models)
    closest = _wide(q, "closest", days, models)
    vec2 = _wide(q, "sum_vec2", days, models)
    n_dir = _wide(q, "n_dir", days, models)
    abs_dir = _wide(q, "sum_abs_dir", days, models)

    idx = bs.block_indices(len(days), n_resamples, bs.BLOCK_DAYS, seed)

    def pooled(
        num: np.ndarray, den: np.ndarray, j: int, sqrt: bool = False
    ) -> tuple[float, float, float]:
        tot = den[:, j].sum()
        if tot == 0:
            return (np.nan, np.nan, np.nan)
        est = num[:, j].sum() / tot
        res = num[idx, j].sum(1) / np.maximum(den[idx, j].sum(1), 1e-12)
        if sqrt:
            est, res = np.sqrt(est), np.sqrt(res)
        lo, hi = np.nanpercentile(res, [2.5, 97.5])
        return float(est), float(lo), float(hi)

    rows = []
    ref = models.index(REFERENCE) if REFERENCE in models else None
    for j, m in enumerate(models):
        n_cells = int(n[:, j].sum())
        n_days = int((n[:, j] > 0).sum())
        rmse, rmse_lo, rmse_hi = pooled(sum_e2, n, j, sqrt=True)
        bias, bias_lo, bias_hi = pooled(sum_e, n, j)
        wit, wit_lo, wit_hi = pooled(within, n, j)
        row = {
            "model": m,
            "n_cells": n_cells,
            "n_days": n_days,
            "too_few": too_few(n_cells, n_days, single_day=len(days) == 1),
            "rmse": rmse,
            "rmse_lo": rmse_lo,
            "rmse_hi": rmse_hi,
            "bias": bias,
            "bias_lo": bias_lo,
            "bias_hi": bias_hi,
            "mae": float(sum_abs[:, j].sum() / max(n_cells, 1)),
            "within2": wit,
            "within2_lo": wit_lo,
            "within2_hi": wit_hi,
            "closest": float(closest[:, j].sum() / max(n_cells, 1)),
            "vector_rmse": float(np.sqrt(vec2[:, j].sum() / max(n_cells, 1))),
            "dir_mae": float(abs_dir[:, j].sum() / n_dir[:, j].sum())
            if n_dir[:, j].sum()
            else np.nan,
            "n_dir": int(n_dir[:, j].sum()),
        }
        if ref is not None and len(days) > 1:
            rm = np.sqrt(sum_e2[idx, j].sum(1) / n[idx, j].sum(1))
            rr = np.sqrt(sum_e2[idx, ref].sum(1) / n[idx, ref].sum(1))
            diff = rm - rr
            skill = 100.0 * (rm / rr - 1.0)
            ref_rmse = np.sqrt(sum_e2[:, ref].sum() / n[:, ref].sum())
            d_lo, d_hi = np.nanpercentile(diff, [2.5, 97.5])
            s_lo, s_hi = np.nanpercentile(skill, [2.5, 97.5])
            row |= {
                "rmse_diff_vs_ifs": rmse - ref_rmse,
                "rmse_diff_lo": float(d_lo),
                "rmse_diff_hi": float(d_hi),
                "skill_vs_ifs_pct": 100.0 * (rmse / ref_rmse - 1.0),
                "skill_lo": float(s_lo),
                "skill_hi": float(s_hi),
                "clear_vs_ifs": bool(j != ref and bs.is_clear(float(d_lo), float(d_hi))),
            }
        rows.append(row)
    out = pd.DataFrame(rows)
    out.insert(0, "comparison", sel.comparison)
    out.insert(1, "obs_set", sel.obs_set)
    out.insert(2, "lead_day", sel.lead_day)
    out.insert(3, "region", sel.region)
    out.insert(4, "class_basis", sel.class_basis)
    out.insert(5, "wind_class", sel.wind_class)
    out["start"] = days.min().date().isoformat()
    out["end"] = days.max().date().isoformat()
    return out


def ensemble_scores(
    daily_ens: pd.DataFrame,
    lead_day: int,
    region: str = "all",
    start=None,
    end=None,
    n_resamples: int = bs.N_RESAMPLES,
    seed: int = bs.SEED,
) -> pd.DataFrame:
    q = daily_ens[
        (daily_ens.lead_day == lead_day)
        & (daily_ens.region == region)
        & (daily_ens.obs_set == "main")
    ]
    if start is not None:
        q = q[q.day >= pd.Timestamp(start)]
    if end is not None:
        q = q[q.day <= pd.Timestamp(end)]
    if q.empty:
        return pd.DataFrame()
    models = sorted(q.model.unique())
    days = pd.Index(sorted(q.day.unique()))
    n = _wide(q, "n", days, models)
    crps = _wide(q, "sum_crps", days, models)
    var = _wide(q, "sum_var_adj", days, models)
    e2 = _wide(q, "sum_mean_e2", days, models)
    idx = bs.block_indices(len(days), n_resamples, bs.BLOCK_DAYS, seed)
    rows = []
    for j, m in enumerate(models):
        tot = n[:, j].sum()
        c_res = crps[idx, j].sum(1) / n[idx, j].sum(1)
        spread = np.sqrt(var[:, j].sum() / tot)
        err = np.sqrt(e2[:, j].sum() / tot)
        r_res = np.sqrt(var[idx, j].sum(1) / n[idx, j].sum(1)) / np.sqrt(
            e2[idx, j].sum(1) / n[idx, j].sum(1)
        )
        c_lo, c_hi = np.nanpercentile(c_res, [2.5, 97.5])
        r_lo, r_hi = np.nanpercentile(r_res, [2.5, 97.5])
        rows.append(
            {
                "model": m,
                "lead_day": lead_day,
                "region": region,
                "n_cells": int(tot),
                "n_days": int((n[:, j] > 0).sum()),
                "too_few": too_few(int(tot), int((n[:, j] > 0).sum())),
                "crps": float(crps[:, j].sum() / tot),
                "crps_lo": float(c_lo),
                "crps_hi": float(c_hi),
                "spread": float(spread),
                "ens_mean_rmse": float(err),
                "spread_error_ratio": float(spread / err),
                "ratio_lo": float(r_lo),
                "ratio_hi": float(r_hi),
                "start": days.min().date().isoformat(),
                "end": days.max().date().isoformat(),
            }
        )
    return pd.DataFrame(rows)
