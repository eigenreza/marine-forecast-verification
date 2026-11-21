"""Data-quality checks per product.

Each check returns records ``{product, key, check, ok, level, detail}``. Level
"error" means the product must not be trusted (the run alerts); "warning" means
it is usable but incomplete (for example one satellite pass missing).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SAT_COLUMNS = ("cell_id", "lat", "lon", "satellite", "pass", "obs_time", "u", "v", "speed", "flags")
MAIN_PASSES = 4  # Metop-B and Metop-C, ascending and descending
MAX_SPEED = 60.0  # m/s; anything above is a decoding error at sea level


def _rec(
    product: str, key: str, check: str, ok: bool, detail: str = "", level: str = "error"
) -> dict:
    return {
        "product": product,
        "key": key,
        "check": check,
        "ok": bool(ok),
        "level": "ok" if ok else level,
        "detail": detail,
    }


def satwind_day(day: date) -> list[dict]:
    from mfv.config import AREA
    from mfv.ingest.satwind import MAIN_SET, day_path

    key = day.isoformat()
    path = day_path(day)
    if not path.exists():
        return [_rec("satwind", key, "present", False, "no file for this day")]
    df = pd.read_parquet(path)
    out = [_rec("satwind", key, "opens", True)]
    missing = [c for c in SAT_COLUMNS if c not in df.columns]
    out.append(_rec("satwind", key, "variables", not missing, ", ".join(missing)))
    if missing:
        return out
    on_grid = (
        np.allclose(((df.lat - AREA.lat_min) / 0.25 - 0.5) % 1, 0, atol=1e-6)
        and np.allclose(((df.lon - AREA.lon_min) / 0.25 - 0.5) % 1, 0, atol=1e-6)
        and df.lat.between(AREA.lat_min, AREA.lat_max).all()
        and df.lon.between(AREA.lon_min, AREA.lon_max).all()
    )
    out.append(
        _rec(
            "satwind",
            key,
            "grid_and_bounds",
            on_grid,
            "" if on_grid else "cells off the 0.25 degree grid",
        )
    )
    sp = df.speed.to_numpy()
    out.append(
        _rec(
            "satwind",
            key,
            "value_range",
            bool(np.isfinite(sp).all() and (sp >= 0).all() and (sp <= MAX_SPEED).all()),
            f"speed {np.nanmin(sp):.1f}..{np.nanmax(sp):.1f} m/s",
        )
    )
    t = pd.to_datetime(df.obs_time, utc=True)
    start = pd.Timestamp(day, tz="UTC")
    in_day = t.notna().all() and (t >= start).all() and (t < start + pd.Timedelta(days=1)).all()
    out.append(
        _rec(
            "satwind",
            key,
            "observation_times",
            bool(in_day),
            "" if in_day else "times outside the day",
        )
    )
    main = df[df.satellite.isin(MAIN_SET)]
    passes = main.groupby(["satellite", "pass"]).size()
    out.append(
        _rec(
            "satwind",
            key,
            "expected_passes",
            len(passes) >= MAIN_PASSES,
            f"{len(passes)} of {MAIN_PASSES} main-set satellite passes",
            level="warning",
        )
    )
    return out


def forecast_run(model: str, day: date) -> list[dict]:
    from mfv.ingest import forecasts as fc

    key = f"{model} {day.isoformat()}"
    cube = fc.read_cube(model)
    t = np.datetime64(datetime(day.year, day.month, day.day), "ns")
    if t not in cube.init_time.values:
        return [_rec(model, key, "present", False, "run outside the cube")]
    ds = cube.sel(init_time=t).load()
    u = ds["u10"].values
    finite = float(np.isfinite(u).mean())
    # MEPS: land cells and steps beyond the read range are empty by design.
    ok = finite > 0.3 if model == "meps" else finite > 0.99
    out = [_rec(model, key, "finite_share", ok, f"{finite:.3f} of values present")]
    if np.isfinite(u).any():
        sp = np.hypot(u, ds["v10"].values)
        mx = float(np.nanmax(sp))
        out.append(_rec(model, key, "value_range", mx <= MAX_SPEED, f"max speed {mx:.1f} m/s"))
    return out


def collocated_day(day: date) -> list[dict]:
    from mfv.pipeline.collocate import out_path

    key = day.isoformat()
    path = out_path(day)
    if not path.exists():
        return [_rec("collocated", key, "present", False, "no collocation for this day")]
    df = pd.read_parquet(path, columns=["lead_day", "main_set", "aifs_speed", "ifs_speed"])
    lead1 = df[(df.lead_day == 1) & df.main_set]
    out = [_rec("collocated", key, "rows", len(df) > 0, f"{len(df)} rows")]
    if len(lead1):
        share = float(lead1[["aifs_speed", "ifs_speed"]].notna().all(axis=1).mean())
        out.append(
            _rec(
                "collocated",
                key,
                "forecast_coverage",
                share >= 0.95,
                f"{share:.3f} of lead-day-1 main-set rows have both global forecasts",
                level="warning",
            )
        )
    return out


SCHEMA_DIR = Path(__file__).resolve().parents[3] / "schemas"


def schema_for(rel: str) -> str | None:
    """Which JSON Schema a published file must follow (None: not a demo data file)."""
    if rel == "data/demo/index.json":
        return "index"
    if rel == "data/demo/scorecard.json":
        return "scorecard"
    if rel.startswith("data/demo/day/"):
        return "day"
    if rel == "data/ops/status.json":
        return "status"
    if rel == "data/demo/next3/areas.json":
        return "next3"
    if rel.startswith("data/demo/bulletin/") and not rel.endswith("index.json"):
        return "bulletin"
    return None


def validate_json(obj, name: str) -> list[str]:
    import json

    import jsonschema

    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text())
    v = jsonschema.Draft202012Validator(schema)
    return [f"{'/'.join(map(str, e.path))}: {e.message}"[:200] for e in v.iter_errors(obj)]


def outputs(site: Path) -> list[dict]:
    """Every published file opens as what it claims to be."""
    import json

    import pyarrow.parquet as pq
    import rasterio
    import xarray as xr

    data = site / "data"
    out = []
    for p in sorted(data.rglob("*.tif")):
        with rasterio.open(p) as r:
            layout = r.tags(ns="IMAGE_STRUCTURE").get("LAYOUT", "")
            ok = layout == "COG" and r.crs is not None and r.crs.to_epsg() == 4326
        out.append(_rec("cog", p.relative_to(site).as_posix(), "valid_cog", ok, layout))
    for p in sorted(data.rglob("*.nc")):
        with xr.open_dataset(p, engine="h5netcdf") as ds:
            ok = str(ds.attrs.get("Conventions", "")).startswith("CF-")
        out.append(_rec("netcdf", p.relative_to(site).as_posix(), "cf_netcdf", ok))
    for p in sorted(data.rglob("*.parquet")):
        try:
            pq.read_metadata(p)
            ok = True
        except Exception:
            ok = False
        out.append(_rec("parquet", p.relative_to(site).as_posix(), "opens", ok))
    for p in sorted(data.glob("cube/*.zarr")):
        with xr.open_zarr(p, consolidated=False) as ds:
            ok = "forecast_error" in ds and ds.sizes.get("time", 0) > 0
        out.append(_rec("zarr", p.relative_to(site).as_posix(), "opens", ok))
    for p in sorted(data.rglob("*.json")):
        rel = p.relative_to(site).as_posix()
        name = schema_for(rel)
        if name is None:
            continue
        try:
            errors = validate_json(json.loads(p.read_text()), name)
        except ValueError as exc:
            errors = [f"not valid JSON: {exc}"]
        out.append(_rec("json", rel, f"schema_{name}", not errors, "; ".join(errors[:3])))
    cat = data / "stac" / "catalog.json"
    if cat.exists():
        from mfv.products import stac

        try:
            stac.validate(data / "stac")
            ok, detail = True, ""
        except Exception as exc:
            ok, detail = False, str(exc)[:200]
        out.append(_rec("stac", "data/stac/catalog.json", "valid_stac", ok, detail))
    return out


def recent(days: int, latest: date) -> list[date]:
    return [latest - timedelta(days=i) for i in range(days)]
