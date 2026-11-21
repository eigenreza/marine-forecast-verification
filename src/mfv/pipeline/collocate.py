"""Collocate satellite cells with every forecast for one satellite day.

For each satellite observation on day D and each lead day k, the 00 UTC run of
D - (k - 1) is interpolated to the cell's own observation time (linear between
6-hourly steps) and position (bilinear on the 0.25 degree model grid; MEPS is
already averaged onto the cells). Ensemble members are reduced at once to the
per-cell values the scores need: mean, unbiased variance, member count, fair
CRPS and the rank of the satellite value among the members.

Output: one GeoParquet file per satellite day with one row per observation and
lead day.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import xarray as xr

from mfv.config import LEAD_STEPS, data_dir
from mfv.ingest import forecasts as fc
from mfv.ingest import satwind
from mfv.ingest.meps import cell_grid
from mfv.verify.collocate import interp_steps, sample_field
from mfv.verify.ensemble import crps_fair
from mfv.verify.leaddays import LEAD_DAYS

DETERMINISTIC = ("aifs", "ifs")
ENSEMBLES = ("aifs_ens", "ifs_ens")
STEPS = np.asarray(LEAD_STEPS, float)


def out_path(day: date) -> Path:
    return data_dir() / "work" / "collocated" / f"{day:%Y}" / f"{day:%Y%m%d}.parquet"


def _run_fields(model: str, run: datetime) -> xr.Dataset | None:
    """One run from a model cube, or None if the run is missing (all NaN or outside)."""
    cube = fc.read_cube(model)
    t = np.datetime64(run, "ns")
    if t not in cube.init_time.values:
        return None
    ds = cube.sel(init_time=t).load()
    if not np.isfinite(ds["u10"].values).any():
        return None
    return ds


def _seed(*parts: object) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


def _rank(members: np.ndarray, obs: np.ndarray, seed: int) -> np.ndarray:
    below = np.sum(members < obs[:, None], axis=1)
    ties = np.sum(members == obs[:, None], axis=1)
    rng = np.random.default_rng(seed)
    return below + rng.integers(0, ties + 1)


def collocate_day(day: date, obs: pd.DataFrame | None = None) -> gpd.GeoDataFrame:
    """Collocated rows for every observation of a satellite day and lead days 1 to 3."""
    if obs is None:
        obs = gpd.read_parquet(satwind.day_path(day))
    obs = obs.reset_index(drop=True)
    clat, clon = cell_grid()
    lat_i = np.rint((obs["lat"].to_numpy() - clat[0]) / 0.25).astype(int)
    lon_i = np.rint((obs["lon"].to_numpy() - clon[0]) / 0.25).astype(int)
    obs_t = obs["obs_time"].dt.tz_convert("UTC").dt.tz_localize(None).to_numpy("datetime64[ns]")

    frames = []
    for k in LEAD_DAYS:
        run = datetime(day.year, day.month, day.day) - timedelta(days=k - 1)
        hours = (obs_t - np.datetime64(run, "ns")) / np.timedelta64(1, "h")
        out = obs.copy()
        out["lead_day"] = np.int8(k)
        out["run"] = pd.Timestamp(run, tz="UTC")
        out["lead_hours"] = hours.astype(np.float32)
        sat = out["speed"].to_numpy(np.float64)

        for m in DETERMINISTIC:
            ds = _run_fields(m, run)
            if ds is None:
                u = v = np.full(len(out), np.nan)
            else:
                lat, lon = ds.latitude.values, ds.longitude.values
                u = sample_field(
                    ds.u10.values, STEPS, lat, lon, out.lat.values, out.lon.values, hours
                )
                v = sample_field(
                    ds.v10.values, STEPS, lat, lon, out.lat.values, out.lon.values, hours
                )
            out[f"{m}_u"] = u.astype(np.float32)
            out[f"{m}_v"] = v.astype(np.float32)
            out[f"{m}_speed"] = np.hypot(u, v).astype(np.float32)

        ds = _run_fields("meps", run) if k <= 2 else None
        if ds is None:
            mu = mv = ms = np.full(len(out), np.nan)
        else:
            mu, mv, ms = (
                interp_steps(ds[name].values[:, lat_i, lon_i], STEPS, hours)  # (step, obs) -> obs
                for name in ("u10", "v10", "speed")
            )
        out["meps_u"] = mu.astype(np.float32)
        out["meps_v"] = mv.astype(np.float32)
        out["meps_speed"] = ms.astype(np.float32)

        for m in ENSEMBLES:
            ds = _run_fields(m, run)
            cols = {f"{m}_{c}": np.full(len(out), np.nan) for c in ("mean", "var", "crps")}
            cols[f"{m}_n"] = np.zeros(len(out))
            cols[f"{m}_rank"] = np.full(len(out), -1)
            if ds is not None:
                lat, lon = ds.latitude.values, ds.longitude.values
                u = sample_field(
                    ds.u10.values, STEPS, lat, lon, out.lat.values, out.lon.values, hours
                )
                v = sample_field(
                    ds.v10.values, STEPS, lat, lon, out.lat.values, out.lon.values, hours
                )
                members = np.hypot(u, v).T  # (obs, member)
                # A member absent from the whole run (the GRIB2 open data of the
                # physics ensemble has no control member) is left out.
                members = members[:, np.isfinite(members).any(axis=0)]
                n = np.sum(np.isfinite(members), axis=1)
                ok = (n == members.shape[1]) & np.isfinite(sat)
                if ok.any():
                    mem = members[ok]
                    cols[f"{m}_mean"][ok] = mem.mean(axis=1)
                    cols[f"{m}_var"][ok] = mem.var(axis=1, ddof=1)
                    cols[f"{m}_crps"][ok] = crps_fair(mem, sat[ok])
                    cols[f"{m}_rank"][ok] = _rank(mem, sat[ok], _seed(day, k, m))
                cols[f"{m}_n"] = n
            for c, arr in cols.items():
                dtype = np.int16 if c.endswith(("_n", "_rank")) else np.float32
                out[c] = arr.astype(dtype)
        frames.append(out)

    res = pd.concat(frames, ignore_index=True)
    return gpd.GeoDataFrame(res, geometry="geometry", crs="EPSG:4326")


MODELS = (*DETERMINISTIC, "meps", *ENSEMBLES)


def log_path() -> Path:
    return data_dir() / "work" / "logs" / "collocate.jsonl"


def inputs_used(res: pd.DataFrame) -> dict[str, list[int]]:
    """Lead days for which each forecast contributed values to a collocated day."""
    used = {}
    for m in MODELS:
        col = f"{m}_n" if m in ENSEMBLES else f"{m}_speed"
        ok = res[col] > 0 if m in ENSEMBLES else res[col].notna()
        used[m] = sorted(int(k) for k in res.loc[ok, "lead_day"].unique())
    return used


def expected_inputs(day: date, available: dict[str, set[str]]) -> dict[str, list[int]]:
    """Lead days each forecast should contribute, given the runs ingested so far."""
    out = {}
    for m in MODELS:
        leads = []
        for k in LEAD_DAYS:
            if m == "meps" and k > 2:
                continue
            if (day - timedelta(days=k - 1)).isoformat() in available[m]:
                leads.append(k)
        out[m] = leads
    return out


def write_day(day: date) -> dict:
    t0 = time.time()
    path = satwind.day_path(day)
    if not path.exists():
        return {"day": day.isoformat(), "status": "missing", "rows": 0}
    res = collocate_day(day)
    out = out_path(day)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    res.to_parquet(tmp, index=False)
    tmp.replace(out)
    return {
        "day": day.isoformat(),
        "status": "ok",
        "rows": len(res),
        "inputs": inputs_used(res),
        "satwind_mtime": path.stat().st_mtime,
        "seconds": round(time.time() - t0, 1),
    }


def _records() -> dict[str, dict]:
    path = log_path()
    recs: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                recs[r["day"]] = r
    return recs


def todo(days: Iterable[date], force: bool = False) -> list[date]:
    """Days whose collocation is absent, older than its satellite file, or
    missing a forecast run that has been ingested since."""
    available = {m: fc.done_days(m) for m in MODELS}
    recs = _records()
    out = []
    for d in days:
        sat = satwind.day_path(d)
        if not sat.exists():
            continue
        r = recs.get(d.isoformat())
        if force or r is None or r["status"] != "ok" or not out_path(d).exists():
            out.append(d)
            continue
        if sat.stat().st_mtime > r.get("satwind_mtime", 0):
            out.append(d)
            continue
        exp = expected_inputs(d, available)
        if any(set(exp[m]) - set(r["inputs"].get(m, [])) for m in MODELS):
            out.append(d)
    return out


def run(
    days: Iterable[date],
    force: bool = False,
    workers: int = 4,
    progress: Callable[[dict], None] | None = None,
) -> list[dict]:
    """Collocate every day that needs it, in parallel processes, and log each result."""
    pending = todo(days, force)
    log = log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    recs = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(write_day, d): d for d in pending}
        for f in as_completed(futs):
            try:
                rec = f.result()
            except Exception as e:  # recorded and reported, the other days go on
                rec = {"day": futs[f].isoformat(), "status": "failed", "error": repr(e)[:300]}
            with log.open("a") as fh:
                fh.write(json.dumps(rec) + "\n")
            recs.append(rec)
            if progress:
                progress(rec)
    return sorted(recs, key=lambda r: r["day"])
