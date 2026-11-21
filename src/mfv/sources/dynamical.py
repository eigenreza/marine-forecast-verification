"""Read ECMWF forecasts from the dynamical.org Icechunk Zarr stores.

The stores are public on AWS S3 (us-west-2) and opened anonymously. Only the
area and the lead times that are needed are read.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from functools import cache

import icechunk
import numpy as np
import xarray as xr

from mfv.config import AREA, LEAD_STEPS, Area


@dataclass(frozen=True)
class Store:
    bucket: str
    prefix: str
    region: str = "us-west-2"


STORES = {
    "aifs": Store("dynamical-ecmwf-aifs-single", "ecmwf-aifs-single-forecast/v0.1.0.icechunk/"),
    "aifs_ens": Store("dynamical-ecmwf-aifs-ens", "ecmwf-aifs-ens-forecast/v0.1.0.icechunk/"),
    "ifs_ens": Store(
        "dynamical-ecmwf-ifs-ens",
        "ecmwf-ifs-ens-forecast-15-day-0-25-degree/v0.1.0.icechunk/",
    ),
}

VARS = ("wind_u_10m", "wind_v_10m")


@cache
def open_store(model: str) -> xr.Dataset:
    """Open the latest committed snapshot of a store (lazy, no data read)."""
    s = STORES[model]
    storage = icechunk.s3_storage(bucket=s.bucket, prefix=s.prefix, region=s.region, anonymous=True)
    repo = icechunk.Repository.open(storage)
    session = repo.readonly_session("main")
    return xr.open_zarr(session.store, chunks=None, consolidated=False)


def available_inits(model: str) -> np.ndarray:
    """00 UTC init times present in the store."""
    it = open_store(model).init_time.values
    return it[(it.astype("datetime64[h]").astype(np.int64) % 24) == 0]


def read_run(
    model: str,
    run: datetime,
    steps: tuple[int, ...] = LEAD_STEPS,
    area: Area = AREA,
) -> xr.Dataset:
    """10 m wind for one run, the given lead hours and the area, loaded into memory.

    Returns variables u10 and v10 with dims (step, [number,] latitude, longitude).
    """
    ds = open_store(model)
    sub = ds[list(VARS)].sel(
        init_time=np.datetime64(run.replace(tzinfo=None), "ns"),
        lead_time=[np.timedelta64(h, "h") for h in steps],
        latitude=slice(area.lat_max, area.lat_min),
        longitude=slice(area.lon_min, area.lon_max),
    )
    sub = sub.load()
    sub = sub.rename({"wind_u_10m": "u10", "wind_v_10m": "v10", "lead_time": "step"})
    if "ensemble_member" in sub.dims:
        sub = sub.rename({"ensemble_member": "number"})
    return sub


@cache
def _session_store(model: str):
    s = STORES[model]
    storage = icechunk.s3_storage(bucket=s.bucket, prefix=s.prefix, region=s.region, anonymous=True)
    return icechunk.Repository.open(storage).readonly_session("main").store


def read_bytes(model: str, run: datetime, area: Area = AREA) -> int:
    """Exact compressed bytes that reading one run over the area fetches (both variables).

    The stores are sharded; each shard ends with an index of (offset, nbytes)
    pairs for its inner chunks (plus a 4-byte checksum). Summing nbytes of the
    inner chunks that intersect the area gives the bytes read.
    """
    import asyncio

    from zarr.abc.store import SuffixByteRequest
    from zarr.core.buffer import default_buffer_prototype

    ds = open_store(model)
    store = _session_store(model)
    total = 0
    it = int(np.where(ds.init_time.values == np.datetime64(run.replace(tzinfo=None), "ns"))[0][0])
    lat_idx = np.where((ds.latitude.values >= area.lat_min) & (ds.latitude.values <= area.lat_max))[
        0
    ]
    lon_idx = np.where(
        (ds.longitude.values >= area.lon_min) & (ds.longitude.values <= area.lon_max)
    )[0]

    async def one(var: str) -> int:
        enc = ds[var].encoding
        dims = ds[var].dims
        cs = dict(zip(dims, enc["chunks"], strict=True))
        sh = dict(zip(dims, enc["shards"], strict=True))
        per = {d: sh[d] // cs[d] for d in dims}
        n_inner = int(np.prod(list(per.values())))
        wanted = {(a // cs["latitude"], b // cs["longitude"]) for a in lat_idx for b in lon_idx}
        by_shard: dict[tuple[int, int], list[tuple[int, int]]] = {}
        for ca, cb in wanted:
            key = (ca // per["latitude"], cb // per["longitude"])
            by_shard.setdefault(key, []).append((ca, cb))
        n = 0
        for (sa, sb), inner in by_shard.items():
            idx = {"init_time": it // sh["init_time"], "latitude": sa, "longitude": sb}
            key = f"{var}/c/" + "/".join(str(idx.get(d, 0)) for d in dims)
            buf = await store.get(
                key, default_buffer_prototype(), byte_range=SuffixByteRequest(n_inner * 16 + 4)
            )
            table = np.frombuffer(buf.to_bytes()[:-4], dtype="<u8").reshape(-1, 2)
            for ca, cb in inner:
                loc = {d: 0 for d in dims}
                loc["init_time"] = it % sh["init_time"]
                loc["latitude"] = ca - sa * per["latitude"]
                loc["longitude"] = cb - sb * per["longitude"]
                flat = np.ravel_multi_index([loc[d] for d in dims], [per[d] for d in dims])
                nb = int(table[flat, 1])
                n += 0 if nb == 2**64 - 1 else nb  # empty chunk marker
        return n

    async def both() -> int:
        return sum([await one(v) for v in VARS])

    total = asyncio.run(both())
    return total
