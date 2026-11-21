"""Inputs of the correction model and the training table.

Every input is known at forecast time: the raw forecasts (speed and
components), ensemble mean and spread, lead hours, region, position, time of
day and day of year (both cyclic) and distance to the coast. The regional
forecast is missing on lead day 3 and stays missing (gradient boosting handles
missing values; nothing is filled in from later data).
"""

from __future__ import annotations

import hashlib
from datetime import date

import numpy as np
import pandas as pd

from mfv.config import data_dir
from mfv.ingest.satwind import EXCLUDE_MASK
from mfv.pipeline.collocate import out_path as collocated_path

REGION_CODES = {"north_sea": 0, "norwegian_sea": 1, "skagerrak": 2, "coastal_waters": 3}
MODEL_CHANGE = date(2026, 5, 12)
NUMERIC = [
    "aifs_speed",
    "ifs_speed",
    "meps_speed",
    "aifs_u",
    "aifs_v",
    "ifs_u",
    "ifs_v",
    "meps_u",
    "meps_v",
    "aifs_ens_mean",
    "aifs_ens_spread",
    "ifs_ens_mean",
    "ifs_ens_spread",
    "lead_hours",
    "lat",
    "lon",
    "hour_sin",
    "hour_cos",
    "doy_sin",
    "doy_cos",
    "dist_coast_km",
]
CATEGORICAL = ["region_code"]
FEATURES = NUMERIC + CATEGORICAL
SOURCE_COLUMNS = [
    "cell_id",
    "lat",
    "lon",
    "obs_time",
    "lead_day",
    "lead_hours",
    "region",
    "main_set",
    "flags",
    "coastal_cell",
    "dist_coast_km",
    "speed",
    "aifs_speed",
    "aifs_u",
    "aifs_v",
    "ifs_speed",
    "ifs_u",
    "ifs_v",
    "meps_speed",
    "meps_u",
    "meps_v",
    "aifs_ens_mean",
    "aifs_ens_var",
    "aifs_ens_crps",
    "ifs_ens_mean",
    "ifs_ens_var",
    "ifs_ens_crps",
]


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    """Derived inputs from collocated (or gridded) rows; returns a new frame."""
    out = df.copy()
    t = pd.to_datetime(out["obs_time"], utc=True)
    hour = t.dt.hour + t.dt.minute / 60.0
    doy = t.dt.dayofyear.astype(float)
    out["hour_sin"] = np.sin(2 * np.pi * hour / 24)
    out["hour_cos"] = np.cos(2 * np.pi * hour / 24)
    out["doy_sin"] = np.sin(2 * np.pi * doy / 365.25)
    out["doy_cos"] = np.cos(2 * np.pi * doy / 365.25)
    for m in ("aifs_ens", "ifs_ens"):
        out[f"{m}_spread"] = np.sqrt(out[f"{m}_var"].astype(float))
    out["region_code"] = out["region"].map(REGION_CODES).astype("float")
    for c in NUMERIC:
        out[c] = out[c].astype(np.float32)
    return out


def main_rows(df: pd.DataFrame) -> pd.DataFrame:
    """The scored rows: main set without exclusion flag, not coastal, in a region,
    with both global forecasts present."""
    keep = (
        df["main_set"]
        & ((df["flags"] & EXCLUDE_MASK) == 0)
        & ~df["coastal_cell"]
        & (df["region"] != "none")
        & df["aifs_speed"].notna()
        & df["ifs_speed"].notna()
    )
    return df[keep]


def _seed(day: date, lead: int) -> int:
    return int(hashlib.sha256(f"train|{day}|{lead}".encode()).hexdigest()[:8], 16)


def day_rows(day: date, cap: int | None = None) -> pd.DataFrame:
    """Scored rows of one satellite day with inputs, optionally capped per lead day
    by a seeded random sample."""
    path = collocated_path(day)
    if not path.exists():
        # A fresh runner has only the days it just processed; the published
        # collocations (scored rows, every model input kept) cover 90 days.
        path = (
            data_dir()
            / "published"
            / "site"
            / "data"
            / "collocated"
            / f"{day:%Y}"
            / f"{day:%Y%m%d}.parquet"
        )
        if not path.exists():
            return pd.DataFrame()
    df = main_rows(pd.read_parquet(path, columns=SOURCE_COLUMNS))
    if cap is not None:
        parts = []
        for k, g in df.groupby("lead_day"):
            if len(g) > cap:
                g = g.sample(cap, random_state=_seed(day, int(k)))
            parts.append(g)
        df = pd.concat(parts) if parts else df.iloc[:0]
    df = add_features(df)
    df["day"] = pd.Timestamp(day)
    return df.reset_index(drop=True)


def training_path() -> object:
    return data_dir() / "work" / "training" / "rows.parquet"


def build_table(days: list[date], cap: int = 1500, workers: int = 4) -> pd.DataFrame:
    """The training table over the given days (seeded sample per day and lead day)."""
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(max_workers=workers) as pool:
        parts = list(pool.map(day_rows, days, [cap] * len(days)))
    parts = [p for p in parts if len(p)]
    table = pd.concat(parts, ignore_index=True)
    path = training_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    table.to_parquet(path, index=False, compression="zstd")
    return table
