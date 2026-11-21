from datetime import UTC, datetime, timedelta

from mfv.ops import alerts, freshness, runlog


def test_alert_opens_persists_and_clears_into_history():
    t0 = datetime(2026, 11, 1, 13, 30, tzinfo=UTC)
    f = alerts.Finding("stale:aifs", "AI forecast late", "continued")
    s = alerts.update({"open": [], "history": []}, [f], t0)
    assert [a["key"] for a in s["open"]] == ["stale:aifs"]
    s = alerts.update(s, [f], t0 + timedelta(days=1))
    assert s["open"][0]["opened"] == "2026-11-01T13:30:00Z"  # same alert, not a new one
    s = alerts.update(s, [], t0 + timedelta(days=2))
    assert s["open"] == [] and s["history"][0]["cleared"] == "2026-11-03T13:30:00Z"
    s = alerts.update(s, [], t0 + timedelta(days=70))
    assert s["history"] == []  # incidents kept 60 days


def test_freshness_limit_flags_a_missed_run():
    run = datetime(2026, 11, 20, tzinfo=UTC)
    assert freshness.status_at(run, run + timedelta(hours=13, minutes=40)) == "fresh"
    assert freshness.status_at(run, run + timedelta(hours=37, minutes=17)) == "fresh"
    # The next daily run (13:17 the following day) should have brought a newer run.
    assert freshness.status_at(run, run + timedelta(hours=39, minutes=30)) == "stale"
    assert freshness.status_at(None, run) == "missing"


def test_run_log_stage_records_failure_and_trims(tmp_path):
    p = tmp_path / "log.jsonl"
    with runlog.stage("r1", "daily", "ingest_aifs", path=p) as c:
        c["ok"] = 3
    try:
        with runlog.stage("r1", "daily", "collocate", path=p):
            raise ValueError("boom")
    except ValueError:
        pass
    recs = runlog.read(p)
    assert [r["status"] for r in recs] == ["ok", "failed"]
    assert recs[0]["counts"] == {"ok": 3} and recs[1]["error"] == "ValueError: boom"
    late = datetime.strptime(recs[0]["started"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert runlog.trim(recs, at=late + timedelta(days=61)) == []


def test_daily_run_catches_up_after_missed_days(monkeypatch):
    from datetime import date

    from mfv import flows

    monkeypatch.setattr(flows, "_latest_satellite_day", lambda end, start: date(2026, 11, 10))
    assert flows.catch_up_start(date(2026, 11, 20), date(2025, 2, 26)) == date(2026, 11, 11)
    monkeypatch.setattr(flows, "_latest_satellite_day", lambda end, start: date(2026, 11, 19))
    assert flows.catch_up_start(date(2026, 11, 20), date(2025, 2, 26)) == date(2026, 11, 18)
