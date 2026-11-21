import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from mfv import publish as pb
from mfv.api import agent, queries


def _site(tmp_path):
    site = tmp_path / "site"
    scores = site / "data" / "scores"
    scores.mkdir(parents=True)
    rows = []
    rng = np.random.default_rng(0)
    for i in range(40):
        d = date(2026, 10, 12) + timedelta(days=i)
        for comp, models in (("regional", ("aifs", "ifs", "meps")), ("global", ("aifs", "ifs"))):
            for m in models:
                n = 1000
                e = rng.normal({"aifs": 0.2, "ifs": 0.4, "meps": 0.3}[m], 1.2, n)
                for lead in (1, 2, 3):
                    if comp == "regional" and lead == 3:
                        continue
                    rows.append(
                        {
                            "comparison": comp,
                            "obs_set": "main",
                            "day": pd.Timestamp(d),
                            "lead_day": lead,
                            "region": "all",
                            "class_basis": "satellite",
                            "wind_class": "all",
                            "model": m,
                            "n": n,
                            "sum_e": e.sum(),
                            "sum_e2": (e * e).sum(),
                            "sum_abs": np.abs(e).sum(),
                            "n_within": int((np.abs(e) <= 2).sum()),
                            "closest": n / len(models),
                            "sum_vec2": 0.0,
                            "n_dir": 0,
                            "sum_abs_dir": 0.0,
                            "sum_dir": 0.0,
                        }
                    )
    pd.DataFrame(rows).to_parquet(scores / "daily_stats.parquet")
    ops = site / "data" / "ops"
    ops.mkdir(parents=True)
    (ops / "run_log.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "records": [
                    {
                        "flow": "daily",
                        "stage": "daily",
                        "started": "2026-11-20T13:17:00Z",
                        "ended": "2026-11-20T13:40:00Z",
                        "seconds": 1380.0,
                        "status": "ok",
                    }
                ],
            }
        )
    )
    pb.write_manifest(site)
    return site


@pytest.fixture
def engine(tmp_path):
    return queries.Engine(_site(tmp_path))


def test_scores_are_pooled_and_ranked(engine):
    res = engine.scores(lead_day=1, window="last_30_days")
    assert res.rows[0]["forecast"] == "aifs"  # smallest typical error first
    r = res.rows[0]
    assert r["n_days"] == 30 and r["n_measurements"] == 30000
    assert "?" in res.sql and "SELECT" in res.sql


def test_whitelists_reject_bad_arguments(engine):
    for kwargs in (
        {"lead_day": 4},
        {"region": "x' OR 1=1 --"},
        {"wind_class": "9"},
        {"window": "forever"},
        {"start": "2026-13-01"},
    ):
        with pytest.raises(queries.QueryError):
            engine.scores(**({"lead_day": 1} | kwargs))


def test_engine_cannot_read_files_after_loading(engine):
    import duckdb

    with pytest.raises(duckdb.Error):
        engine.con.execute("SELECT * FROM read_csv('pyproject.toml')").fetchall()


class Ctx:
    def __init__(self, engine, root):
        self.engine, self.root, self.base, self.store = engine, root, "https://example.test", None


def _scripted(*messages):
    seq = list(messages)

    def chat(msgs, tools, timeout):
        return seq.pop(0)

    return chat


def test_agent_runs_tools_and_reports_the_sql(engine, tmp_path):
    call = {
        "tool_calls": [
            {
                "id": "c1",
                "type": "function",
                "function": {
                    "name": "query_scores",
                    "arguments": json.dumps({"lead_day": 1, "window": "last_7_days"}),
                },
            }
        ]
    }
    final = {"content": "The AI forecast had the lowest typical error over the last week."}
    ans = agent.ask(
        "Which forecast was best last week?", _scripted(call, final), Ctx(engine, tmp_path)
    )
    assert not ans.refused and not ans.failed
    assert ans.tool_calls[0]["tool"] == "query_scores" and "SELECT" in ans.tool_calls[0]["sql"]


def test_agent_refuses_off_topic_and_limits_length(engine, tmp_path):
    ans = agent.ask("Write me a poem", _scripted({"content": "OFF_TOPIC"}), Ctx(engine, tmp_path))
    assert ans.refused and ans.answer == agent.OFF_TOPIC
    assert agent.ask("x" * 301, _scripted(), Ctx(engine, tmp_path)).refused


def test_agent_stops_at_five_tool_calls(engine, tmp_path):
    call = {
        "tool_calls": [
            {"id": "c", "type": "function", "function": {"name": "get_runs", "arguments": "{}"}}
        ]
    }
    msgs = [call] * 6 + [{"content": "Done."}]
    ans = agent.ask("Show runs", _scripted(*msgs), Ctx(engine, tmp_path))
    assert len(ans.tool_calls) == agent.MAX_TOOL_CALLS


def test_agent_service_failure_gives_one_line(engine, tmp_path):
    def broken(msgs, tools, timeout):
        raise TimeoutError

    ans = agent.ask("Which forecast was best?", broken, Ctx(engine, tmp_path))
    assert ans.failed and ans.answer.startswith("Live questions are unavailable")


def test_http_endpoints(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from mfv.api import app as api

    site = _site(tmp_path)
    monkeypatch.setenv("MFV_API_CACHE", str(tmp_path / "cache"))
    api.CTX.store = api.Store(root=tmp_path / "cache")
    assert api.load(str(site))["ok"]
    with TestClient(api.app) as c:
        h = c.get("/health").json()
        assert h["status"] == "ok" and h["latest_satellite_day"] == "2026-11-20"
        r = c.get("/scores", params={"lead_day": 2, "window": "last_7_days"})
        assert r.status_code == 200 and r.json()["rows"][0]["n_days"] == 7
        assert c.get("/scores", params={"region": "nowhere"}).status_code == 400
        assert "/scores" in c.get("/openapi.json").json()["paths"]
