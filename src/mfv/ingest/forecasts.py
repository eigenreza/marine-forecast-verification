"""Ingest 00 UTC ECMWF forecasts into local Zarr cubes, one cube per model.

Each cube covers the area at 0.25 degree on the models' own grid, the
6-hourly steps 0 to 72 h, and one init time per day. The init_time axis is
allocated up front, so writing a day is a region write that replaces exactly
that day (idempotent), and the store is sharded by 32 days to keep the file
count small.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import numpy as np
import xarray as xr
import zarr
from zarr.codecs import ZstdCodec

from mfv.config import AREA, LEAD_STEPS, USER_AGENT, data_dir
from mfv.sources import dynamical, ecmwf_grib, metno

# First 00 UTC run of each model in the history.
START = {
    "aifs": date(2025, 2, 26),
    "ifs": date(2025, 2, 26),
    "aifs_ens": date(2025, 7, 2),
    "ifs_ens": date(2025, 7, 2),
    "meps": date(2025, 2, 26),
}
CUBE_END = date(2027, 12, 31)
SHARD_DAYS = 32
N_MEMBERS = 51
EPOCH = np.datetime64("1970-01-01T00:00", "h")

VARIABLES = {
    "u10": {"standard_name": "eastward_wind", "long_name": "10 metre eastward wind"},
    "v10": {"standard_name": "northward_wind", "long_name": "10 metre northward wind"},
}
MEPS_VARIABLES = {
    **VARIABLES,
    "speed": {
        "standard_name": "wind_speed",
        "long_name": "10 metre wind speed, mean of point speeds over the sea part of the cell",
    },
}
SOURCES = {
    "meps": "MET Norway MEPS deterministic control, 2.5 km, averaged to 0.25 degree cells (CC BY 4.0)",
}


def variables_for(model: str) -> dict:
    return MEPS_VARIABLES if model == "meps" else VARIABLES


def grid() -> tuple[np.ndarray, np.ndarray]:
    """Latitudes (descending) and longitudes of the 0.25 degree model grid over the area."""
    lat = np.round(np.arange(AREA.lat_max, AREA.lat_min - 1e-9, -0.25), 4)
    lon = np.round(np.arange(AREA.lon_min, AREA.lon_max + 1e-9, 0.25), 4)
    return lat, lon


def grid_for(model: str) -> tuple[np.ndarray, np.ndarray]:
    """Grid of a cube: the models' own 0.25 degree grid, or the satellite cells for MEPS."""
    if model == "meps":
        from mfv.ingest.meps import cell_grid

        return cell_grid()
    return grid()


def cube_path(model: str) -> Path:
    return data_dir() / "work" / "cubes" / f"{model}.zarr"


def log_path(model: str) -> Path:
    return data_dir() / "work" / "logs" / f"ingest_{model}.jsonl"


def is_ensemble(model: str) -> bool:
    return model.endswith("_ens")


def ensure_cube(model: str, path: Path | None = None) -> zarr.Group:
    """Open the cube, creating it with CF metadata and an empty (NaN) time axis if needed."""
    path = path or cube_path(model)
    if path.exists():
        return zarr.open_group(path, mode="r+")
    path.parent.mkdir(parents=True, exist_ok=True)
    g = zarr.open_group(path, mode="w-", zarr_format=3)
    lat, lon = grid_for(model)
    n_days = (CUBE_END - START[model]).days + 1
    first = np.datetime64(START[model].isoformat() + "T00", "h")
    hours = (first - EPOCH).astype(np.int64) + 24 * np.arange(n_days, dtype=np.int64)

    dims: tuple[str, ...] = ("init_time", "step")
    shape: tuple[int, ...] = (n_days, len(LEAD_STEPS))
    if is_ensemble(model):
        dims += ("number",)
        shape += (N_MEMBERS,)
    dims += ("latitude", "longitude")
    shape += (len(lat), len(lon))

    for name, attrs in variables_for(model).items():
        arr = g.create_array(
            name,
            shape=shape,
            chunks=(1, *shape[1:]),
            shards=(SHARD_DAYS, *shape[1:]),
            dtype="float32",
            fill_value=np.nan,
            compressors=ZstdCodec(level=3),
            dimension_names=dims,
        )
        arr.attrs.update({**attrs, "units": "m s-1", "coordinates": "valid_time"})

    def coord(name: str, data: np.ndarray, attrs: dict) -> None:
        arr = g.create_array(name, shape=data.shape, dtype=data.dtype, dimension_names=(name,))
        arr[:] = data
        arr.attrs.update(attrs)

    coord(
        "init_time",
        hours,
        {
            "standard_name": "forecast_reference_time",
            "units": "hours since 1970-01-01 00:00:00",
            "calendar": "proleptic_gregorian",
        },
    )
    coord(
        "step",
        np.asarray(LEAD_STEPS, dtype=np.int32),
        {"standard_name": "forecast_period", "units": "hours"},
    )
    if is_ensemble(model):
        coord(
            "number",
            np.arange(N_MEMBERS, dtype=np.int32),
            {"long_name": "ensemble member (0 = control)"},
        )
    coord("latitude", lat, {"standard_name": "latitude", "units": "degrees_north"})
    coord("longitude", lon, {"standard_name": "longitude", "units": "degrees_east"})
    g.attrs.update(
        {
            "Conventions": "CF-1.10",
            "title": f"10 m wind forecasts, {model}, 00 UTC runs, area subset",
            "source": SOURCES.get(model, "ECMWF open data (CC BY 4.0)"),
            "model": model,
        }
    )
    return g


def day_index(model: str, day: date) -> int:
    i = (day - START[model]).days
    if not 0 <= i <= (CUBE_END - START[model]).days:
        raise ValueError(f"{day} outside the cube for {model}")
    return i


def write_day(g: zarr.Group, model: str, day: date, ds: xr.Dataset) -> None:
    """Write one run into the cube, replacing whatever was there for that day."""
    lat, lon = grid_for(model)
    if not (np.allclose(ds.latitude, lat) and np.allclose(ds.longitude, lon)):
        raise ValueError("forecast grid does not match the cube grid")
    steps = (ds.step.values / np.timedelta64(1, "h")).astype(int).tolist()
    if steps != list(LEAD_STEPS):
        raise ValueError(f"unexpected steps {steps}")
    order = (
        ["step", "number", "latitude", "longitude"]
        if is_ensemble(model)
        else ["step", "latitude", "longitude"]
    )
    i = day_index(model, day)
    for name in variables_for(model):
        g[name][i] = ds[name].transpose(*order).values.astype(np.float32)


def read_cube(model: str, path: Path | None = None) -> xr.Dataset:
    """Open a cube lazily with xarray (CF time decoding)."""
    return xr.open_zarr(path or cube_path(model), consolidated=False, chunks=None)


# ---------------------------------------------------------------- source reads


# GRIB2 products that replace a dynamical.org store whose copy of a run is late.
GRIB_FALLBACK = {
    "aifs": ("aifs",),
    "aifs_ens": ("aifs_ens_cf", "aifs_ens_pf"),
    "ifs_ens": ("ifs_ens",),
}


def _read_grib(
    products: tuple[str, ...], run: datetime, client: httpx.Client
) -> tuple[xr.Dataset, int]:
    """One run from ECMWF open-data GRIB2 byte ranges; ensemble members on 0..50."""
    parts, nbytes = [], 0
    for step in LEAD_STEPS:
        blob = b"".join(
            ecmwf_grib.fetch_messages(ecmwf_grib.grib_url(p, run, step), client=client)[0]
            for p in products
        )
        nbytes += len(blob)
        f = ecmwf_grib.decode(blob)[["u10", "v10"]]
        f = f.drop_vars([c for c in f.coords if c not in ("latitude", "longitude", "number")])
        if "number" in f.dims:
            f = f.reindex(number=np.arange(N_MEMBERS))
        parts.append(f.expand_dims(step=[np.timedelta64(step, "h")]))
    return xr.concat(parts, dim="step"), nbytes


def read_source(
    model: str,
    run: datetime,
    client: httpx.Client,
    metno_client: metno.Client | None = None,
    meps_max_step: int = 48,
    fallback: bool = True,
) -> tuple[xr.Dataset, int, str]:
    """Read one run of a model; returns data, bytes downloaded and source label.

    AIFS and both ensembles come from the dynamical.org Zarr copies. If a run is
    not there (yet), the ECMWF GRIB2 open data is read instead and the source
    label says so.
    """
    if model == "meps":
        from mfv.ingest.meps import read_meps

        assert metno_client is not None
        before = metno_client.bytes
        ds = read_meps(run, metno_client, max_step=meps_max_step)
        return ds, metno_client.bytes - before, "met-norway-thredds-opendap"
    if model == "ifs":
        ds, nbytes = _read_grib(("ifs",), run, client)
        return ds, nbytes, "ecmwf-open-data-grib2-aws"
    try:
        ds = dynamical.read_run(model, run)
        if not np.isfinite(ds["u10"].values).any():
            raise LookupError(f"{model} {run:%Y-%m-%d} is empty in the Zarr copy")
        return ds, dynamical.read_bytes(model, run), "dynamical.org-icechunk"
    except (KeyError, LookupError):
        if not fallback:
            raise
    ds, nbytes = _read_grib(GRIB_FALLBACK[model], run, client)
    return ds, nbytes, "ecmwf-open-data-grib2-aws-fallback"


# ---------------------------------------------------------------- driver


def done_days(model: str) -> set[str]:
    path = log_path(model)
    if not path.exists():
        return set()
    status: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if line.strip():
            rec = json.loads(line)
            status[rec["day"]] = rec["status"]
    return {d for d, s in status.items() if s == "ok"}


def _log(model: str, rec: dict) -> None:
    path = log_path(model)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(rec) + "\n")


def days(start: date, end: date) -> Iterator[date]:
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def ingest(
    model: str,
    start: date,
    end: date,
    force: bool = False,
    retries: int = 3,
    progress: Callable[[dict], None] | None = None,
    meps_max_step: int = 48,
) -> list[dict]:
    """Ingest every day in [start, end]; skips days already done unless force."""
    zarr.config.set({"async.concurrency": 8})
    g = ensure_cube(model)
    skip = set() if force else done_days(model)
    out = []
    with (
        httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True) as client,
        metno.Client() as metno_client,
    ):
        for day in days(max(start, START[model]), end):
            if day.isoformat() in skip:
                continue
            run = datetime(day.year, day.month, day.day)
            t0 = time.time()
            rec = {"model": model, "day": day.isoformat()}
            for attempt in range(retries + 1):
                try:
                    ds, nbytes, source = read_source(
                        model, run, client, metno_client, meps_max_step
                    )
                    write_day(g, model, day, ds)
                    rec |= {"status": "ok", "bytes": nbytes, "source": source}
                    break
                except (KeyError, FileNotFoundError, LookupError) as exc:
                    rec |= {"status": "missing", "bytes": 0, "error": type(exc).__name__}
                    break
                except Exception as exc:
                    if attempt == retries:
                        rec |= {
                            "status": "failed",
                            "bytes": 0,
                            "error": f"{type(exc).__name__}: {exc}"[:300],
                        }
                    else:
                        time.sleep(5 * 2**attempt)
            rec |= {
                "seconds": round(time.time() - t0, 1),
                "logged_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            _log(model, rec)
            out.append(rec)
            if progress:
                progress(rec)
    return out
