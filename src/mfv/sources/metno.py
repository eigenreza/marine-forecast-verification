"""Read MET Norway MEPS forecasts from THREDDS over OPeNDAP (DAP2).

Requests ask only for the array member of a grid variable, so the binary
response is a DDS header, the line "Data:", two big-endian 32-bit counts and
the values as big-endian float32. Requests identify the client with a
descriptive User-Agent, run one at a time per process and back off on errors.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from urllib.parse import quote

import httpx
import numpy as np

from mfv.config import USER_AGENT

THREDDS = "https://thredds.met.no/thredds/dodsC"
ARCHIVE = "meps25epsarchive"
FILL_LIMIT = 1e30


def det_urls(run: datetime, catalogue: str = ARCHIVE) -> list[str]:
    """Candidate OPeNDAP URLs of the MEPS deterministic (control) run, in order of preference.

    The archive holds the surface fields as ``meps_det_sfc_*.ncml`` for the whole
    period, and on some dates also as ``meps_det_2_5km_*.nc``; both carry the
    same 10 m wind values (checked on 2026-11-01).
    """
    base = f"{THREDDS}/{catalogue}/{run:%Y/%m/%d}"
    stamp = f"{run:%Y%m%dT%H}Z"
    return [f"{base}/meps_det_sfc_{stamp}.ncml", f"{base}/meps_det_2_5km_{stamp}.nc"]


def det_url(run: datetime, catalogue: str = ARCHIVE) -> str:
    """Preferred OPeNDAP URL of the MEPS deterministic run."""
    return det_urls(run, catalogue)[0]


def _hyperslab(slices: list[tuple[int, int, int]]) -> str:
    return "".join(f"[{a}:{s}:{b}]" for a, s, b in slices)


def parse_dods_array(blob: bytes) -> np.ndarray:
    """Values of a single array from a DAP2 .dods response (flat float32 or float64)."""
    marker = b"\nData:\n"
    pos = blob.find(marker)
    if pos < 0:
        raise ValueError("not a DAP2 data response")
    dds = blob[:pos].decode("ascii", errors="replace")
    body = blob[pos + len(marker) :]
    n = int(np.frombuffer(body[:4], dtype=">u4")[0])
    if "Float64" in dds:
        dtype = ">f8"
    elif "Float32" in dds:
        dtype = ">f4"
    elif "Int16" in dds or "Int32" in dds:
        dtype = ">i4"
    else:
        raise ValueError("unsupported DAP2 type")
    values = np.frombuffer(body[8 : 8 + n * np.dtype(dtype).itemsize], dtype=dtype)
    if values.size != n:
        raise ValueError("truncated DAP2 response")
    return values.astype(np.float64 if dtype == ">f8" else np.float32)


def dds_shape(dds: str, name: str) -> list[int]:
    """Dimension sizes of an array from a DDS text."""
    m = re.search(rf"\b{name}((?:\[[^\]]+\])+);", dds)
    if not m:
        raise KeyError(name)
    return [int(x) for x in re.findall(r"=\s*(\d+)\]", m.group(1))]


# At most 2 requests to MET Norway at a time from one process (their usage terms ask
# clients to keep the load low).
REQUEST_LIMIT = threading.BoundedSemaphore(2)


class Client:
    """Small OPeNDAP client with retries and backoff."""

    def __init__(self, retries: int = 4, timeout: float = 180.0) -> None:
        self.http = httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout)
        self.retries = retries
        self.bytes = 0

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _get(self, url: str) -> bytes:
        delay = 5.0
        for attempt in range(self.retries + 1):
            try:
                with REQUEST_LIMIT:
                    r = self.http.get(url)
                if r.status_code == 200:
                    self.bytes += len(r.content)
                    return r.content
                if r.status_code in (400, 404):
                    raise FileNotFoundError(f"{r.status_code} {url}")
                r.raise_for_status()
            except (httpx.TransportError, httpx.HTTPStatusError):
                if attempt == self.retries:
                    raise
            time.sleep(delay)
            delay *= 2
        raise RuntimeError("unreachable")

    def dds(self, url: str) -> str:
        return self._get(url + ".dds").decode("ascii", errors="replace")

    def array(self, url: str, var: str, slices: list[tuple[int, int, int]]) -> np.ndarray:
        """Read a hyperslab of a variable; ``slices`` are (start, stride, stop) inclusive."""
        member = f"{var}.{var}" if "." not in var else var
        query = quote(member + _hyperslab(slices), safe=".:,_")
        values = parse_dods_array(self._get(f"{url}.dods?{query}"))
        shape = [(b - a) // s + 1 for a, s, b in slices]
        return values.reshape(shape)

    def coordinate(self, url: str, var: str, slices: list[tuple[int, int, int]]) -> np.ndarray:
        """Read a plain (non-grid) array such as latitude or longitude."""
        query = quote(var + _hyperslab(slices), safe=".:,_")
        values = parse_dods_array(self._get(f"{url}.dods?{query}"))
        return values.reshape([(b - a) // s + 1 for a, s, b in slices])
