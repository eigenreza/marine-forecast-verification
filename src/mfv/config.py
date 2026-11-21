"""Project-wide constants: area, models, lead days, wind classes, paths."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

USER_AGENT = (
    "marine-forecast-verification/0.1 (+https://github.com/eigenreza/marine-forecast-verification)"
)


@dataclass(frozen=True)
class Area:
    """Latitude and longitude bounds in degrees (inclusive)."""

    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float

    def contains(self, lat: float, lon: float) -> bool:
        return self.lat_min <= lat <= self.lat_max and self.lon_min <= lon <= self.lon_max


# Seas off Norway covered by MEPS and the scatterometers.
AREA = Area(lat_min=56.0, lat_max=71.0, lon_min=0.0, lon_max=20.0)

# Forecast lead steps used for every model (hours from the 00 UTC run).
STEP_HOURS = 6
MAX_LEAD_HOURS = 72
LEAD_STEPS = tuple(range(0, MAX_LEAD_HOURS + 1, STEP_HOURS))

# Forecast products, keyed by short id.
MODELS = {
    "aifs": "AI forecast (ECMWF AIFS Single)",
    "ifs": "Physics forecast (ECMWF IFS high resolution)",
    "meps": "Regional forecast (MET Norway MEPS)",
    "aifs_ens": "AI ensemble (ECMWF AIFS ENS)",
    "ifs_ens": "Physics ensemble (ECMWF IFS ENS)",
    "corrected": "Corrected forecast",
}

# Wind-speed classes in m/s, by satellite value: [lower, upper).
WIND_CLASSES = ((0.0, 5.0), (5.0, 10.0), (10.0, 15.0), (15.0, 20.0), (20.0, float("inf")))


def data_dir() -> Path:
    """Root of local data (raw, work, cache, published)."""
    return Path(os.environ.get("MFV_DATA_DIR", Path.cwd() / "data")).resolve()


def cache_dir() -> Path:
    path = data_dir() / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path
