"""MEPS control forecast averaged onto the 0.25 degree satellite cells.

MEPS winds are given relative to its Lambert grid (x_wind, y_wind) and are
rotated to east and north components. For each satellite cell the sea points
of the 2.5 km grid inside the cell are averaged: wind speed as the mean of
point speeds (what the radar footprint sees), and the components as means.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache

import numpy as np
import xarray as xr
from scipy import sparse

from mfv.config import AREA, LEAD_STEPS, data_dir
from mfv.sources import metno
from mfv.verify.collocate import cell_matrix

# Index box of the MEPS grid that covers the area with a small margin.
Y0, Y1, X0, X1 = 204, 906, 49, 551
MIN_SEA_SHARE = 0.5


def cell_grid() -> tuple[np.ndarray, np.ndarray]:
    """Centers of the 0.25 degree satellite cells over the area (ascending)."""
    lat = np.round(np.arange(AREA.lat_min + 0.125, AREA.lat_max, 0.25), 4)
    lon = np.round(np.arange(AREA.lon_min + 0.125, AREA.lon_max, 0.25), 4)
    return lat, lon


@dataclass
class MepsGrid:
    lat: np.ndarray  # (y, x) of the index box
    lon: np.ndarray
    land: np.ndarray
    cos_a: np.ndarray  # rotation from grid to east/north
    sin_a: np.ndarray
    weights: sparse.csr_matrix  # (cells, points)
    n_sea: np.ndarray  # per cell, flattened (lat, lon)
    n_all: np.ndarray


def rotation(lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """cos and sin of the angle from east to the grid x axis, from the coordinates."""
    dlon = np.gradient(lon, axis=1)
    dlat = np.gradient(lat, axis=1)
    east = dlon * np.cos(np.radians(lat))
    angle = np.arctan2(dlat, east)
    return np.cos(angle), np.sin(angle)


def to_earth(x: np.ndarray, y: np.ndarray, grid: MepsGrid) -> tuple[np.ndarray, np.ndarray]:
    u = x * grid.cos_a - y * grid.sin_a
    v = x * grid.sin_a + y * grid.cos_a
    return u, v


@lru_cache(maxsize=1)
def load_grid() -> MepsGrid:
    """Static grid: coordinates, land fraction, rotation and cell weights (cached on disk)."""
    path = data_dir() / "work" / "static" / "meps_grid.npz"
    box = [(Y0, 1, Y1), (X0, 1, X1)]
    if path.exists():
        z = np.load(path)
        lat, lon, land = z["lat"], z["lon"], z["land"]
    else:
        url = metno.det_url(datetime(2026, 11, 1))
        with metno.Client() as c:
            lat = c.coordinate(url, "latitude", box)
            lon = c.coordinate(url, "longitude", box)
            land = c.array(url, "land_area_fraction", [(0, 1, 0), (0, 1, 0), *box])[0, 0]
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, lat=lat, lon=lon, land=land)
    cos_a, sin_a = rotation(lat, lon)
    clat, clon = cell_grid()
    glat, glon = np.meshgrid(clat, clon, indexing="ij")
    w, n_sea, n_all = cell_matrix(
        lat.ravel(), lon.ravel(), land.ravel(), glat.ravel(), glon.ravel()
    )
    return MepsGrid(lat, lon, land, cos_a, sin_a, w, n_sea, n_all)


def read_meps(run: datetime, client: metno.Client, max_step: int = 48) -> xr.Dataset:
    """Read one MEPS run and average it onto the satellite cells.

    Steps 0..max_step every 6 h are read; later steps of the 0..72 h axis are
    missing (MEPS reaches 66 h).
    """
    grid = load_grid()
    steps = [s for s in LEAD_STEPS if s <= max_step]
    slab = [(0, 6, steps[-1]), (0, 1, 0), (Y0, 1, Y1), (X0, 1, X1)]
    for url in metno.det_urls(run):
        try:
            x = client.array(url, "x_wind_10m", slab)[:, 0].astype(np.float64)
            break
        except FileNotFoundError:
            continue
    else:
        raise FileNotFoundError(f"no MEPS file for {run:%Y-%m-%d %H} UTC")
    y = client.array(url, "y_wind_10m", slab)[:, 0].astype(np.float64)
    bad = (np.abs(x) > metno.FILL_LIMIT) | (np.abs(y) > metno.FILL_LIMIT)
    x[bad] = np.nan
    y[bad] = np.nan
    u, v = to_earth(x, y, grid)
    speed = np.hypot(x, y)

    clat, clon = cell_grid()
    ok = (grid.n_all > 0) & (grid.n_sea >= MIN_SEA_SHARE * grid.n_all)
    out = {}
    for name, field in (("u10", u), ("v10", v), ("speed", speed)):
        flat = field.reshape(len(steps), -1)
        mean = np.asarray(grid.weights @ flat.T).T  # (steps, cells)
        mean[:, ~ok] = np.nan
        full = np.full((len(LEAD_STEPS), clat.size * clon.size), np.nan)
        full[: len(steps)] = mean
        out[name] = (
            ("step", "latitude", "longitude"),
            full.reshape(len(LEAD_STEPS), clat.size, clon.size),
        )
    return xr.Dataset(
        out,
        coords={
            "step": [np.timedelta64(s, "h") for s in LEAD_STEPS],
            "latitude": clat,
            "longitude": clon,
        },
    )
