"""Match forecasts to satellite cells in time and space.

Time: linear interpolation between the 6-hourly steps around each cell's own
observation time. Space: bilinear interpolation for regular latitude and
longitude grids; for the fine regional grid, the mean over the sea points that
fall inside each satellite cell.
"""

from __future__ import annotations

import numpy as np
from scipy import sparse


def interp_steps(values: np.ndarray, steps: np.ndarray, hours: np.ndarray) -> np.ndarray:
    """Linear interpolation in forecast step.

    ``values`` has the step axis first and the point axis last (or is 1-D,
    one value per step, shared by every point). Points outside the step range
    are missing. A missing neighbour makes the result missing unless the point
    sits exactly on the other step.
    """
    steps = np.asarray(steps, dtype=float)
    hours = np.asarray(hours, dtype=float)
    values = np.asarray(values, dtype=float)
    k = np.clip(np.searchsorted(steps, hours, side="right") - 1, 0, len(steps) - 2)
    w = (hours - steps[k]) / (steps[k + 1] - steps[k])
    outside = (hours < steps[0]) | (hours > steps[-1])

    if values.ndim == 1:
        left, right = values[k], values[k + 1]
    else:
        n = values.shape[-1]
        idx = np.arange(n)
        left = np.moveaxis(values[k, ..., idx], 0, -1)
        right = np.moveaxis(values[k + 1, ..., idx], 0, -1)
    with np.errstate(invalid="ignore"):
        out = np.where(w == 0, left, np.where(w == 1, right, left * (1 - w) + right * w))
    return np.where(outside, np.nan, out)


def _fractional_index(axis: np.ndarray, points: np.ndarray) -> np.ndarray:
    d = axis[1] - axis[0]
    if not np.allclose(np.diff(axis), d):
        raise ValueError("grid axis must be evenly spaced")
    return (points - axis[0]) / d


def bilinear(
    field: np.ndarray, lat: np.ndarray, lon: np.ndarray, plat: np.ndarray, plon: np.ndarray
) -> np.ndarray:
    """Bilinear interpolation on a regular grid; the last two axes are (lat, lon).

    Latitude may be ascending or descending. Returns an array with the leading
    axes of ``field`` and one trailing axis of points; points outside the grid
    are missing.
    """
    fi = _fractional_index(np.asarray(lat, float), np.asarray(plat, float))
    fj = _fractional_index(np.asarray(lon, float), np.asarray(plon, float))
    nlat, nlon = len(lat), len(lon)
    eps = 1e-9
    outside = (fi < -eps) | (fi > nlat - 1 + eps) | (fj < -eps) | (fj > nlon - 1 + eps)
    fi = np.clip(fi, 0, nlat - 1)
    fj = np.clip(fj, 0, nlon - 1)
    i0 = np.clip(np.floor(fi).astype(int), 0, nlat - 2)
    j0 = np.clip(np.floor(fj).astype(int), 0, nlon - 2)
    wi = fi - i0
    wj = fj - j0
    f = np.asarray(field, float)
    out = (
        f[..., i0, j0] * (1 - wi) * (1 - wj)
        + f[..., i0 + 1, j0] * wi * (1 - wj)
        + f[..., i0, j0 + 1] * (1 - wi) * wj
        + f[..., i0 + 1, j0 + 1] * wi * wj
    )
    return np.where(outside, np.nan, out)


def sample_field(
    field: np.ndarray,
    steps: np.ndarray,
    lat: np.ndarray,
    lon: np.ndarray,
    plat: np.ndarray,
    plon: np.ndarray,
    hours: np.ndarray,
) -> np.ndarray:
    """Forecast at points and lead hours. ``field`` is (step, ..., lat, lon).

    Returns (..., point): for an ensemble field (step, member, lat, lon) the
    result is (member, point).
    """
    at_points = bilinear(field, lat, lon, plat, plon)  # (step, ..., point)
    return interp_steps(at_points, steps, hours)


def cell_matrix(
    plat: np.ndarray,
    plon: np.ndarray,
    land_fraction: np.ndarray,
    cell_lat: np.ndarray,
    cell_lon: np.ndarray,
    half: float = 0.125,
    land_threshold: float = 0.5,
) -> tuple[sparse.csr_matrix, np.ndarray, np.ndarray]:
    """Sparse averaging matrix from fine-grid sea points to cells.

    A point belongs to a cell when it lies in [center - half, center + half)
    in both latitude and longitude. Sea points have land fraction below the
    threshold. Returns (W, n_sea, n_all) with W of shape (cells, points), each
    row summing to 1 over the cell's sea points.
    """
    plat, plon = np.ravel(plat), np.ravel(plon)
    land = np.ravel(land_fraction)
    cell_lat, cell_lon = np.asarray(cell_lat, float), np.asarray(cell_lon, float)
    width = 2 * half
    lat0, lon0 = cell_lat.min() - half, cell_lon.min() - half
    pi = np.floor((plat - lat0) / width + 1e-9).astype(np.int64)
    pj = np.floor((plon - lon0) / width + 1e-9).astype(np.int64)
    ci = np.rint((cell_lat - half - lat0) / width).astype(np.int64)
    cj = np.rint((cell_lon - half - lon0) / width).astype(np.int64)
    ncols = int(max(pj.max(initial=0), cj.max(initial=0))) + 1
    pkey = pi * ncols + pj
    ckey = ci * ncols + cj
    lookup = {k: n for n, k in enumerate(ckey.tolist())}
    rows = np.array([lookup.get(k, -1) for k in pkey.tolist()], dtype=np.int64)
    inside = rows >= 0
    n_cells = len(cell_lat)
    n_all = np.bincount(rows[inside], minlength=n_cells)
    sea = inside & (land < land_threshold)
    n_sea = np.bincount(rows[sea], minlength=n_cells)
    cols = np.nonzero(sea)[0]
    data = 1.0 / n_sea[rows[sea]]
    w = sparse.csr_matrix((data, (rows[sea], cols)), shape=(n_cells, len(plat)))
    return w, n_sea, n_all


def area_mean_to_cells(
    values: np.ndarray,
    plat: np.ndarray,
    plon: np.ndarray,
    land_fraction: np.ndarray,
    cell_lat: np.ndarray,
    cell_lon: np.ndarray,
    half: float = 0.125,
    min_sea_share: float = 0.5,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Mean of fine-grid values over the sea part of each cell.

    ``values`` is (..., points). Cells with less than ``min_sea_share`` of their
    points at sea (or no points) are missing.
    """
    w, n_sea, n_all = cell_matrix(plat, plon, land_fraction, cell_lat, cell_lon, half)
    vals = np.asarray(values, float)
    flat = vals.reshape(-1, vals.shape[-1])
    out = (w @ flat.T).T.reshape(*vals.shape[:-1], len(n_sea))
    with np.errstate(invalid="ignore", divide="ignore"):
        ok = (n_all > 0) & (n_sea / np.maximum(n_all, 1) >= min_sea_share)
    return np.where(ok, out, np.nan), n_sea, n_all
