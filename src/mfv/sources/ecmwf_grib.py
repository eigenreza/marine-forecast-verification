"""Read ECMWF open-data GRIB2 fields with HTTP byte ranges.

Each GRIB2 file on the open-data server and its AWS mirror has a JSON-lines
``.index`` file giving the byte offset and length of every message. Only the
messages that are needed (10 m wind components) are downloaded, then decoded
with ecCodes through cfgrib and cut to the area.
"""

from __future__ import annotations

import json
import random
import tempfile
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx
import xarray as xr

from mfv.config import AREA, USER_AGENT, Area

AWS_BASE = "https://ecmwf-forecasts.s3.eu-central-1.amazonaws.com"
ECMWF_BASE = "https://data.ecmwf.int/forecasts"

# (model directory, stream, type) for each product.
PRODUCTS = {
    "ifs": ("ifs", "oper", "fc"),
    "aifs": ("aifs-single", "oper", "fc"),
    "ifs_ens": ("ifs", "enfo", "ef"),
    "aifs_ens_cf": ("aifs-ens", "enfo", "cf"),
    "aifs_ens_pf": ("aifs-ens", "enfo", "pf"),
}


# At most 4 range requests to ECMWF data at a time from one process.
RANGE_LIMIT = threading.BoundedSemaphore(4)
# Status codes that mean "slow down": wait longer before the next attempt.
THROTTLED = {429, 503}


@dataclass(frozen=True)
class IndexEntry:
    param: str
    offset: int
    length: int
    number: int | None
    step: str


def grib_url(product: str, run: datetime, step: int, base: str = AWS_BASE) -> str:
    """URL of the GRIB2 file for a product, run time and step in hours."""
    model_dir, stream, typ = PRODUCTS[product]
    day = run.strftime("%Y%m%d")
    hh = run.strftime("%H")
    stamp = run.strftime("%Y%m%d%H0000")
    return f"{base}/{day}/{hh}z/{model_dir}/0p25/{stream}/{stamp}-{step}h-{stream}-{typ}.grib2"


def index_url(grib: str) -> str:
    return grib[: -len(".grib2")] + ".index"


def parse_index(text: str) -> list[IndexEntry]:
    entries = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        rec = json.loads(line)
        number = rec.get("number")
        entries.append(
            IndexEntry(
                param=rec["param"],
                offset=int(rec["_offset"]),
                length=int(rec["_length"]),
                number=int(number) if number is not None else None,
                step=str(rec.get("step", "")),
            )
        )
    return entries


def select_entries(entries: Iterable[IndexEntry], params: Iterable[str]) -> list[IndexEntry]:
    wanted = set(params)
    return sorted((e for e in entries if e.param in wanted), key=lambda e: e.offset)


def merge_ranges(entries: list[IndexEntry], gap: int = 0) -> list[tuple[int, int]]:
    """Merge adjacent byte ranges (inclusive end) so fewer requests are made."""
    ranges: list[tuple[int, int]] = []
    for e in sorted(entries, key=lambda e: e.offset):
        start, end = e.offset, e.offset + e.length - 1
        if ranges and start <= ranges[-1][1] + 1 + gap:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
        else:
            ranges.append((start, end))
    return ranges


def _get(client: httpx.Client, url: str, headers: dict | None = None, retries: int = 6) -> bytes:
    """GET with exponential backoff and jitter; throttling responses wait at least 15 s."""
    delay = 2.0
    for attempt in range(retries + 1):
        wait = delay
        try:
            with RANGE_LIMIT:
                r = client.get(url, headers=headers, timeout=120)
            if r.status_code in (200, 206):
                return r.content
            if r.status_code == 404:
                raise FileNotFoundError(url)
            if r.status_code in THROTTLED:
                wait = max(delay, 15.0)
            r.raise_for_status()
        except (httpx.TransportError, httpx.HTTPStatusError):
            if attempt == retries:
                raise
        time.sleep(wait * (1 + random.random() / 2))
        delay *= 2
    raise RuntimeError("unreachable")


def fetch_messages(
    url: str,
    params: Iterable[str] = ("10u", "10v"),
    client: httpx.Client | None = None,
    numbers: Iterable[int] | None = None,
) -> tuple[bytes, list[IndexEntry]]:
    """Download only the GRIB2 messages for the given parameters (and ensemble members)."""
    own = client is None
    client = client or httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    try:
        entries = select_entries(parse_index(_get(client, index_url(url)).decode()), params)
        if numbers is not None:
            keep = set(numbers)
            entries = [e for e in entries if (e.number or 0) in keep]
        if not entries:
            raise LookupError(f"no {list(params)} messages in {url}")
        chunks = [
            _get(client, url, headers={"Range": f"bytes={a}-{b}"}) for a, b in merge_ranges(entries)
        ]
        return b"".join(chunks), entries
    finally:
        if own:
            client.close()


def decode(blob: bytes, area: Area = AREA) -> xr.Dataset:
    """Decode GRIB2 bytes to an area subset with variables u10, v10.

    Longitudes are returned in -180..180 and latitudes descending, matching the
    dynamical.org stores.
    """
    import cfgrib

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        path = Path(tmp) / "msg.grib2"
        path.write_bytes(blob)
        # A file can mix control (cf) and perturbed (pf) members; cfgrib opens
        # each type as its own dataset, which are joined along "number".
        parts = []
        for raw in cfgrib.open_datasets(str(path), backend_kwargs={"indexpath": ""}):
            with raw:
                parts.append(raw.load())
        if len(parts) == 1:
            ds = parts[0]
        else:
            parts = [p.expand_dims("number") if "number" not in p.dims else p for p in parts]
            ds = xr.concat(parts, dim="number", combine_attrs="drop_conflicts").sortby("number")
        if float(ds.longitude.max()) > 180:
            ds = ds.assign_coords(longitude=((ds.longitude + 180) % 360) - 180).sortby("longitude")
        ds = ds.sortby("latitude", ascending=False)
        ds = ds.sel(
            latitude=slice(area.lat_max, area.lat_min),
            longitude=slice(area.lon_min, area.lon_max),
        )
    return ds


def packing_precision(blob: bytes) -> dict[str, tuple[float, str]]:
    """Quantization step (2**E / 10**D) and packing type of each message, by name:member."""
    import eccodes

    out: dict[str, tuple[float, str]] = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        path = Path(tmp) / "msg.grib2"
        path.write_bytes(blob)
        with open(path, "rb") as f:
            while (gid := eccodes.codes_grib_new_from_file(f)) is not None:
                try:
                    name = eccodes.codes_get(gid, "shortName")
                    num = (
                        eccodes.codes_get(gid, "number")
                        if eccodes.codes_is_defined(gid, "number")
                        else 0
                    )
                    e = eccodes.codes_get(gid, "binaryScaleFactor")
                    d = eccodes.codes_get(gid, "decimalScaleFactor")
                    packing = eccodes.codes_get(gid, "packingType")
                    bits = eccodes.codes_get(gid, "bitsPerValue")
                    out[f"{name}:{num}"] = (float(2.0**e / 10.0**d), f"{packing}/{bits}bit")
                finally:
                    eccodes.codes_release(gid)
    return out


def read_field(
    product: str,
    run: datetime,
    step: int,
    area: Area = AREA,
    base: str = AWS_BASE,
    client: httpx.Client | None = None,
) -> xr.Dataset:
    """Fetch and decode 10 m wind for one product, run and step."""
    blob, _ = fetch_messages(grib_url(product, run, step, base), client=client)
    ds = decode(blob, area)
    return ds.assign_attrs(source_url=grib_url(product, run, step, base), bytes_read=len(blob))


__all__ = [
    "AWS_BASE",
    "ECMWF_BASE",
    "PRODUCTS",
    "IndexEntry",
    "decode",
    "fetch_messages",
    "grib_url",
    "index_url",
    "merge_ranges",
    "packing_precision",
    "parse_index",
    "read_field",
    "select_entries",
]
