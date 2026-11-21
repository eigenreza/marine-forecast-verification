from datetime import datetime

import numpy as np
import pytest

from mfv.verify.leaddays import lead_hours, run_for, runs_for_observation


def test_lead_day_runs_for_an_observation():
    obs = datetime(2026, 11, 19, 6, 30)
    assert run_for(obs, 1) == datetime(2026, 11, 19)
    assert run_for(obs, 2) == datetime(2026, 11, 18)
    assert run_for(obs, 3) == datetime(2026, 11, 17)


def test_lead_hours_fall_in_their_lead_day_window():
    obs = datetime(2026, 11, 19, 6, 30)
    assert lead_hours(obs, 1) == pytest.approx(6.5)
    assert lead_hours(obs, 2) == pytest.approx(30.5)
    assert lead_hours(obs, 3) == pytest.approx(54.5)


def test_midnight_and_last_minute_edges():
    start = datetime(2026, 11, 19, 0, 0)
    end = datetime(2026, 11, 19, 23, 59)
    assert lead_hours(start, 1) == 0
    assert lead_hours(start, 2) == 24
    assert lead_hours(end, 3) == pytest.approx(71 + 59 / 60)
    for k in (1, 2, 3):
        assert 24 * (k - 1) <= lead_hours(end, k) < 24 * k


def test_invalid_lead_day():
    with pytest.raises(ValueError):
        run_for(datetime(2026, 11, 19), 4)


def test_vectorized_runs_for_observations():
    obs = np.array(["2026-11-19T06:30", "2026-11-20T23:00"], dtype="datetime64[ns]")
    runs, hours = runs_for_observation(obs, 2)
    assert runs.tolist() == np.array(["2026-11-18", "2026-11-19"], dtype="datetime64[ns]").tolist()
    np.testing.assert_allclose(hours, [30.5, 47.0])
