"""Small JSON files the demo reads: index, one file per day, the scorecard.

Every number comes from the pipeline's tables; nothing is typed by hand. Values
are rounded for display (0.1 m/s, whole degrees, 0.001 for shares) and every
score carries its number of satellite observations and days.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from mfv.ingest.satwind import EXCLUDE_MASK
from mfv.pipeline import period
from mfv.pipeline.collocate import out_path as collocated_path
from mfv.verify import scores as sc

SCHEMA_VERSION = 1
MODEL_CHANGE = "2026-05-12"
PACKING_CHANGE = "2026-10-20"
RAW = ("aifs", "ifs", "meps")
FORECASTS = ("aifs", "ifs", "meps", "corrected")
LABELS = {"aifs": "AI", "ifs": "Physics", "meps": "Regional", "corrected": "Corrected"}
REGIONS = ("north_sea", "norwegian_sea", "skagerrak", "coastal_waters")
FEW_OBS = 200


def _r(x, nd: int = 1):
    if x is None:
        return None
    x = float(x)
    return None if not np.isfinite(x) else round(x, nd)


def _dir(u, v):
    """Meteorological direction (degrees, blowing from)."""
    return (np.degrees(np.arctan2(-u, -v)) + 360.0) % 360.0


def write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, separators=(",", ":"), allow_nan=False))


# ------------------------------------------------------------------ day files


def _main_rows(day: date) -> pd.DataFrame:
    df = pd.read_parquet(collocated_path(day))
    keep = (
        df["main_set"]
        & ((df["flags"] & EXCLUDE_MASK) == 0)
        & ~df["coastal_cell"]
        & (df["region"] != "none")
    )
    return df[keep]


def _headline(daily: pd.DataFrame, day: date) -> dict:
    base = daily[
        (daily.day == pd.Timestamp(day))
        & (daily.obs_set == "main")
        & (daily.lead_day == 1)
        & (daily.region == "all")
        & (daily.class_basis == "satellite")
        & (daily.wind_class == "all")
    ]
    # Raw forecasts from the "with regional" group; the corrected forecast (only on
    # its out-of-sample days) from the same group with the corrected forecast added.
    q = pd.concat(
        [
            base[base.comparison == "regional"],
            base[(base.comparison == "regional_corrected") & (base.model == "corrected")],
        ]
    )
    out = {}
    for _, r in q.iterrows():
        n = int(r.n)
        out[r.model] = {
            "n": n,
            "rmse": _r(np.sqrt(r.sum_e2 / n), 2) if n else None,
            "bias": _r(r.sum_e / n, 2) if n else None,
            "within2": _r(r.n_within / n, 3) if n else None,
            "closest": _r(r.closest / n, 3) if n else None,
            "too_few": bool(sc.too_few(n, 1, single_day=True)),
        }
    ranked = sorted(
        (m for m in out if m in RAW and out[m]["rmse"] is not None and not out[m]["too_few"]),
        key=lambda m: out[m]["rmse"],
    )
    return {
        "lead_day": 1,
        "comparison": "regional",
        "forecasts": out,
        "ranking": ranked,
        "n_obs": max((v["n"] for v in out.values()), default=0),
        "few_obs": max((v["n"] for v in out.values()), default=0) < FEW_OBS,
    }


def _cells(rows: pd.DataFrame) -> pd.DataFrame:
    return (
        rows.groupby("cell_id")
        .agg(
            lat=("lat", "first"),
            lon=("lon", "first"),
            region=("region", "first"),
            n=("speed", "size"),
            t0=("obs_time", "min"),
            t1=("obs_time", "max"),
            sat_speed=("speed", "mean"),
            sat_u=("u", "mean"),
            sat_v=("v", "mean"),
        )
        .reset_index()
    )


def day_file(day: date, daily: pd.DataFrame, provisional: bool) -> dict:
    """Today and Map data for one satellite day."""
    rows = _main_rows(day)
    lead1 = rows[rows.lead_day == 1]
    cells = _cells(lead1 if not lead1.empty else rows)
    ids = cells.cell_id.to_numpy()
    pos = {c: i for i, c in enumerate(ids)}

    # Closest raw forecast per cell, lead day 1, on cells where all three exist.
    common = lead1.dropna(subset=[f"{m}_speed" for m in RAW])
    closest = [None] * len(ids)
    if not common.empty:
        abs_err = pd.DataFrame(
            {m: (common[f"{m}_speed"] - common["speed"]).abs() for m in RAW}
        ).assign(cell_id=common.cell_id.to_numpy())
        mean_abs = abs_err.groupby("cell_id")[list(RAW)].mean()
        for cid, row in mean_abs.iterrows():
            if cid in pos:
                closest[pos[cid]] = row.idxmin()

    layers = {}
    for k in (1, 2, 3):
        rk = rows[rows.lead_day == k]
        for m in FORECASTS:
            col = f"{m}_speed"
            if col not in rk.columns or rk[col].isna().all():
                continue
            d = rk.dropna(subset=[col])
            g = d.groupby("cell_id")
            e = (d[col] - d["speed"]).groupby(d["cell_id"]).mean()
            fs = g[col].mean()
            # The corrected forecast has no direction (only speed is corrected).
            has_dir = f"{m}_u" in d.columns
            fu = g[f"{m}_u"].mean() if has_dir else None
            fv = g[f"{m}_v"].mean() if has_dir else None
            err = [None] * len(ids)
            spd = [None] * len(ids)
            drc = [None] * len(ids)
            for cid in fs.index:
                if cid not in pos:
                    continue
                i = pos[cid]
                err[i] = _r(e[cid])
                spd[i] = _r(fs[cid])
                if has_dir:
                    drc[i] = round(float(_dir(fu[cid], fv[cid]))) % 360
            layers[f"{m}_{k}"] = {"error": err, "speed": spd, "dir": drc}

    hist = {}
    for m in RAW:
        c = lead1.dropna(subset=[f"{m}_speed"])
        if c.empty:
            continue
        h, _, _ = np.histogram2d(c["speed"], c[f"{m}_speed"], bins=30, range=[[0, 30], [0, 30]])
        hist[m] = [[int(v) for v in row] for row in h]

    region_rmse = {}
    for k in (1, 2, 3):
        rk = rows[rows.lead_day == k]
        for m in FORECASTS:
            col = f"{m}_speed"
            if col not in rk.columns:
                continue
            d = rk.dropna(subset=[col])
            vals = []
            for reg, grp in d.groupby("region"):
                e = (grp[col] - grp["speed"]).to_numpy()
                if len(e) >= 30:
                    vals.append({"region": reg, "rmse": _r(sc.rmse(e)), "n": len(e)})
            region_rmse[f"{m}_{k}"] = sorted(vals, key=lambda v: -v["rmse"])[:3]

    satellites = sorted(rows["satellite"].unique().tolist())
    return {
        "schema_version": SCHEMA_VERSION,
        "day": day.isoformat(),
        "provisional": provisional,
        "satellites": satellites,
        "headline": _headline(daily, day),
        "cells": {
            "lat": [_r(x, 3) for x in cells.lat],
            "lon": [_r(x, 3) for x in cells.lon],
            "n": cells.n.astype(int).tolist(),
            "t0": [t.strftime("%H:%M") for t in pd.to_datetime(cells.t0, utc=True)],
            "t1": [t.strftime("%H:%M") for t in pd.to_datetime(cells.t1, utc=True)],
            "sat_speed": [_r(x) for x in cells.sat_speed],
            "sat_dir": [round(float(d)) % 360 for d in _dir(cells.sat_u, cells.sat_v)],
            "closest": closest,
        },
        "layers": layers,
        "density": {"bin_ms": 1, "max_ms": 30, "lead_day": 1, "counts": hist},
        "worst_regions": region_rmse,
    }


# ------------------------------------------------------------------ scorecard


def _series(daily: pd.DataFrame, comparison: str, lead_day: int) -> dict:
    q = daily[
        (daily.comparison == comparison)
        & (daily.obs_set == "main")
        & (daily.lead_day == lead_day)
        & (daily.region == "all")
        & (daily.class_basis == "satellite")
        & (daily.wind_class == "all")
    ]
    days = sorted(q.day.unique())
    out = {"day": [pd.Timestamp(d).date().isoformat() for d in days], "forecasts": {}}
    for m, g in q.groupby("model"):
        g = g.set_index("day").reindex(days)
        n = g.n.fillna(0).astype(int)
        ok = n >= 30
        out["forecasts"][m] = {
            "rmse": [
                _r(np.sqrt(a / b)) if k else None for a, b, k in zip(g.sum_e2, n, ok, strict=True)
            ],
            "bias": [_r(a / b) if k else None for a, b, k in zip(g.sum_e, n, ok, strict=True)],
            "n": n.tolist(),
        }
    return out


def _table(daily: pd.DataFrame, sel: period.Selection, start, end) -> list[dict]:
    t = period.period_scores(daily, sel, start, end)
    rows = []
    for _, r in t.iterrows():
        rows.append(
            {
                "forecast": r.model,
                "n": int(r.n_cells),
                "n_days": int(r.n_days),
                "too_few": bool(r.too_few),
                "rmse": _r(r.rmse, 2),
                "rmse_lo": _r(r.rmse_lo, 2),
                "rmse_hi": _r(r.rmse_hi, 2),
                "bias": _r(r.bias, 2),
                "bias_lo": _r(r.bias_lo, 2),
                "bias_hi": _r(r.bias_hi, 2),
                "within2": _r(r.within2, 3),
                "closest": _r(r.closest, 3),
                "skill_vs_physics_pct": _r(r.get("skill_vs_ifs_pct"), 1),
                "skill_lo": _r(r.get("skill_lo"), 1),
                "skill_hi": _r(r.get("skill_hi"), 1),
                "clear": bool(r.get("clear_vs_ifs", False)),
            }
        )
    return rows


def _ensemble(daily_ens: pd.DataFrame, start, end) -> list[dict]:
    out = []
    for k in (1, 2, 3):
        t = period.ensemble_scores(daily_ens, k, start=start, end=end)
        for _, r in t.iterrows():
            out.append(
                {
                    "forecast": r.model,
                    "lead_day": k,
                    "n": int(r.n_cells),
                    "n_days": int(r.n_days),
                    "too_few": bool(r.too_few),
                    "crps": _r(r.crps, 3),
                    "crps_lo": _r(r.crps_lo, 3),
                    "crps_hi": _r(r.crps_hi, 3),
                    "spread": _r(r.spread, 2),
                    "ens_mean_rmse": _r(r.ens_mean_rmse, 2),
                    "spread_error_ratio": _r(r.spread_error_ratio, 3),
                    "ratio_lo": _r(r.ratio_lo, 3),
                    "ratio_hi": _r(r.ratio_hi, 3),
                }
            )
    return out


def _spread_series(daily_ens: pd.DataFrame) -> dict:
    q = daily_ens[(daily_ens.lead_day == 1) & (daily_ens.region == "all")]
    days = sorted(q.day.unique())
    out = {"day": [pd.Timestamp(d).date().isoformat() for d in days], "forecasts": {}}
    for m, g in q.groupby("model"):
        g = g.set_index("day").reindex(days)
        n = g.n.fillna(0)
        ok = n >= 30
        out["forecasts"][m] = {
            "spread": [
                _r(np.sqrt(a / b)) if k else None
                for a, b, k in zip(g.sum_var_adj, n, ok, strict=True)
            ],
            "error": [
                _r(np.sqrt(a / b)) if k else None
                for a, b, k in zip(g.sum_mean_e2, n, ok, strict=True)
            ],
            "n": n.astype(int).tolist(),
        }
    return out


def _with_corrected(raw: dict, corr: dict) -> dict:
    """Add the corrected forecast's daily values (its out-of-sample days) to a
    raw series, aligned on the raw series' days."""
    if "corrected" not in corr["forecasts"]:
        return raw
    pos = {d: i for i, d in enumerate(corr["day"])}
    c = corr["forecasts"]["corrected"]
    raw["forecasts"]["corrected"] = {
        k: [c[k][pos[d]] if d in pos else (0 if k == "n" else None) for d in raw["day"]]
        for k in ("rmse", "bias", "n")
    }
    return raw


def _series_all(daily: pd.DataFrame, comparison: str, lead_day: int) -> dict:
    return _with_corrected(
        _series(daily, comparison, lead_day), _series(daily, comparison + "_corrected", lead_day)
    )


def _table_all(daily: pd.DataFrame, sel: period.Selection, start, end) -> list[dict]:
    from dataclasses import replace

    rows = _table(daily, sel, start, end)
    corr = _table(daily, replace(sel, comparison=sel.comparison + "_corrected"), start, end)
    return rows + [r for r in corr if r["forecast"] == "corrected"]


def _corrected_scores(dc: pd.DataFrame | None, start, end) -> list[dict]:
    """CRPS (with interval), RMSE of the median and range coverage of the corrected forecast."""
    from mfv.verify import bootstrap as bs

    if dc is None or dc.empty:
        return []
    out = []
    for k in (1, 2, 3):
        q = dc[(dc.lead_day == k) & (dc.region == "all")].copy()
        q["day"] = pd.to_datetime(q["day"])
        if start is not None:
            q = q[q.day >= pd.Timestamp(start)]
        q = q[q.day <= pd.Timestamp(end)].sort_values("day")
        if q.n.sum() == 0:
            continue
        n = q.n.to_numpy(float)
        crps = q.sum_crps.to_numpy(float)
        idx = bs.block_indices(len(q), bs.N_RESAMPLES, bs.BLOCK_DAYS, bs.SEED)
        res = crps[idx].sum(1) / np.maximum(n[idx].sum(1), 1)
        lo, hi = np.percentile(res, [2.5, 97.5])
        tot = n.sum()
        out.append(
            {
                "forecast": "corrected",
                "lead_day": k,
                "n": int(tot),
                "n_days": int((n > 0).sum()),
                "too_few": bool(sc.too_few(int(tot), int((n > 0).sum()))),
                "crps": _r(crps.sum() / tot, 3),
                "crps_lo": _r(lo, 3),
                "crps_hi": _r(hi, 3),
                "median_rmse": _r(np.sqrt(q.sum_med_e2.sum() / tot), 2),
                "spread": _r(np.sqrt(q.sum_sd2.sum() / tot), 2),
                "coverage50": _r(q.n_in50.sum() / tot, 3),
                "coverage80": _r(q.n_in80.sum() / tot, 3),
                "coverage95": _r(q.n_in95.sum() / tot, 3),
            }
        )
    return out


def _corrected_spread(dc: pd.DataFrame | None, days: list[str]) -> dict | None:
    if dc is None or dc.empty:
        return None
    q = dc[(dc.lead_day == 1) & (dc.region == "all")].copy()
    q["key"] = pd.to_datetime(q["day"]).dt.date.astype(str)
    q = q.set_index("key").reindex(days)
    n = q.n.fillna(0)
    ok = n >= 30
    return {
        "spread": [
            _r(np.sqrt(a / b)) if k else None for a, b, k in zip(q.sum_sd2, n, ok, strict=True)
        ],
        "error": [
            _r(np.sqrt(a / b)) if k else None for a, b, k in zip(q.sum_med_e2, n, ok, strict=True)
        ],
        "n": n.astype(int).tolist(),
    }


def _ranks(ranks: pd.DataFrame, start, end) -> dict:
    q = ranks.copy()
    q["day"] = pd.to_datetime(q["day"])
    if start is not None:
        q = q[q.day >= pd.Timestamp(start)]
    if end is not None:
        q = q[q.day <= pd.Timestamp(end)]
    out = {}
    for (m, k), g in q[q["rank"] >= 0].groupby(["model", "lead_day"]):
        counts = g.groupby("rank").n.sum()
        n_ranks = int(counts.index.max()) + 1
        c = counts.reindex(range(n_ranks), fill_value=0)
        out[f"{m}_{k}"] = {"counts": c.astype(int).tolist(), "n": int(c.sum())}
    return out


def scorecard(
    daily: pd.DataFrame,
    daily_ens: pd.DataFrame,
    ranks: pd.DataFrame,
    latest: date,
    daily_corr: pd.DataFrame | None = None,
    corrected_from: str | None = None,
) -> dict:
    windows = {"30": 30, "90": 90, "all": None}
    first = pd.Timestamp(daily.day.min()).date()
    out = {
        "schema_version": SCHEMA_VERSION,
        "first_day": first.isoformat(),
        "latest_day": latest.isoformat(),
        "model_change": MODEL_CHANGE,
        "packing_change": PACKING_CHANGE,
        "series": {
            "lead_1": _series_all(daily, "regional", 1),
            "lead_2": _series_all(daily, "regional", 2),
            "lead_3": _series_all(daily, "global", 3),
        },
        "spread": _spread_series(daily_ens),
        "corrected_from": corrected_from,
        "windows": {},
    }
    cs = _corrected_spread(daily_corr, out["spread"]["day"])
    if cs is not None:
        out["spread"]["forecasts"]["corrected"] = cs
    for name, n in windows.items():
        start = (pd.Timestamp(latest) - pd.Timedelta(days=n - 1)).date() if n else None
        w = {"start": (start or first).isoformat(), "end": latest.isoformat()}
        w["table"] = _table_all(daily, period.Selection("regional", lead_day=1), start, latest)
        grid = []
        for k in (1, 2, 3):
            comp = "regional" if k <= 2 else "global"
            for reg in ("all", *REGIONS):
                for obs_set in ("main", "near_coast"):
                    if obs_set == "near_coast" and reg not in ("coastal_waters", "skagerrak"):
                        continue
                    sel = period.Selection(comp, obs_set=obs_set, lead_day=k, region=reg)
                    for row in _table_all(daily, sel, start, latest):
                        grid.append({"lead_day": k, "region": reg, "obs_set": obs_set} | row)
        w["grid"] = grid
        classes = []
        for basis in ("satellite", "forecast"):
            for wc in ("0", "1", "2", "3", "4"):
                sel = period.Selection("regional", lead_day=1, class_basis=basis, wind_class=wc)
                for row in _table(daily, sel, start, latest):
                    classes.append({"class_basis": basis, "wind_class": int(wc)} | row)
        w["wind_classes"] = classes
        w["ensemble"] = _ensemble(daily_ens, start, latest)
        w["corrected"] = _corrected_scores(daily_corr, start, latest)
        w["rank_histograms"] = _ranks(ranks, start, latest)
        out["windows"][name] = w
    return out


def index(
    days: list[date],
    day_files: list[date],
    latest: date,
    provisional: list[date],
    corrected_from: str | None = None,
) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "first_day": min(days).isoformat(),
        "latest_day": latest.isoformat(),
        "day_files": [d.isoformat() for d in day_files],
        "provisional": [d.isoformat() for d in provisional],
        "model_change": MODEL_CHANGE,
        "corrected_from": corrected_from,
        "labels": LABELS,
    }


def write_all(data: Path, days: list[date], latest: date, keep_days: int = 90) -> dict:
    """Write index, day files (the most recent ``keep_days``) and the scorecard."""
    from mfv.config import data_dir

    scores = data_dir() / "work" / "scores"
    daily = pd.read_parquet(scores / "daily_stats.parquet")
    daily_ens = pd.read_parquet(scores / "daily_ensemble.parquet")
    ranks = pd.read_parquet(scores / "rank_counts.parquet")
    dc_path = scores / "daily_corrected.parquet"
    daily_corr = pd.read_parquet(dc_path) if dc_path.exists() else None
    for t in (daily, daily_ens, daily_corr):
        if t is not None:
            t["day"] = pd.to_datetime(t["day"])
    from mfv.correct import registry

    champ = registry.load().get("champion") or {}
    corrected_from = champ.get("out_of_sample_from")
    provisional = [d for d in days if 0 <= (latest - d).days < 3]
    previous = data_dir() / "published" / "site" / "data" / "demo" / "day"
    recent = []
    for d in days:
        if (latest - d).days >= keep_days:
            continue
        out = data / "demo" / "day" / f"{d.isoformat()}.json"
        if collocated_path(d).exists():
            write_json(out, day_file(d, daily, d in provisional))
            recent.append(d)
        elif (previous / out.name).exists():
            # Carried forward from the previous publish (a fresh runner only has
            # the collocations of the days it just processed).
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes((previous / out.name).read_bytes())
            recent.append(d)
    write_json(
        data / "demo" / "scorecard.json",
        scorecard(daily, daily_ens, ranks, latest, daily_corr, corrected_from),
    )
    write_json(
        data / "demo" / "index.json", index(days, recent, latest, provisional, corrected_from)
    )
    return {"day_files": len(recent)}
