"""The weekly run on a fresh machine: it has no satellite files, only the restored
copy of the published site, and must still find the latest day and extend the
training table."""

import json
from datetime import date, timedelta

import pandas as pd
import pytest

from mfv import flows
from mfv.correct import features as ft
from mfv.ingest.satwind import day_path


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    monkeypatch.setenv("MFV_DATA_DIR", str(tmp_path))
    return tmp_path


def publish_index(root, latest: str) -> None:
    demo = root / "published" / "site" / "data" / "demo"
    demo.mkdir(parents=True)
    (demo / "index.json").write_text(json.dumps({"latest_day": latest}))


def test_latest_day_comes_from_the_restored_site(fresh):
    publish_index(fresh, "2026-12-02")
    assert flows.latest_day(date(2026, 12, 4)) == date(2026, 12, 2)


def test_newer_local_satellite_day_wins(fresh):
    publish_index(fresh, "2026-12-01")
    path = day_path(date(2026, 12, 3))
    path.parent.mkdir(parents=True)
    path.write_bytes(b"")
    assert flows.latest_day(date(2026, 12, 4)) == date(2026, 12, 3)


def test_latest_day_is_before_today(fresh):
    publish_index(fresh, "2026-12-04")
    assert flows.latest_day(date(2026, 12, 4)) == date(2026, 12, 3)


def test_no_data_gives_none(fresh):
    assert flows.latest_day(date(2026, 12, 4)) is None


def test_training_table_update_on_a_fresh_machine(fresh, monkeypatch):
    publish_index(fresh, "2026-12-02")
    table = pd.DataFrame({"day": pd.to_datetime(["2026-11-20"]), "x": [1.0]})
    path = ft.training_path()
    path.parent.mkdir(parents=True)
    table.to_parquet(path, index=False)
    asked = []

    def rows(day, cap=None):
        asked.append(day)
        return pd.DataFrame({"day": [pd.Timestamp(day)], "x": [2.0]})

    monkeypatch.setattr(ft, "day_rows", rows)
    latest = flows.latest_day(date(2026, 12, 4))
    out = flows.update_training_table.fn(latest, "test")
    # Days after the table up to latest minus the provisional days are added.
    assert asked == [date(2026, 11, 21) + timedelta(days=i) for i in range(9)]
    assert out["added_days"] == 9
    assert out["rows"] == 10
