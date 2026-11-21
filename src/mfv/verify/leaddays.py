"""Lead days: which 00 UTC run verifies a satellite observation.

For observations on day D (UTC), lead day 1 is the 00 UTC run of day D
(0 to 24 hours ahead), lead day 2 the run of D - 1 (24 to 48 hours) and lead
day 3 the run of D - 2 (48 to 72 hours).
"""

from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np

LEAD_DAYS = (1, 2, 3)


def _check(lead_day: int) -> None:
    if lead_day not in LEAD_DAYS:
        raise ValueError(f"lead day must be one of {LEAD_DAYS}, got {lead_day}")


def run_for(obs_time: datetime, lead_day: int) -> datetime:
    """00 UTC run that provides lead day ``lead_day`` for an observation time."""
    _check(lead_day)
    day = datetime(obs_time.year, obs_time.month, obs_time.day)
    return day - timedelta(days=lead_day - 1)


def lead_hours(obs_time: datetime, lead_day: int) -> float:
    """Hours from the run time to the observation time."""
    return (obs_time - run_for(obs_time, lead_day)).total_seconds() / 3600.0


def runs_for_observation(obs: np.ndarray, lead_day: int) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized: run times (datetime64[ns]) and lead hours for observation times."""
    _check(lead_day)
    obs = np.asarray(obs, dtype="datetime64[ns]")
    runs = obs.astype("datetime64[D]") - np.timedelta64(lead_day - 1, "D")
    runs = runs.astype("datetime64[ns]")
    hours = (obs - runs) / np.timedelta64(1, "h")
    return runs, hours.astype(float)
