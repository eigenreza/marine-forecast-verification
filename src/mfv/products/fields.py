"""Daily verification fields on the satellite cell grid.

For one satellite day, every forecast and lead day: the mean forecast error
(forecast minus satellite wind speed) per 0.25 degree cell over the day's
main-set observations, the mean satellite speed and the number of observations.

Written as
- a Cloud Optimized GeoTIFF per forecast and lead day (band 1 error, band 2
  observation count), for map clients and GIS tools,
- one CF-compliant NetCDF-4 file per day with every forecast and lead day,
- a rolling Zarr verification cube (sharded, so the file count stays small).
"""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import rasterio
import xarray as xr
from rasterio.transform import from_origin

from mfv.ingest.meps import cell_grid
from mfv.pipeline.collocate import out_path as collocated_path
from mfv.pipeline.verify import SETS

MODELS = ("aifs", "ifs", "meps")
LEAD_DAYS = (1, 2, 3)
CELL = 0.25
NAMES = {
    "aifs": "AI forecast (ECMWF AIFS Single)",
    "ifs": "Physics forecast (ECMWF IFS)",
    "meps": "Regional forecast (MET Norway MEPS)",
    "corrected": "Corrected forecast",
}


def _grid() -> tuple[np.ndarray, np.ndarray]:
    lat, lon = cell_grid()
    return lat[::-1].copy(), lon  # north to south, as rasters are stored


def transform():
    lat, lon = _grid()
    return from_origin(lon[0] - CELL / 2, lat[0] + CELL / 2, CELL, CELL)


def day_fields(day: date, models: tuple[str, ...] = MODELS) -> xr.Dataset:
    """Per-cell mean error, satellite speed and observation count for one day."""
    src = collocated_path(day).as_posix()
    lat, lon = _grid()
    shape = (len(models), len(LEAD_DAYS), len(lat), len(lon))
    err = np.full(shape, np.nan, np.float32)
    count = np.zeros(shape, np.int16)
    sat = np.full(shape[1:], np.nan, np.float32)
    con = duckdb.connect()
    for i, m in enumerate(models):
        q = con.execute(
            f"""
            SELECT lead_day, lat, lon, avg({m}_speed - speed) AS err, avg(speed) AS sat,
                   count(*) AS n
            FROM read_parquet('{src}')
            WHERE {SETS["main"]} AND {m}_speed IS NOT NULL AND NOT isnan({m}_speed)
            GROUP BY ALL
            """
        ).df()
        if q.empty:
            continue
        k = q.lead_day.to_numpy() - 1
        r = np.rint((lat[0] - q.lat.to_numpy()) / CELL).astype(int)
        c = np.rint((q.lon.to_numpy() - lon[0]) / CELL).astype(int)
        err[i, k, r, c] = q.err.to_numpy()
        count[i, k, r, c] = q.n.to_numpy()
        sat[k, r, c] = q.sat.to_numpy()
    con.close()
    ds = xr.Dataset(
        {
            "forecast_error": (
                ("model", "lead_day", "latitude", "longitude"),
                err,
                {
                    "long_name": "mean 10 m wind speed error, forecast minus satellite",
                    "units": "m s-1",
                },
            ),
            "n_obs": (
                ("model", "lead_day", "latitude", "longitude"),
                count,
                {"long_name": "number of satellite observations", "units": "1"},
            ),
            "satellite_speed": (
                ("lead_day", "latitude", "longitude"),
                sat,
                {
                    "standard_name": "wind_speed",
                    "long_name": "mean scatterometer 10 m stress-equivalent wind speed",
                    "units": "m s-1",
                },
            ),
        },
        coords={
            "model": ("model", list(models), {"long_name": "forecast"}),
            "lead_day": ("lead_day", list(LEAD_DAYS), {"long_name": "lead day", "units": "day"}),
            "latitude": (
                "latitude",
                lat,
                {"standard_name": "latitude", "units": "degrees_north", "axis": "Y"},
            ),
            "longitude": (
                "longitude",
                lon,
                {"standard_name": "longitude", "units": "degrees_east", "axis": "X"},
            ),
            "time": (
                (),
                np.datetime64(pd.Timestamp(day), "ns"),
                {"standard_name": "time", "long_name": "satellite day (UTC)"},
            ),
        },
        attrs={
            "Conventions": "CF-1.10",
            "title": "Daily 10 m wind forecast error against satellite scatterometer winds",
            "institution": "marine-forecast-verification",
            "source": "ECMWF AIFS Single and IFS (00 UTC runs), MET Norway MEPS; "
            "Copernicus Marine WIND_GLO_PHY_L3_NRT_012_002 (Metop-B and Metop-C ASCAT)",
            "comment": "Lead day k uses the 00 UTC run of the satellite day minus k-1 days. "
            "Main observation set: no rain, land, ice or low-quality flag, cell center "
            "at least 25 km from the coast.",
            "references": "https://github.com/eigenreza/marine-forecast-verification",
            "license": "CC-BY-4.0",
        },
    )
    return ds


def cog_path(root: Path, day: date, model: str, lead_day: int) -> Path:
    return root / f"{day:%Y}" / f"{day:%Y%m%d}" / f"error_{model}_lead{lead_day}.tif"


def write_cogs(ds: xr.Dataset, root: Path, day: date) -> list[Path]:
    """One COG per forecast and lead day with values; band 1 error, band 2 count."""
    paths = []
    for m in ds.model.values:
        for k in ds.lead_day.values:
            e = ds.forecast_error.sel(model=m, lead_day=k).values
            if not np.isfinite(e).any():
                continue
            n = ds.n_obs.sel(model=m, lead_day=k).values.astype(np.float32)
            path = cog_path(root, day, str(m), int(k))
            path.parent.mkdir(parents=True, exist_ok=True)
            profile = {
                "driver": "COG",
                "width": e.shape[1],
                "height": e.shape[0],
                "count": 2,
                "dtype": "float32",
                "crs": "EPSG:4326",
                "transform": transform(),
                "nodata": np.nan,
                "compress": "deflate",
                "blocksize": 256,
            }
            with rasterio.open(path, "w", **profile) as dst:
                dst.write(e.astype(np.float32), 1)
                dst.write(np.where(n > 0, n, np.nan).astype(np.float32), 2)
                dst.set_band_description(1, "forecast_error_m_s")
                dst.set_band_description(2, "n_obs")
                dst.update_tags(
                    forecast=NAMES[str(m)],
                    lead_day=str(int(k)),
                    satellite_day=day.isoformat(),
                    units="m s-1",
                )
            paths.append(path)
    return paths


def netcdf_path(root: Path, day: date) -> Path:
    return root / f"{day:%Y}" / f"{day:%Y%m%d}" / f"verification_{day:%Y%m%d}.nc"


def write_netcdf(ds: xr.Dataset, root: Path, day: date) -> Path:
    path = netcdf_path(root, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    enc = {v: {"zlib": True, "complevel": 4} for v in ds.data_vars}
    enc["forecast_error"]["_FillValue"] = np.float32(np.nan)
    enc["satellite_speed"]["_FillValue"] = np.float32(np.nan)
    ds.to_netcdf(path, engine="h5netcdf", encoding=enc)
    return path


def write_cube(days: list[date], path: Path) -> Path:
    """A Zarr v3 cube of the given days (dims time, model, lead_day, lat, lon), sharded."""
    parts = [day_fields(d).expand_dims("time") for d in days if collocated_path(d).exists()]
    cube = xr.concat(parts, dim="time")
    nt, nm, nk, ny, nx = cube.forecast_error.shape
    # One chunk per day, all days in one shard per variable: a handful of files.
    enc = {
        v: {"chunks": (1, nm, nk, ny, nx), "shards": (nt, nm, nk, ny, nx)}
        for v in ("forecast_error", "n_obs")
    }
    enc["satellite_speed"] = {"chunks": (1, nk, ny, nx), "shards": (nt, nk, ny, nx)}
    tmp = path.with_name(path.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    cube.to_zarr(tmp, mode="w", zarr_format=3, encoding=enc, consolidated=False)
    shutil.rmtree(path, ignore_errors=True)
    tmp.rename(path)
    return path


def cube_from_netcdf(paths: list[Path], path: Path) -> Path:
    """The verification cube from daily NetCDF files (dims time, model, lead day, lat, lon)."""
    parts = []
    for p in paths:
        with xr.open_dataset(p, engine="h5netcdf") as ds:
            parts.append(ds.load().expand_dims("time"))
    cube = xr.concat(parts, dim="time", join="outer", fill_value={"n_obs": 0})
    cube["n_obs"] = cube["n_obs"].astype(np.int16)
    nt, nm, nk, ny, nx = cube.forecast_error.shape
    enc = {
        v: {"chunks": (1, nm, nk, ny, nx), "shards": (nt, nm, nk, ny, nx)}
        for v in ("forecast_error", "n_obs")
    }
    enc["satellite_speed"] = {"chunks": (1, nk, ny, nx), "shards": (nt, nk, ny, nx)}
    for v in cube.data_vars:
        cube[v].encoding = {}
    tmp = path.with_name(path.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    cube.to_zarr(tmp, mode="w", zarr_format=3, encoding=enc, consolidated=False)
    shutil.rmtree(path, ignore_errors=True)
    tmp.rename(path)
    return path
