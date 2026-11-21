"""Local copies of the published data the API serves.

The API never reads the published site per request. A refresher copies the
small tables it needs (listed in the manifest, checksums verified) into a local
folder at start and every 30 minutes; queries run on those copies.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

REFRESH_S = 30 * 60
FILES = (
    "data/scores/daily_stats.parquet",
    "data/scores/daily_ensemble.parquet",
    "data/scores/daily_corrected.parquet",
    "data/ops/run_log.json",
    "data/ops/status.json",
    "data/demo/next3/areas.json",
    "data/model/registry.json",
)
PREFIXES = ("data/corrected/", "data/stac/")


def base_url() -> str:
    return os.environ.get(
        "MFV_DATA_URL", "https://eigenreza.github.io/marine-forecast-verification"
    )


def cache_root() -> Path:
    return Path(os.environ.get("MFV_API_CACHE", "data/cache/api"))


@dataclass
class Store:
    root: Path = field(default_factory=cache_root)
    loaded_at: float = 0.0
    manifest: dict = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def path(self, rel: str) -> Path:
        return self.root / rel

    def latest_corrected(self) -> Path | None:
        files = sorted((self.root / "data" / "corrected").glob("*/*/corrected_*.nc"))
        return files[-1] if files else None

    def refresh(self, source: str | None = None) -> dict:
        """Copy the wanted files whose checksum changed; from a URL or a local site folder."""
        source = source or base_url()
        local = not source.startswith("http")

        def read(rel: str) -> bytes | None:
            if local:
                p = Path(source) / rel
                return p.read_bytes() if p.is_file() else None
            r = httpx.get(source.rstrip("/") + "/" + rel, timeout=60, follow_redirects=True)
            return r.content if r.status_code == 200 else None

        raw = read("data/manifest.json")
        if raw is None:
            return {"ok": False, "reason": "manifest unavailable"}
        man = json.loads(raw)
        wanted = [f for f in man["files"] if f["path"] in FILES or f["path"].startswith(PREFIXES)]
        # Only the latest corrected run is needed.
        nc = sorted(
            f["path"] for f in wanted if f["path"].endswith(".nc") and "/corrected/" in f["path"]
        )
        keep_nc = nc[-1:] if nc else []
        wanted = [f for f in wanted if "/corrected/" not in f["path"] or f["path"] in keep_nc]
        copied = 0
        with self.lock:
            for f in wanted:
                dst = self.path(f["path"])
                if dst.exists() and _sha(dst) == f["sha256"]:
                    continue
                blob = read(f["path"])
                if blob is None or hashlib.sha256(blob).hexdigest() != f["sha256"]:
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                tmp = dst.with_suffix(dst.suffix + ".tmp")
                tmp.write_bytes(blob)
                tmp.replace(dst)
                copied += 1
            self.manifest = man
            self.loaded_at = time.time()
        return {"ok": True, "copied": copied, "files": len(wanted)}


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()
