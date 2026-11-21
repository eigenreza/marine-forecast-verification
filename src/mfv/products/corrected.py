"""The corrected forecast for the next 3 days, from the latest 00 UTC run.

For every sea cell of the area and every 6-hourly step from 0 to 72 hours, the
champion correction model turns the raw forecasts (AI, physics, regional,
both ensembles) into calibrated quantiles of 10 m wind speed. The regional
forecast enters only up to 48 hours, as in training (the model never saw it
on lead day 3).

Outputs: CF-compliant NetCDF-4 with all quantiles and steps, COG previews of
the median at 12 UTC on each of the three days, and one JSON series per named
area for the demo.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import xarray as xr

from mfv.config import LEAD_STEPS, data_dir
from mfv.correct import metrics as mt
from mfv.correct.features import add_features
from mfv.correct.model import CorrectionModel
from mfv.ingest import forecasts as fc
from mfv.verify.collocate import bilinear

STEPS = np.asarray(LEAD_STEPS)
MEPS_MAX_HOURS = 48
PREVIEW_STEPS = (12, 36, 60)
SCHEMA_VERSION = 1


def _run(model: str, run: datetime) -> xr.Dataset | None:
    cube = fc.read_cube(model)
    t = np.datetime64(run, "ns")
    if t not in cube.init_time.values:
        return None
    ds = cube.sel(init_time=t).load()
    return ds if np.isfinite(ds["u10"].values).any() else None


def sea_cells() -> gpd.GeoDataFrame:
    c = gpd.read_parquet(data_dir() / "regions" / "cells.parquet")
    return c[~c["on_land"]].reset_index(drop=True)


def inputs(run: datetime, cells: gpd.GeoDataFrame) -> pd.DataFrame:
    """One row per (step, cell) with the raw forecasts at the cell center."""
    n = len(cells)
    lat, lon = cells["lat"].to_numpy(), cells["lon"].to_numpy()
    base = pd.DataFrame(
        {
            "step": np.repeat(STEPS, n),
            "cell_id": np.tile(cells["cell_id"].to_numpy(), len(STEPS)),
            "lat": np.tile(lat, len(STEPS)),
            "lon": np.tile(lon, len(STEPS)),
            "region": np.tile(cells["region"].to_numpy(), len(STEPS)),
            "dist_coast_km": np.tile(cells["dist_coast_km"].to_numpy(), len(STEPS)),
        }
    )
    base["obs_time"] = pd.Timestamp(run, tz="UTC") + pd.to_timedelta(base["step"], "h")
    base["lead_hours"] = base["step"].astype(float)
    for m in ("aifs", "ifs"):
        ds = _run(m, run)
        if ds is None:
            raise LookupError(f"{m} run {run:%Y-%m-%d} missing")
        u = bilinear(ds["u10"].values, ds.latitude.values, ds.longitude.values, lat, lon)
        v = bilinear(ds["v10"].values, ds.latitude.values, ds.longitude.values, lat, lon)
        base[f"{m}_u"] = u.reshape(-1)
        base[f"{m}_v"] = v.reshape(-1)
        base[f"{m}_speed"] = np.hypot(u, v).reshape(-1)
    ds = _run("meps", run)
    for c in ("u", "v", "speed"):
        base[f"meps_{c}"] = np.nan
    if ds is not None:
        mlat, mlon = ds.latitude.values, ds.longitude.values
        i = np.rint((lat - mlat[0]) / (mlat[1] - mlat[0])).astype(int)
        j = np.rint((lon - mlon[0]) / (mlon[1] - mlon[0])).astype(int)
        for c, var in (("u", "u10"), ("v", "v10"), ("speed", "speed")):
            vals = ds[var].values[:, i, j].reshape(-1)
            base[f"meps_{c}"] = np.where(base["step"] <= MEPS_MAX_HOURS, vals, np.nan)
    for m in ("aifs_ens", "ifs_ens"):
        ds = _run(m, run)
        base[f"{m}_mean"] = np.nan
        base[f"{m}_var"] = np.nan
        if ds is None:
            continue
        u = bilinear(ds["u10"].values, ds.latitude.values, ds.longitude.values, lat, lon)
        v = bilinear(ds["v10"].values, ds.latitude.values, ds.longitude.values, lat, lon)
        sp = np.hypot(u, v)  # (step, member, cell)
        sp = sp[:, np.isfinite(sp).any(axis=(0, 2)), :]
        base[f"{m}_mean"] = np.nanmean(sp, axis=1).reshape(-1)
        base[f"{m}_var"] = np.nanvar(sp, axis=1, ddof=1).reshape(-1)
    return base


def forecast(run: datetime, model: CorrectionModel) -> xr.Dataset:
    from mfv.ingest.meps import cell_grid

    cells = sea_cells()
    rows = inputs(run, cells)
    feats = add_features(rows)
    if "after_change" in model.features:
        feats["after_change"] = np.float32(1.0)
    q = model.predict(feats)
    clat, clon = cell_grid()
    lat_i = np.rint((rows["lat"].to_numpy() - clat[0]) / 0.25).astype(int)
    lon_i = np.rint((rows["lon"].to_numpy() - clon[0]) / 0.25).astype(int)
    step_i = np.searchsorted(STEPS, rows["step"].to_numpy())
    shape = (len(STEPS), len(mt.LEVELS), len(clat), len(clon))
    out = np.full(shape, np.nan, np.float32)
    raw = {
        m: np.full((len(STEPS), len(clat), len(clon)), np.nan, np.float32) for m in ("aifs", "ifs")
    }
    for k in range(len(mt.LEVELS)):
        out[step_i, k, lat_i, lon_i] = q[:, k]
    for m in raw:
        raw[m][step_i, lat_i, lon_i] = rows[f"{m}_speed"].to_numpy()
    times = np.array([np.datetime64(run + timedelta(hours=int(s)), "ns") for s in STEPS])
    lat_attrs = {"standard_name": "latitude", "units": "degrees_north", "axis": "Y"}
    lon_attrs = {"standard_name": "longitude", "units": "degrees_east", "axis": "X"}
    return xr.Dataset(
        {
            "wind_speed_quantile": (
                ("time", "quantile", "latitude", "longitude"),
                out,
                {
                    "standard_name": "wind_speed",
                    "long_name": "corrected 10 m wind speed, quantiles of the predictive distribution",
                    "units": "m s-1",
                },
            ),
            "aifs_wind_speed": (
                ("time", "latitude", "longitude"),
                raw["aifs"],
                {
                    "standard_name": "wind_speed",
                    "long_name": "AI forecast (ECMWF AIFS Single) 10 m wind speed",
                    "units": "m s-1",
                },
            ),
            "ifs_wind_speed": (
                ("time", "latitude", "longitude"),
                raw["ifs"],
                {
                    "standard_name": "wind_speed",
                    "long_name": "physics forecast (ECMWF IFS) 10 m wind speed",
                    "units": "m s-1",
                },
            ),
        },
        coords={
            "time": ("time", times, {"standard_name": "time"}),
            "forecast_reference_time": (
                (),
                np.datetime64(run, "ns"),
                {"standard_name": "forecast_reference_time"},
            ),
            "quantile": (
                "quantile",
                np.asarray(mt.LEVELS),
                {"long_name": "probability level", "units": "1"},
            ),
            "latitude": ("latitude", clat, lat_attrs),
            "longitude": ("longitude", clon, lon_attrs),
        },
        attrs={
            "Conventions": "CF-1.10",
            "title": "Corrected 10 m wind speed forecast with quantiles, next 3 days",
            "institution": "marine-forecast-verification",
            "source": f"correction model {model.version} (LightGBM quantiles with conformal calibration) "
            "applied to ECMWF AIFS, IFS, AIFS ENS, IFS ENS and MET Norway MEPS 00 UTC runs",
            "comment": "The model learns at satellite cells and pass times and is applied to every "
            "sea cell at every step; see the documentation for where it is less trustworthy.",
            "references": "https://github.com/eigenreza/marine-forecast-verification",
            "license": "CC-BY-4.0",
        },
    )


def run_dir(root: Path, run: date) -> Path:
    return root / f"{run:%Y}" / f"{run:%Y%m%d}"


def write(ds: xr.Dataset, root: Path, run: date) -> list[Path]:
    import rasterio

    from mfv.products.fields import transform

    d = run_dir(root, run)
    d.mkdir(parents=True, exist_ok=True)
    nc = d / f"corrected_{run:%Y%m%d}.nc"
    enc = {
        v: {"zlib": True, "complevel": 4, "_FillValue": np.float32(np.nan)} for v in ds.data_vars
    }
    ds.to_netcdf(nc, engine="h5netcdf", encoding=enc)
    paths = [nc]
    med = ds["wind_speed_quantile"].sel(quantile=0.5)
    for s in PREVIEW_STEPS:
        arr = med.isel(time=int(np.searchsorted(STEPS, s))).values[::-1]  # north up
        p = d / f"median_step{s:03d}.tif"
        with rasterio.open(
            p,
            "w",
            driver="COG",
            width=arr.shape[1],
            height=arr.shape[0],
            count=1,
            dtype="float32",
            crs="EPSG:4326",
            transform=transform(),
            nodata=np.nan,
            compress="deflate",
        ) as dst:
            dst.write(arr.astype(np.float32), 1)
            dst.set_band_description(1, "corrected_wind_speed_median_m_s")
        paths.append(p)
    return paths


def area_series(ds: xr.Dataset, model_version: str) -> dict:
    """3-day series per named area: median, ranges and raw forecasts (area means)."""
    reg = data_dir() / "regions"
    areas = gpd.read_parquet(reg / "named_areas.parquet")
    pairs = pd.read_parquet(reg / "area_cells.parquet")
    cells = gpd.read_parquet(reg / "cells.parquet").set_index("cell_id")
    lat0, lon0 = float(ds.latitude[0]), float(ds.longitude[0])
    out = []
    for _, a in areas.iterrows():
        ids = pairs.loc[pairs.key == a.key, "cell_id"]
        if ids.empty:
            continue
        ii = np.rint((cells.loc[ids, "lat"].to_numpy() - lat0) / 0.25).astype(int)
        jj = np.rint((cells.loc[ids, "lon"].to_numpy() - lon0) / 0.25).astype(int)
        q = ds["wind_speed_quantile"].values[:, :, ii, jj]  # time, quantile, cell
        mean_q = np.nanmean(q, axis=2)
        series = {
            f"q{round(lv * 1000):03d}": [
                None if not np.isfinite(x) else round(float(x), 1) for x in mean_q[:, k]
            ]
            for k, lv in enumerate(mt.LEVELS)
        }
        for m in ("aifs", "ifs"):
            v = np.nanmean(ds[f"{m}_wind_speed"].values[:, ii, jj], axis=1)
            series[m] = [None if not np.isfinite(x) else round(float(x), 1) for x in v]
        c = a.geometry.centroid
        out.append(
            {
                "key": a.key,
                "name": a["name"],
                "kind": a.kind,
                "source": a.source,
                "center": [round(c.x, 3), round(c.y, 3)],
                "n_cells": len(ids),
            }
            | series
        )
    times = [pd.Timestamp(t).strftime("%Y-%m-%dT%H:%MZ") for t in ds.time.values]
    return {
        "schema_version": SCHEMA_VERSION,
        "run": pd.Timestamp(ds.forecast_reference_time.values).strftime("%Y-%m-%dT%H:%MZ"),
        "model": model_version,
        "times": times,
        "levels": list(mt.LEVELS),
        "areas": out,
    }
