"""Freshness per source: the time of the newest data received and its limit.

The status word is computed in the visitor's browser against the current time
(age of the newest data over the limit means stale), so a stopped pipeline
shows as stale even though the published file itself never changes. The
pipeline computes the same status at run time for alerts.

Limits come from each source's availability pattern and the daily run at
13:17 UTC: the newest data is about 13 hours old right after a run and about
37 hours old just before the next one, so 39 hours flags a day that a run
should have brought within about 2 hours after that run.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from mfv.config import data_dir

LIMIT_HOURS = 39


@dataclass(frozen=True)
class Source:
    key: str
    label: str
    why: str


SOURCES = (
    Source(
        "satwind",
        "Satellite winds (Metop-B and Metop-C ASCAT)",
        "The product adds a satellite day around midday UTC on the following day, so the "
        "day before must be there by the daily run.",
    ),
    Source(
        "aifs",
        "AI forecast (ECMWF AIFS Single)",
        "ECMWF publishes the 00 UTC run within about 6 hours, well before the daily run.",
    ),
    Source(
        "ifs",
        "Physics forecast (ECMWF IFS)",
        "ECMWF publishes the 00 UTC run within about 7 hours, well before the daily run.",
    ),
    Source(
        "aifs_ens",
        "AI ensemble (ECMWF AIFS ENS)",
        "The 00 UTC ensemble is complete within about 8 hours; a late Zarr copy is replaced by "
        "the GRIB2 open data.",
    ),
    Source(
        "ifs_ens",
        "Physics ensemble (ECMWF IFS ENS)",
        "The 00 UTC ensemble is complete within about 8 hours; a late Zarr copy is replaced by "
        "the GRIB2 open data.",
    ),
    Source(
        "meps",
        "Regional forecast (MET Norway MEPS)",
        "MET Norway publishes the 00 UTC run within about 3 hours.",
    ),
)


@dataclass
class Freshness:
    key: str
    label: str
    newest: str | None  # ISO UTC time the newest data refers to (end of satellite day, run time)
    received: str | None  # ISO UTC time the pipeline stored it
    limit_hours: int
    why: str
    status: str  # at run time: fresh, stale or missing


def _latest_ok(log: Path) -> dict | None:
    if not log.exists():
        return None
    best = None
    for line in log.read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("status") == "ok" and (best is None or r["day"] >= best["day"]):
            best = r
    return best


def _latest_satwind_day() -> date | None:
    from mfv.ingest.satwind import day_path

    root = data_dir() / "work" / "satwind"
    days = sorted(p.stem for p in root.glob("*/*.parquet"))
    for s in reversed(days):
        d = date(int(s[:4]), int(s[4:6]), int(s[6:]))
        if day_path(d).stat().st_size > 0:
            return d
    return None


def status_at(newest: datetime | None, at: datetime, limit_hours: int = LIMIT_HOURS) -> str:
    if newest is None:
        return "missing"
    return "fresh" if at - newest <= timedelta(hours=limit_hours) else "stale"


def check(at: datetime | None = None) -> list[Freshness]:
    from mfv.ingest import forecasts as fc

    at = at or datetime.now(UTC)
    out = []
    for s in SOURCES:
        newest = received = None
        if s.key == "satwind":
            d = _latest_satwind_day()
            if d is not None:
                newest = datetime(d.year, d.month, d.day, tzinfo=UTC) + timedelta(days=1)
                from mfv.ingest.satwind import day_path

                received = datetime.fromtimestamp(day_path(d).stat().st_mtime, UTC)
        else:
            r = _latest_ok(fc.log_path(s.key))
            if r is not None:
                newest = datetime.fromisoformat(r["day"]).replace(tzinfo=UTC)
                if r.get("logged_at"):
                    received = datetime.strptime(r["logged_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
                        tzinfo=UTC
                    )
        out.append(
            Freshness(
                key=s.key,
                label=s.label,
                newest=newest.strftime("%Y-%m-%dT%H:%M:%SZ") if newest else None,
                received=received.strftime("%Y-%m-%dT%H:%M:%SZ") if received else None,
                limit_hours=LIMIT_HOURS,
                why=s.why,
                status=status_at(newest, at),
            )
        )
    return out


def as_dicts(items: list[Freshness]) -> list[dict]:
    return [asdict(i) for i in items]
