"""Ingest scatterometer winds (Copernicus Marine WIND_GLO_PHY_L3_NRT_012_002).

Each 0.25 degree daily dataset holds one satellite and one pass direction.
Every cell carries its own measurement time. Cells are kept with their
quality flags decoded into rain, land, ice and low quality, and an
``excluded`` column that applies the evaluation rules. One GeoParquet file per
day holds every satellite; re-running a day replaces that file.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import xarray as xr

from mfv import secrets
from mfv.config import AREA, data_dir

PRODUCT = "WIND_GLO_PHY_L3_NRT_012_002"
PRODUCT_DOI = "10.48670/moi-00182"
INSTRUMENT = {
    "metopb": "ascat",
    "metopc": "ascat",
    "hy2b": "hscat",
    "hy2c": "hscat",
    "oceansat3": "oscat",
    "fy3e": "windrad",
}
MAIN_SET = ("metopb", "metopc")
SECONDARY_SET = ("hy2b", "hy2c", "oceansat3", "fy3e")
PASSES = ("asc", "des")
VARIABLES = [
    "eastward_wind",
    "northward_wind",
    "wind_speed",
    "measurement_time",
    "wvc_quality_flag",
]

RAIN = 512
LAND = 32768
ICE = 16384
LOW_QUALITY = 64 | 1024 | 8192 | 65536 | 131072 | 262144 | 1048576 | 2097152 | 4194304
EXCLUDE_MASK = RAIN | LAND | ICE | LOW_QUALITY


def dataset_id(satellite: str, direction: str) -> str:
    return f"cmems_obs-wind_glo_phy_nrt_l3-{satellite}-{INSTRUMENT[satellite]}-{direction}-0.25deg_P1D-i"


def classify_flags(flags: np.ndarray) -> dict[str, np.ndarray]:
    f = np.nan_to_num(np.asarray(flags, float), nan=0).astype(np.int64)
    return {
        "rain": (f & RAIN) != 0,
        "land": (f & LAND) != 0,
        "ice": (f & ICE) != 0,
        "low_quality": (f & LOW_QUALITY) != 0,
        "excluded": (f & EXCLUDE_MASK) != 0,
    }


def to_cells(ds: xr.Dataset, satellite: str, direction: str, cells: pd.DataFrame) -> pd.DataFrame:
    """Rows for every cell with a wind value on one day of one dataset."""
    one = ds.isel(time=0)
    lat = one.latitude.values
    lon = one.longitude.values
    la, lo = np.meshgrid(lat, lon, indexing="ij")
    speed = one["wind_speed"].values.ravel()
    keep = np.isfinite(speed)
    t = one["measurement_time"].values.ravel()
    keep &= ~np.isnat(t)
    flags = one["wvc_quality_flag"].values.ravel()
    cls = classify_flags(flags)
    frame = pd.DataFrame(
        {
            "lat": np.round(la.ravel()[keep], 4),
            "lon": np.round(lo.ravel()[keep], 4),
            "satellite": satellite,
            "pass": direction,
            "main_set": satellite in MAIN_SET,
            "obs_time": pd.to_datetime(t[keep]).tz_localize("UTC"),
            "u": one["eastward_wind"].values.ravel()[keep].astype(np.float32),
            "v": one["northward_wind"].values.ravel()[keep].astype(np.float32),
            "speed": speed[keep].astype(np.float32),
            "flags": np.nan_to_num(flags[keep], nan=0).astype(np.int64),
            **{k: v[keep] for k, v in cls.items()},
        }
    )
    merged = frame.merge(cells[["cell_id", "lat", "lon"]], on=["lat", "lon"], how="left")
    if merged["cell_id"].isna().any():
        raise ValueError("satellite cells off the cell grid")
    merged["cell_id"] = merged["cell_id"].astype(np.int32)
    cols = ["cell_id", *[c for c in merged.columns if c != "cell_id"]]
    return merged[cols].sort_values(["cell_id", "obs_time"]).reset_index(drop=True)


def open_period(satellite: str, direction: str, start: date, end: date) -> xr.Dataset:
    """Load one dataset over the area for [start, end] (inclusive days)."""
    import copernicusmarine

    ds = copernicusmarine.open_dataset(
        dataset_id=dataset_id(satellite, direction),
        variables=VARIABLES,
        minimum_longitude=AREA.lon_min,
        maximum_longitude=AREA.lon_max,
        minimum_latitude=AREA.lat_min,
        maximum_latitude=AREA.lat_max,
        start_datetime=f"{start.isoformat()}T00:00:00",
        end_datetime=f"{end.isoformat()}T23:59:59",
        username=secrets.require("COPERNICUSMARINE_SERVICE_USERNAME"),
        password=secrets.require("COPERNICUSMARINE_SERVICE_PASSWORD"),
    )
    return ds.load()


def day_path(day: date) -> Path:
    return data_dir() / "work" / "satwind" / f"{day:%Y}" / f"{day:%Y%m%d}.parquet"


def log_path() -> Path:
    return data_dir() / "work" / "logs" / "ingest_satwind.jsonl"


def load_cells() -> gpd.GeoDataFrame:
    """Cell table (id, center, region, coast distance) built by mfv.regions."""
    return gpd.read_parquet(data_dir() / "regions" / "cells.parquet")


def ingest(
    start: date, end: date, satellites: tuple[str, ...] = MAIN_SET + SECONDARY_SET
) -> list[dict]:
    """Ingest [start, end] month by month; writes one GeoParquet file per day."""
    cells = load_cells()
    log = log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    out: list[dict] = []
    chunk_start = start
    while chunk_start <= end:
        nxt = (chunk_start.replace(day=1) + timedelta(days=32)).replace(day=1)
        chunk_end = min(end, nxt - timedelta(days=1))
        frames: dict[date, list[pd.DataFrame]] = {}
        status: dict[str, str] = {}
        nbytes = 0
        t0 = time.time()
        for sat in satellites:
            for direction in PASSES:
                key = f"{sat}-{direction}"
                try:
                    ds = open_period(sat, direction, chunk_start, chunk_end)
                except Exception as exc:  # dataset not covering this period, or service error
                    status[key] = f"missing: {type(exc).__name__}"
                    continue
                nbytes += int(sum(v.nbytes for v in ds.data_vars.values()))  # decoded size
                for t in ds.time.values:
                    day = pd.Timestamp(t).date()
                    rows = to_cells(ds.sel(time=[t]), sat, direction, cells)
                    frames.setdefault(day, []).append(rows)
                status[key] = f"ok {ds.sizes['time']} days"
        d = chunk_start
        while d <= chunk_end:
            parts = frames.get(d, [])
            path = day_path(d)
            path.parent.mkdir(parents=True, exist_ok=True)
            if parts:
                df = pd.concat(parts, ignore_index=True)
                df = df.merge(
                    cells[["cell_id", "region", "dist_coast_km", "coastal_cell"]], on="cell_id"
                )
                gdf = gpd.GeoDataFrame(
                    df, geometry=gpd.points_from_xy(df.lon, df.lat), crs="EPSG:4326"
                )
                gdf.attrs = {}
                gdf.to_parquet(path, index=False)
            d += timedelta(days=1)
        rec = {
            "start": chunk_start.isoformat(),
            "end": chunk_end.isoformat(),
            "datasets": status,
            "days_written": sum(1 for x in frames if chunk_start <= x <= chunk_end),
            "bytes_decoded": nbytes,
            "seconds": round(time.time() - t0, 1),
            "logged_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        with log.open("a") as f:
            f.write(json.dumps(rec) + "\n")
        out.append(rec)
        chunk_start = chunk_end + timedelta(days=1)
    return out
