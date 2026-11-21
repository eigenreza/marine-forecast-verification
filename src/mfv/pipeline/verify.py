"""Daily verification statistics with DuckDB over the collocated GeoParquet files.

For every satellite day, lead day, comparison group, observation set, region
and wind class, the query stores per-forecast sufficient statistics (counts
and sums), so any period score is a re-pooling of daily rows and the
moving-block bootstrap can resample days.

Comparison groups use exactly the same cells for all their forecasts:
- regional: AI, Physics and Regional forecasts, lead days 1 and 2
- global: AI and Physics forecasts, lead days 1 to 3
- ensemble: AI and Physics ensembles, lead days 1 to 3 (cells where AI,
  Physics and both ensembles have values)

Observation sets:
- main: Metop-B and Metop-C, no exclusion flag, at least 25 km from the coast,
  inside a region
- near_coast: as main, but the "footprint touches land" flag is ignored and
  coastal cells are kept (cell center at sea), reported under Details only
- secondary: the other scatterometers with the main rules
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd

from mfv.config import data_dir
from mfv.ingest.satwind import EXCLUDE_MASK, LAND

WITHIN = 2.0
DIRECTION_MIN = 5.0
CLASS_EDGES = (5, 10, 15, 20)


@dataclass(frozen=True)
class Group:
    name: str
    models: tuple[str, ...]
    lead_days: tuple[int, ...]
    require: tuple[str, ...]  # columns that must be non-null for a cell to count


GROUPS = (
    Group("regional", ("aifs", "ifs", "meps"), (1, 2), ("aifs_speed", "ifs_speed", "meps_speed")),
    Group("global", ("aifs", "ifs"), (1, 2, 3), ("aifs_speed", "ifs_speed")),
)
# The same groups with the corrected forecast, on its out-of-sample days only
# (collocated files of other days have no corrected columns).
CORRECTED_GROUPS = (
    Group(
        "regional_corrected",
        ("aifs", "ifs", "meps", "corrected"),
        (1, 2),
        ("aifs_speed", "ifs_speed", "meps_speed", "corrected_speed"),
    ),
    Group(
        "global_corrected",
        ("aifs", "ifs", "corrected"),
        (1, 2, 3),
        ("aifs_speed", "ifs_speed", "corrected_speed"),
    ),
)
ENSEMBLE_GROUP = Group(
    "ensemble",
    ("aifs_ens", "ifs_ens"),
    (1, 2, 3),
    ("aifs_speed", "ifs_speed", "aifs_ens_mean", "ifs_ens_mean"),
)
# Whitelist of identifiers that may appear in generated SQL.
ALLOWED = {"aifs", "ifs", "meps", "aifs_ens", "ifs_ens", "corrected"}

SETS = {
    "main": f"main_set AND (flags & {EXCLUDE_MASK}) = 0 AND NOT coastal_cell AND region <> 'none'",
    "near_coast": (
        f"main_set AND (flags & {EXCLUDE_MASK & ~LAND}) = 0 AND dist_coast_km > 0 AND region <> 'none'"
    ),
    "secondary": f"NOT main_set AND (flags & {EXCLUDE_MASK}) = 0 AND NOT coastal_cell AND region <> 'none'",
}


def _class(expr: str) -> str:
    e = CLASS_EDGES
    return (
        f"CASE WHEN {expr} < {e[0]} THEN 0 WHEN {expr} < {e[1]} THEN 1 "
        f"WHEN {expr} < {e[2]} THEN 2 WHEN {expr} < {e[3]} THEN 3 ELSE 4 END"
    )


def _direction(u: str, v: str) -> str:
    """Meteorological direction (degrees, blowing from) of a vector."""
    return f"((degrees(atan2(-({u}), -({v}))) + 360) % 360)"


def _uv(model: str, comp: str) -> str:
    """Wind component column; the corrected forecast has speed only (no direction)."""
    return "CAST(NULL AS FLOAT)" if model == "corrected" else f"{model}_{comp}"


def _columns(model: str) -> str:
    if model == "corrected":
        return "corrected_speed"
    return f"{model}_speed, {model}_u, {model}_v"


def deterministic_sql(group: Group, source: str) -> str:
    """SQL for daily sufficient statistics of one deterministic comparison group."""
    for m in group.models:
        if m not in ALLOWED:
            raise ValueError(m)
    require = " AND ".join(f"{c} IS NOT NULL AND NOT isnan({c})" for c in group.require)
    leads = ", ".join(str(k) for k in group.lead_days)
    sets = " UNION ALL ".join(
        f"SELECT '{name}' AS obs_set, * FROM base WHERE {cond}" for name, cond in SETS.items()
    )
    longs = " UNION ALL ".join(
        f"SELECT rid, obs_set, day, lead_day, region, sat_speed, sat_u, sat_v, '{m}' AS model, "
        f"{m}_speed AS f_speed, {_uv(m, 'u')} AS f_u, {_uv(m, 'v')} AS f_v FROM sel"
        for m in group.models
    )
    sat_dir = _direction("sat_u", "sat_v")
    f_dir = _direction("f_u", "f_v")
    return f"""
WITH base AS (
    SELECT row_number() OVER () AS rid,
           CAST(timezone('UTC', obs_time) AS DATE) AS day, lead_day, region, main_set, flags,
           coastal_cell, dist_coast_km, speed AS sat_speed, u AS sat_u, v AS sat_v,
           {", ".join(_columns(m) for m in group.models)}
    FROM read_parquet('{source}', union_by_name = true)
    WHERE lead_day IN ({leads}) AND {require}
),
sel AS ({sets}),
long AS ({longs}),
scored AS (
    SELECT *,
           f_speed - sat_speed AS e,
           abs(f_speed - sat_speed) AS ae,
           min(abs(f_speed - sat_speed)) OVER (PARTITION BY rid, obs_set) AS best,
           CASE WHEN sat_speed > {DIRECTION_MIN}
                THEN (({f_dir} - {sat_dir} + 540) % 360) - 180 END AS de,
           {_class("sat_speed")} AS class_sat,
           {_class("f_speed")} AS class_fc
    FROM long
),
closest AS (
    SELECT *, CASE WHEN ae <= best + 1e-9 THEN 1.0 ELSE 0.0 END AS is_best,
           sum(CASE WHEN ae <= best + 1e-9 THEN 1 ELSE 0 END) OVER (PARTITION BY rid, obs_set) AS n_best
    FROM scored
),
classed AS (
    SELECT *, 'satellite' AS class_basis, class_sat AS wind_class FROM closest
    UNION ALL
    SELECT *, 'forecast' AS class_basis, class_fc AS wind_class FROM closest
)
SELECT '{group.name}' AS comparison, obs_set, day, lead_day,
       coalesce(region, 'all') AS region,
       class_basis,
       coalesce(CAST(wind_class AS VARCHAR), 'all') AS wind_class,
       model,
       count(*) AS n,
       sum(e) AS sum_e,
       sum(e * e) AS sum_e2,
       sum(ae) AS sum_abs,
       sum(CASE WHEN ae <= {WITHIN} THEN 1 ELSE 0 END) AS n_within,
       sum(is_best / n_best) AS closest,
       sum((f_u - sat_u) * (f_u - sat_u) + (f_v - sat_v) * (f_v - sat_v)) AS sum_vec2,
       count(de) AS n_dir,
       sum(abs(de)) AS sum_abs_dir,
       sum(de) AS sum_dir
FROM classed
GROUP BY GROUPING SETS (
    (obs_set, day, lead_day, class_basis, model),
    (obs_set, day, lead_day, class_basis, model, region),
    (obs_set, day, lead_day, class_basis, model, wind_class),
    (obs_set, day, lead_day, class_basis, model, region, wind_class)
)
"""


def ensemble_sql(source: str) -> str:
    g = ENSEMBLE_GROUP
    require = " AND ".join(f"{c} IS NOT NULL AND NOT isnan({c})" for c in g.require)
    longs = " UNION ALL ".join(
        f"SELECT obs_set, day, lead_day, region, sat_speed, '{m}' AS model, {m}_mean AS mean, "
        f"{m}_var AS var, {m}_n AS n_mem, {m}_crps AS crps, {m}_rank AS rank FROM sel"
        for m in g.models
    )
    return f"""
WITH base AS (
    SELECT CAST(timezone('UTC', obs_time) AS DATE) AS day, lead_day, region, main_set, flags,
           coastal_cell, dist_coast_km, speed AS sat_speed,
           {", ".join(f"{m}_mean, {m}_var, {m}_n, {m}_crps, {m}_rank" for m in g.models)}
    FROM read_parquet('{source}')
    WHERE {require}
),
sel AS (SELECT 'main' AS obs_set, * FROM base WHERE {SETS["main"]}),
long AS ({longs})
SELECT 'ensemble' AS comparison, obs_set, day, lead_day, coalesce(region, 'all') AS region, model,
       count(*) AS n,
       sum(crps) AS sum_crps,
       sum(var * (n_mem + 1.0) / n_mem) AS sum_var_adj,
       sum((mean - sat_speed) * (mean - sat_speed)) AS sum_mean_e2,
       sum(mean - sat_speed) AS sum_mean_e
FROM long
GROUP BY GROUPING SETS ((obs_set, day, lead_day, model), (obs_set, day, lead_day, model, region))
"""


def corrected_sql(source: str) -> str:
    """Probabilistic statistics of the corrected forecast on the "3 days" cells."""
    g = CORRECTED_GROUPS[1]
    require = " AND ".join(f"{c} IS NOT NULL AND NOT isnan({c})" for c in g.require)
    return f"""
WITH base AS (
    SELECT CAST(timezone('UTC', obs_time) AS DATE) AS day, lead_day, region, speed AS y,
           corrected_speed AS med, corrected_crps AS crps, corrected_sd AS sd,
           corrected_q025 AS q025, corrected_q100 AS q100, corrected_q250 AS q250,
           corrected_q750 AS q750, corrected_q900 AS q900, corrected_q975 AS q975
    FROM read_parquet('{source}', union_by_name = true)
    WHERE {require} AND {SETS["main"]}
)
SELECT 'corrected' AS comparison, 'main' AS obs_set, day, lead_day,
       coalesce(region, 'all') AS region, 'corrected' AS model,
       count(*) AS n,
       sum(crps) AS sum_crps,
       sum((med - y) * (med - y)) AS sum_med_e2,
       sum(med - y) AS sum_med_e,
       sum(sd * sd) AS sum_sd2,
       sum(CASE WHEN y BETWEEN q250 AND q750 THEN 1 ELSE 0 END) AS n_in50,
       sum(CASE WHEN y BETWEEN q100 AND q900 THEN 1 ELSE 0 END) AS n_in80,
       sum(CASE WHEN y BETWEEN q025 AND q975 THEN 1 ELSE 0 END) AS n_in95
FROM base
GROUP BY GROUPING SETS ((day, lead_day), (day, lead_day, region))
"""


def rank_sql(source: str) -> str:
    g = ENSEMBLE_GROUP
    require = " AND ".join(f"{c} IS NOT NULL AND NOT isnan({c})" for c in g.require)
    parts = " UNION ALL ".join(
        f"SELECT day, lead_day, '{m}' AS model, {m}_rank AS rank FROM base" for m in g.models
    )
    return f"""
WITH base AS (
    SELECT CAST(timezone('UTC', obs_time) AS DATE) AS day, lead_day,
           {", ".join(f"{m}_rank" for m in g.models)}
    FROM read_parquet('{source}')
    WHERE {require} AND {SETS["main"]}
)
SELECT day, lead_day, model, rank, count(*) AS n FROM ({parts}) GROUP BY ALL
"""


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET threads TO 4")
    con.execute("SET enable_progress_bar = false")
    return con


def collocated_glob() -> str:
    return (data_dir() / "work" / "collocated" / "*" / "*.parquet").as_posix()


TABLES = ("daily_stats", "daily_ensemble", "rank_counts", "daily_corrected")


def sql_version() -> str:
    """Fingerprint of the generated SQL, so a change of rules re-scores every day."""
    text = (
        "".join(deterministic_sql(g, "SRC") for g in GROUPS) + ensemble_sql("SRC") + rank_sql("SRC")
    )
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def day_dir(day: date) -> Path:
    return data_dir() / "work" / "scores" / "daily" / f"{day:%Y}"


def day_outputs(day: date) -> dict[str, Path]:
    return {t: day_dir(day) / f"{day:%Y%m%d}.{t}.parquet" for t in TABLES}


def fingerprint(source: Path) -> str:
    return f"{file_sha256(source)}:{sql_version()}"


def verify_day(day: date, force: bool = False) -> dict:
    """Daily statistics of one collocated day; skipped when input and rules are unchanged."""
    from mfv.pipeline.collocate import out_path

    source = out_path(day)
    if not source.exists():
        return {"day": day.isoformat(), "status": "missing"}
    key = fingerprint(source)
    stamp = day_dir(day) / f"{day:%Y%m%d}.json"
    outs = day_outputs(day)
    if (
        not force
        and stamp.exists()
        and json.loads(stamp.read_text()).get("fingerprint") == key
        and all(outs[t].exists() for t in TABLES[:3])
    ):
        return {"day": day.isoformat(), "status": "cached"}
    src = source.as_posix()
    import pyarrow.parquet as pq

    has_corrected = "corrected_speed" in pq.read_schema(source).names
    con = connect()
    groups = GROUPS + (CORRECTED_GROUPS if has_corrected else ())
    tables = {
        "daily_stats": pd.concat(
            [con.execute(deterministic_sql(g, src)).df() for g in groups], ignore_index=True
        ),
        "daily_ensemble": con.execute(ensemble_sql(src)).df(),
        "rank_counts": con.execute(rank_sql(src)).df(),
    }
    if has_corrected:
        tables["daily_corrected"] = con.execute(corrected_sql(src)).df()
    con.close()
    # A day without corrected values must not keep an older corrected table.
    if not has_corrected:
        outs["daily_corrected"].unlink(missing_ok=True)
    stamp.parent.mkdir(parents=True, exist_ok=True)
    for t, df in tables.items():
        df.to_parquet(outs[t], index=False)
    stamp.write_text(json.dumps({"fingerprint": key}))
    return {"day": day.isoformat(), "status": "ok", "rows": len(tables["daily_stats"])}


def combine(out_dir: Path | None = None) -> dict[str, Path]:
    """Concatenate the per-day tables into one table each."""
    out_dir = out_dir or data_dir() / "work" / "scores"
    out_dir.mkdir(parents=True, exist_ok=True)
    root = (data_dir() / "work" / "scores" / "daily").as_posix()
    con = connect()
    paths = {}
    for t in TABLES:
        if not any((data_dir() / "work" / "scores" / "daily").glob(f"*/*.{t}.parquet")):
            continue
        paths[t] = out_dir / f"{t}.parquet"
        tmp = paths[t].with_suffix(".tmp")
        con.execute(
            f"COPY (SELECT * FROM read_parquet('{root}/*/*.{t}.parquet', union_by_name=true) "
            f"ORDER BY ALL) TO '{tmp.as_posix()}' (FORMAT parquet, COMPRESSION zstd)"
        )
        tmp.replace(paths[t])
    con.close()
    return paths


def run(out_dir: Path | None = None, source: str | None = None) -> dict[str, Path]:
    """Compute every daily statistics table over a glob of collocated files at once."""
    source = source or collocated_glob()
    out_dir = out_dir or data_dir() / "work" / "scores"
    out_dir.mkdir(parents=True, exist_ok=True)
    con = connect()
    det = pd.concat(
        [con.execute(deterministic_sql(g, source)).df() for g in GROUPS], ignore_index=True
    )
    ens = con.execute(ensemble_sql(source)).df()
    ranks = con.execute(rank_sql(source)).df()
    paths = {t: out_dir / f"{t}.parquet" for t in TABLES}
    det.to_parquet(paths["daily_stats"], index=False)
    ens.to_parquet(paths["daily_ensemble"], index=False)
    ranks.to_parquet(paths["rank_counts"], index=False)
    return paths
