"""Alerts and incidents.

Each run turns its findings (stale sources, failed quality checks, failed
stages, a refused publish) into alerts with a stable key. A new key opens an
alert; a key that is no longer found clears it, and the cleared alert becomes
an incident in the history (kept 60 days). The state is a JSON file published
with the data, so alerts survive the ephemeral runner.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from mfv.ops.runlog import RETENTION_DAYS, state_dir

FMT = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Finding:
    key: str  # stable identity, for example "stale:aifs"
    message: str  # what happened, in plain words
    action: str  # what the pipeline did about it


def path() -> Path:
    return state_dir() / "alerts.json"


def load(p: Path | None = None) -> dict:
    p = p or path()
    if not p.exists():
        return {"open": [], "history": []}
    return json.loads(p.read_text())


def save(state: dict, p: Path | None = None) -> None:
    p = p or path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=1))


def update(state: dict, findings: list[Finding], at: datetime | None = None) -> dict:
    """Open alerts for new findings, clear the ones no longer found, trim history."""
    at = at or datetime.now(UTC)
    now = at.strftime(FMT)
    found = {f.key: f for f in findings}
    still_open, cleared = [], []
    for a in state.get("open", []):
        if a["key"] in found:
            f = found.pop(a["key"])
            a["message"], a["action"], a["last_seen"] = f.message, f.action, now
            still_open.append(a)
        else:
            cleared.append(a | {"cleared": now})
    for f in found.values():
        still_open.append(
            {
                "key": f.key,
                "message": f.message,
                "action": f.action,
                "opened": now,
                "last_seen": now,
            }
        )
    cut = at - timedelta(days=RETENTION_DAYS)
    history = [
        h
        for h in state.get("history", []) + cleared
        if datetime.strptime(h["cleared"], FMT).replace(tzinfo=UTC) >= cut
    ]
    return {"open": still_open, "history": history}


def from_freshness(items) -> list[Finding]:
    out = []
    for f in items:
        if f.status != "fresh":
            out.append(
                Finding(
                    f"stale:{f.key}",
                    f"{f.label}: no new data within {f.limit_hours} hours "
                    f"(newest {f.newest or 'none'}).",
                    "Scores for the affected days wait for the data; the run continued "
                    "with the other sources.",
                )
            )
    return out


def from_quality(records: list[dict]) -> list[Finding]:
    out = []
    for r in records:
        if r["level"] == "error":
            out.append(
                Finding(
                    f"quality:{r['product']}:{r['check']}",
                    f"Quality check {r['check']} failed for {r['product']} {r['key']}: "
                    f"{r['detail']}".rstrip(": "),
                    "Shown on the Operations page; the run raised an alert.",
                )
            )
    return out


def from_stages(records: list[dict]) -> list[Finding]:
    return [
        Finding(
            f"stage:{r['stage']}",
            f"Stage {r['stage']} failed: {r.get('error', '')}",
            "Retried; the outputs of the previous successful run stay published.",
        )
        for r in records
        if r.get("status") == "failed"
    ]


def add(state: dict, finding: Finding, at: datetime | None = None) -> dict:
    """Open (or refresh) one alert without clearing the others."""
    now = (at or datetime.now(UTC)).strftime(FMT)
    for a in state.get("open", []):
        if a["key"] == finding.key:
            a["message"], a["action"], a["last_seen"] = finding.message, finding.action, now
            return state
    state.setdefault("open", []).append(
        {
            "key": finding.key,
            "message": finding.message,
            "action": finding.action,
            "opened": now,
            "last_seen": now,
        }
    )
    return state
