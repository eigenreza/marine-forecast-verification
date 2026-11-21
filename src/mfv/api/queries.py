"""Fixed, parameterized queries over whitelisted views (used by the API and the agent).

The score tables are loaded into an in-memory DuckDB once per refresh; after
loading, external access is switched off and the configuration locked, so no
query can read files or the network. Nobody, including the language model,
writes SQL: every query below is fixed text with ``?`` parameters, its
arguments are checked against whitelists, results are capped at a row limit,
and a timer interrupts any statement that runs longer than the timeout.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import duckdb
import numpy as np

FORECASTS = {
    "aifs": "AI forecast",
    "ifs": "Physics forecast",
    "meps": "Regional forecast",
    "corrected": "Corrected forecast",
}
REGIONS = ("all", "north_sea", "norwegian_sea", "skagerrak", "coastal_waters")
WIND_CLASSES = ("all", "0", "1", "2", "3", "4")
WINDOWS = {"last_7_days": 7, "last_30_days": 30, "last_90_days": 90, "all": None}
MEASURES = ("typical_error", "bias", "within_2", "closest", "mae")
ROW_LIMIT = 50
TIMEOUT_S = 5.0

SCORES_SQL = """
SELECT model AS forecast,
       sum(n) AS n_measurements,
       count(DISTINCT day) AS n_days,
       sqrt(sum(sum_e2) / sum(n)) AS typical_error,
       sum(sum_e) / sum(n) AS bias,
       sum(n_within) / sum(n) AS within_2,
       sum(closest) / sum(n) AS closest,
       sum(sum_abs) / sum(n) AS mae
FROM scores
WHERE comparison = ? AND lead_day = ? AND region = ? AND wind_class = ?
  AND day BETWEEN ? AND ?
GROUP BY model
ORDER BY typical_error
LIMIT ?
""".strip()


class QueryError(ValueError):
    """An argument outside the whitelist, or a query that could not run."""


@dataclass
class Result:
    rows: list[dict]
    sql: str
    params: list[list]  # one parameter list per execution of ``sql``


class Engine:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.con = duckdb.connect(":memory:")
        scores = (root / "data" / "scores" / "daily_stats.parquet").as_posix()
        self.con.execute(
            "CREATE TABLE scores AS SELECT comparison, CAST(day AS DATE) AS day, lead_day, region, wind_class, model, "
            "n, sum_e, sum_e2, sum_abs, n_within, closest "
            f"FROM read_parquet('{scores}') "
            "WHERE obs_set = 'main' AND class_basis = 'satellite'"
        )
        r = self.con.execute("SELECT min(day), max(day) FROM scores").fetchone()
        self.first_day, self.latest_day = r[0], r[1]
        self.con.execute("SET enable_external_access = false")
        self.con.execute("SET lock_configuration = true")
        self.lock = threading.Lock()

    def _run(self, sql: str, params: list) -> list[dict]:
        timer = threading.Timer(TIMEOUT_S, self.con.interrupt)
        with self.lock:
            timer.start()
            try:
                cur = self.con.execute(sql, params)
                cols = [d[0] for d in cur.description]
                return [dict(zip(cols, row, strict=True)) for row in cur.fetchmany(ROW_LIMIT)]
            except duckdb.InterruptException as exc:
                raise QueryError("query took too long") from exc
            finally:
                timer.cancel()

    def window(self, window: str | None, start: str | None, end: str | None) -> tuple[date, date]:
        if start or end:
            try:
                s = date.fromisoformat(start) if start else self.first_day
                e = date.fromisoformat(end) if end else self.latest_day
            except ValueError as exc:
                raise QueryError("dates must be YYYY-MM-DD") from exc
            if s > e:
                raise QueryError("start is after end")
            return s, e
        w = window or "last_30_days"
        if w not in WINDOWS:
            raise QueryError(f"window must be one of {list(WINDOWS)}")
        n = WINDOWS[w]
        return (self.latest_day - timedelta(days=n - 1) if n else self.first_day), self.latest_day

    def scores(
        self,
        lead_day: int = 1,
        region: str = "all",
        wind_class: str = "all",
        window: str | None = None,
        start: str | None = None,
        end: str | None = None,
        include_corrected: bool = True,
    ) -> Result:
        if lead_day not in (1, 2, 3):
            raise QueryError("lead_day must be 1, 2 or 3")
        if region not in REGIONS:
            raise QueryError(f"region must be one of {list(REGIONS)}")
        wind_class = str(wind_class)
        if wind_class not in WIND_CLASSES:
            raise QueryError(f"wind_class must be one of {list(WIND_CLASSES)}")
        s, e = self.window(window, start, end)
        comparison = "regional" if lead_day <= 2 else "global"
        params = [comparison, lead_day, region, wind_class, s, e, ROW_LIMIT]
        rows = self._run(SCORES_SQL, params)
        used = [params]
        if include_corrected:
            p2 = [comparison + "_corrected", *params[1:]]
            extra = [r for r in self._run(SCORES_SQL, p2) if r["forecast"] == "corrected"]
            if extra:
                rows += extra
                used.append(p2)
        for r in rows:
            r["label"] = FORECASTS.get(r["forecast"], r["forecast"])
            for k in ("typical_error", "bias", "mae"):
                r[k] = None if r[k] is None else round(float(r[k]), 2)
            for k in ("within_2", "closest"):
                r[k] = None if r[k] is None else round(float(r[k]), 3)
            r["too_few"] = r["n_measurements"] < 30 or (r["n_days"] < 5 and (e - s).days > 0)
        return Result(rows, SCORES_SQL, used)


def runs(root: Path, days: int = 7) -> list[dict]:
    p = root / "data" / "ops" / "run_log.json"
    if not p.exists():
        return []
    recs = json.loads(p.read_text())["records"]
    daily = [r for r in recs if r.get("stage") in ("daily", "publish")]
    return [
        {k: r.get(k) for k in ("flow", "stage", "started", "ended", "seconds", "status")}
        for r in daily[-2 * days :]
    ]


def search_catalog(
    root: Path,
    base: str,
    collection: str | None = None,
    start: str | None = None,
    end: str | None = None,
    limit: int = 20,
) -> list[dict]:
    stac = root / "data" / "stac"
    out = []
    for p in sorted(stac.glob("*/*/*.json")):
        item = json.loads(p.read_text())
        if item.get("type") != "Feature":
            continue
        if collection and item.get("collection") != collection:
            continue
        dt = (item["properties"].get("datetime") or item["properties"].get("start_datetime") or "")[
            :10
        ]
        if start and dt and dt < start:
            continue
        if end and dt and dt > end:
            continue
        assets = {}
        for k, a in item["assets"].items():
            href = (p.parent / a["href"]).resolve()
            try:
                rel = href.relative_to((root).resolve()).as_posix()
            except ValueError:
                continue
            assets[k] = base.rstrip("/") + "/" + rel
        out.append(
            {"id": item["id"], "collection": item.get("collection"), "date": dt, "assets": assets}
        )
        if len(out) >= limit:
            break
    return out


def forecast_at(nc_path: Path, lat: float, lon: float) -> dict:
    import xarray as xr

    from mfv.config import AREA

    if not (AREA.lat_min <= lat <= AREA.lat_max and AREA.lon_min <= lon <= AREA.lon_max):
        raise QueryError("the point is outside the forecast area (56 to 71 N, 0 to 20 E)")
    with xr.open_dataset(nc_path, engine="h5netcdf") as ds:
        q = ds["wind_speed_quantile"]
        cell = q.sel(latitude=lat, longitude=lon, method="nearest")
        if not np.isfinite(cell.values).any():
            raise QueryError("no sea cell at this point (land or outside the sea area)")
        levels = [float(x) for x in ds["quantile"].values]
        series = {
            f"q{round(lv * 1000):03d}": [
                None if not np.isfinite(v) else round(float(v), 1)
                for v in cell.sel(quantile=lv).values
            ]
            for lv in levels
        }
        return {
            "run": str(ds["forecast_reference_time"].values)[:16] + "Z",
            "cell": [float(cell.latitude), float(cell.longitude)],
            "times": [str(t)[:16] + "Z" for t in ds["time"].values],
            "levels": levels,
        } | series
