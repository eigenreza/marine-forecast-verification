"""Apply the champion to collocated rows of out-of-sample days.

Adds to each collocated file of a day after the champion's calibration window:
the median (``corrected_speed``), the 7 calibrated quantiles, the per-row CRPS
from the quantiles, the stated spread and the model version. Days the model
learned from (training or calibration) carry no corrected values anywhere: any
such columns are removed from those files.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from mfv.correct import metrics as mt
from mfv.correct.features import add_features
from mfv.correct.model import CorrectionModel
from mfv.pipeline.collocate import out_path as collocated_path

QCOLS = [f"corrected_q{round(lv * 1000):03d}" for lv in mt.LEVELS]
COLUMNS = ["corrected_speed", *QCOLS, "corrected_crps", "corrected_sd", "corrected_model"]


def current_version(path) -> str | None:
    schema = pq.read_schema(path)
    if "corrected_model" not in schema.names:
        return None
    col = pq.read_table(path, columns=["corrected_model"]).column(0)
    vals = {v for v in col.to_pylist() if v}
    return vals.pop() if len(vals) == 1 else ("mixed" if vals else "")


def _write(df: pd.DataFrame, path) -> None:
    import geopandas as gpd

    tmp = path.with_suffix(".tmp")
    gpd.GeoDataFrame(df, geometry="geometry", crs="EPSG:4326").to_parquet(tmp, index=False)
    tmp.replace(path)


def apply_day(day: date, model: CorrectionModel | None) -> str:
    """Bring one collocated day in line with the champion; returns what was done."""
    import geopandas as gpd

    path = collocated_path(day)
    if not path.exists():
        return "missing"
    out_of_sample = model is not None and day > date.fromisoformat(model.calib_end)
    have = current_version(path)
    if not out_of_sample:
        if have is None:
            return "in-sample"
        df = gpd.read_parquet(path)
        _write(df.drop(columns=[c for c in COLUMNS if c in df.columns]), path)
        return "removed"
    if have == model.version:
        return "current"
    df = gpd.read_parquet(path)
    df = df.drop(columns=[c for c in COLUMNS if c in df.columns])
    ok = (df["aifs_speed"].notna() & df["ifs_speed"].notna()).to_numpy()
    q = np.full((len(df), len(mt.LEVELS)), np.nan, np.float32)
    if ok.any():
        feats = add_features(df[ok])
        if "after_change" in model.features:
            feats["after_change"] = np.float32(1.0)
        q[ok] = model.predict(feats)
    y = df["speed"].to_numpy(float)
    df["corrected_speed"] = q[:, mt.MEDIAN]
    for i, c in enumerate(QCOLS):
        df[c] = q[:, i]
    crps = np.full(len(df), np.nan, np.float32)
    sd = np.full(len(df), np.nan, np.float32)
    if ok.any():
        crps[ok] = mt.crps_quantiles(q[ok].astype(float), y[ok])
        sd[ok] = mt.stated_spread(q[ok])
    df["corrected_crps"] = crps
    df["corrected_sd"] = sd
    df["corrected_model"] = np.where(ok, model.version, None)
    _write(df, path)
    return "applied"


def apply_days(days: list[date], model: CorrectionModel | None) -> dict[str, int]:
    counts: dict[str, int] = {}
    for d in days:
        r = apply_day(d, model)
        counts[r] = counts.get(r, 0) + 1
    return counts
