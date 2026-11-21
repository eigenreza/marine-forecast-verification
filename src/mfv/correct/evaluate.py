"""Held-out evaluation of the corrected forecast against every raw forecast.

All comparisons use the same rows (scored satellite cells of the held-out days)
and daily sufficient statistics, so pooled scores and their paired moving-block
bootstrap intervals follow the same rules as the main verification (D5).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from mfv.correct import metrics as mt
from mfv.verify import bootstrap as bs

RAW = ("aifs", "ifs", "meps")
ENSEMBLES = ("aifs_ens", "ifs_ens")


def daily_stats(rows: pd.DataFrame, q: np.ndarray, name: str) -> pd.DataFrame:
    """Per day and lead day: n, sum CRPS, sum squared median error, range hits."""
    y = rows["speed"].to_numpy(float)
    ok = np.isfinite(q).all(axis=1)
    d = pd.DataFrame(
        {
            "day": rows["day"].to_numpy(),
            "lead_day": rows["lead_day"].to_numpy(),
            "region": rows["region"].to_numpy(),
            "n": ok.astype(int),
            "crps": np.where(ok, mt.crps_quantiles(np.nan_to_num(q), y), 0.0),
            "e2": np.where(ok, (q[:, mt.MEDIAN] - y) ** 2, 0.0),
            "sd2": np.where(ok, mt.stated_spread(np.nan_to_num(q)) ** 2, 0.0),
        }
    )
    for r, (lo, hi) in mt.RANGES.items():
        d[f"in{r}"] = np.where(ok, (y >= q[:, lo]) & (y <= q[:, hi]), False).astype(int)
    d["model"] = name
    return d


def raw_daily(rows: pd.DataFrame) -> pd.DataFrame:
    """Same statistics for the raw forecasts: squared errors of the deterministic
    forecasts and the ensembles' fair CRPS (ensemble mean as the point forecast)."""
    y = rows["speed"].to_numpy(float)
    parts = []
    for m in RAW:
        f = rows[f"{m}_speed"].to_numpy(float)
        ok = np.isfinite(f)
        parts.append(
            pd.DataFrame(
                {
                    "day": rows["day"].to_numpy(),
                    "lead_day": rows["lead_day"].to_numpy(),
                    "region": rows["region"].to_numpy(),
                    "n": ok.astype(int),
                    "e2": np.where(ok, (f - y) ** 2, 0.0),
                    "crps": np.nan,
                    "model": m,
                }
            )
        )
    for m in ENSEMBLES:
        c = rows[f"{m}_crps"].to_numpy(float)
        mu = rows[f"{m}_mean"].to_numpy(float)
        ok = np.isfinite(c) & np.isfinite(mu)
        parts.append(
            pd.DataFrame(
                {
                    "day": rows["day"].to_numpy(),
                    "lead_day": rows["lead_day"].to_numpy(),
                    "region": rows["region"].to_numpy(),
                    "n": ok.astype(int),
                    "e2": np.where(ok, (mu - y) ** 2, 0.0),
                    "crps": np.where(ok, c, 0.0),
                    "sd2": np.where(ok, rows[f"{m}_var"].to_numpy(float), 0.0),
                    "model": m,
                }
            )
        )
    return pd.concat(parts, ignore_index=True)


def per_day(stats: pd.DataFrame, by: tuple[str, ...] = ()) -> pd.DataFrame:
    cols = [c for c in ("n", "crps", "e2", "sd2", "in50", "in80", "in95") if c in stats]
    return stats.groupby(["model", *by, "day"], as_index=False)[cols].sum(min_count=1)


def pooled(pd_stats: pd.DataFrame, model: str, n_resamples: int = bs.N_RESAMPLES) -> dict:
    """Pooled CRPS, RMSE (median or point forecast) and coverage with intervals."""
    g = pd_stats[pd_stats.model == model].sort_values("day")
    if g.empty or g.n.sum() == 0:
        return {}
    n = g.n.to_numpy(float)
    idx = bs.block_indices(len(g), n_resamples, bs.BLOCK_DAYS, bs.SEED)
    out = {"n": int(n.sum()), "n_days": int((n > 0).sum())}
    for name, col, sqrt in (("crps", "crps", False), ("rmse", "e2", True)):
        if col not in g or g[col].isna().all():
            continue
        v = g[col].to_numpy(float)
        est = v.sum() / n.sum()
        res = v[idx].sum(1) / np.maximum(n[idx].sum(1), 1)
        if sqrt:
            est, res = np.sqrt(est), np.sqrt(res)
        lo, hi = np.percentile(res, [2.5, 97.5])
        out |= {name: float(est), f"{name}_lo": float(lo), f"{name}_hi": float(hi)}
    for r in mt.RANGES:
        if f"in{r}" in g:
            out[f"coverage{r}"] = float(g[f"in{r}"].sum() / n.sum())
    if "sd2" in g:
        out["spread"] = float(np.sqrt(g.sd2.sum() / n.sum()))
    return out


def paired_difference(
    pd_stats: pd.DataFrame, a: str, b: str, col: str = "crps", n_resamples: int = bs.N_RESAMPLES
) -> dict:
    """Pooled score of a minus b on the same days, with a paired bootstrap interval;
    for "e2" the difference is in RMSE."""
    ga = pd_stats[pd_stats.model == a].set_index("day")
    gb = pd_stats[pd_stats.model == b].set_index("day")
    days = ga.index.intersection(gb.index).sort_values()
    ga, gb = ga.loc[days], gb.loc[days]
    na, nb = ga.n.to_numpy(float), gb.n.to_numpy(float)
    va, vb = ga[col].to_numpy(float), gb[col].to_numpy(float)
    idx = bs.block_indices(len(days), n_resamples, bs.BLOCK_DAYS, bs.SEED)

    def score(v, n, i=None):
        s = (v[i].sum(-1) if i is not None else v.sum()) / (
            n[i].sum(-1) if i is not None else n.sum()
        )
        return np.sqrt(s) if col == "e2" else s

    est = score(va, na) - score(vb, nb)
    res = score(va, na, idx) - score(vb, nb, idx)
    lo, hi = np.percentile(res, [2.5, 97.5])
    rel = est / score(vb, nb)
    return {
        "a": a,
        "b": b,
        "score": "rmse" if col == "e2" else col,
        "diff": float(est),
        "diff_lo": float(lo),
        "diff_hi": float(hi),
        "relative": float(rel),
        "clear": bool(bs.is_clear(float(lo), float(hi))),
        "n_days": len(days),
    }


def reliability(rows: pd.DataFrame, q: np.ndarray) -> list[dict]:
    """Observed share of satellite values below each stated quantile."""
    y = rows["speed"].to_numpy(float)
    ok = np.isfinite(q).all(axis=1)
    return [
        {"level": lv, "observed": float(np.mean(y[ok] < q[ok, i])), "n": int(ok.sum())}
        for i, lv in enumerate(mt.LEVELS)
    ]
