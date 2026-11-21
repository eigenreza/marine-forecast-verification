"""Run log: one JSON line per pipeline stage, kept outside Prefect's own database.

Live runs use an ephemeral Prefect server that disappears with the runner, so
the record of what ran, how long it took and what failed is written here and
published with the data (rolling 60 days).
"""

from __future__ import annotations

import json
import time
import traceback
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from mfv.config import data_dir

RETENTION_DAYS = 60


def state_dir() -> Path:
    return data_dir() / "work" / "state"


def log_path() -> Path:
    return state_dir() / "run_log.jsonl"


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_run_id() -> str:
    return uuid.uuid4().hex[:12]


def append(rec: dict, path: Path | None = None) -> None:
    path = path or log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(rec, default=str) + "\n")


def read(path: Path | None = None) -> list[dict]:
    path = path or log_path()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def trim(
    records: list[dict], keep_days: int = RETENTION_DAYS, at: datetime | None = None
) -> list[dict]:
    """Records started within the last ``keep_days`` days."""
    cut = (at or datetime.now(UTC)) - timedelta(days=keep_days)
    out = []
    for r in records:
        t = datetime.strptime(r["started"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        if t >= cut:
            out.append(r)
    return out


@contextmanager
def stage(run_id: str, flow: str, name: str, path: Path | None = None, **info) -> Iterator[dict]:
    """Record one stage: yields a dict the stage fills with counts; logs on exit.

    A failing stage is logged with its error type and message (no traceback in
    the published log) and the exception is raised again.
    """
    rec = {"run_id": run_id, "flow": flow, "stage": name, "started": now(), **info}
    counts: dict = {}
    t0 = time.time()
    try:
        yield counts
        rec["status"] = counts.pop("_status", "ok")
    except BaseException as exc:  # an interrupted run (Ctrl-C, stop) is recorded too
        rec["status"] = "failed" if isinstance(exc, Exception) else "interrupted"
        rec["error"] = f"{type(exc).__name__}: {exc}"[:300]
        rec["where"] = traceback.extract_tb(exc.__traceback__)[-1].name if exc.__traceback__ else ""
        raise
    finally:
        rec["seconds"] = round(time.time() - t0, 1)
        rec["ended"] = now()
        rec["counts"] = counts
        append(rec, path)
