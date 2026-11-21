"""Operations data for the published site: status, run log, alerts.

Everything time-based is rolling: the run log, run times and incidents cover
the last 60 days only.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from mfv.ops import alerts, freshness, runlog

SCHEMA_VERSION = 1
FMT = "%Y-%m-%dT%H:%M:%SZ"


def _t(s: str) -> datetime:
    return datetime.strptime(s, FMT).replace(tzinfo=UTC)


def runs_per_day(records: list[dict], days: int = 30, at: datetime | None = None) -> list[dict]:
    """Total time of each daily run (the "daily" stage record) over the last ``days``."""
    at = at or datetime.now(UTC)
    cut = at - timedelta(days=days)
    out = []
    for r in records:
        if r.get("flow") == "daily" and r.get("stage") == "daily" and _t(r["started"]) >= cut:
            out.append(
                {
                    "started": r["started"],
                    "ended": r["ended"],
                    "seconds": r["seconds"],
                    "status": r["status"],
                }
            )
    return out


def delivery_times(at: datetime | None = None, days: int = 60) -> list[dict]:
    """Hours from forecast run time (or end of the satellite day) to storage by the
    pipeline, for data stored in the last ``days`` days (live runs only)."""
    from mfv.ingest import forecasts as fc

    at = at or datetime.now(UTC)
    cut = at - timedelta(days=days)
    out = []
    for model in ("aifs", "ifs", "aifs_ens", "ifs_ens", "meps"):
        log = fc.log_path(model)
        if not log.exists():
            continue
        for line in log.read_text().splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("status") != "ok" or not r.get("logged_at"):
                continue
            stored = _t(r["logged_at"])
            run = datetime.fromisoformat(r["day"]).replace(tzinfo=UTC)
            hours = (stored - run).total_seconds() / 3600
            # Backfilled runs are not deliveries; a live run is stored within 2 days.
            if stored >= cut and hours <= 48:
                out.append(
                    {
                        "source": model,
                        "data_time": r["day"],
                        "stored": r["logged_at"],
                        "hours": round(hours, 1),
                        "bytes": r.get("bytes", 0),
                    }
                )
    return out


def build(out_dir: Path, quality_records: list[dict], at: datetime | None = None) -> dict:
    """Write status.json, run_log.json and alerts.json into ``out_dir``."""
    at = at or datetime.now(UTC)
    records = runlog.trim(runlog.read(), at=at)
    fresh = freshness.check(at)
    state = alerts.load()
    daily = [r for r in records if r.get("flow") == "daily" and r.get("stage") == "daily"]
    last = daily[-1] if daily else None
    status = {
        "schema_version": SCHEMA_VERSION,
        "last_run": last,
        "sources": freshness.as_dicts(fresh),
        "runs": runs_per_day(records, at=at),
        "open_alerts": state["open"],
        "incidents": state["history"],
        "quality": {
            "checked": len(quality_records),
            "errors": sum(r["level"] == "error" for r in quality_records),
            "warnings": sum(r["level"] == "warning" for r in quality_records),
            "problems": [r for r in quality_records if not r["ok"]][:50],
        },
        "delivery": delivery_times(at),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "status.json").write_text(json.dumps(status, separators=(",", ":")))
    (out_dir / "run_log.json").write_text(
        json.dumps({"schema_version": SCHEMA_VERSION, "records": records}, separators=(",", ":"))
    )
    (out_dir / "alerts.json").write_text(
        json.dumps({"schema_version": SCHEMA_VERSION} | state, separators=(",", ":"))
    )
    return status
