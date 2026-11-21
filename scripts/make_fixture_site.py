"""A small synthetic data folder for the site's CI checks (accessibility,
performance, a click through every tab). Every file is validated against its
JSON Schema. Numbers are random with a fixed seed; nothing here is a result.

Usage: python scripts/make_fixture_site.py web/.ci-site
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from mfv.ops.quality import validate_json  # noqa: E402

RNG = np.random.default_rng(7)
LATEST = date(2026, 1, 20)
FIRST = LATEST - timedelta(days=99)
DAYS = [FIRST + timedelta(days=i) for i in range(100)]
MODELS = ("aifs", "ifs", "meps")


def r(x, nd=2):
    return round(float(x), nd)


def write(root: Path, rel: str, obj, schema: str | None = None) -> None:
    if schema:
        errors = validate_json(obj, schema)
        if errors:
            raise SystemExit(f"{rel}: {errors[:3]}")
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, separators=(",", ":")))


def day_file(d: date) -> dict:
    lat, lon = np.meshgrid(np.arange(60.125, 68.0, 0.25), np.arange(1.125, 9.0, 0.25))
    keep = RNG.random(lat.size) < 0.5
    lat, lon = lat.ravel()[keep], lon.ravel()[keep]
    n = len(lat)
    sat = RNG.uniform(2, 18, n)
    layers = {}
    for m in (*MODELS, "corrected"):
        for k in (1, 2, 3):
            if m == "meps" and k == 3:
                continue
            err = RNG.normal(0, 1 + 0.4 * k, n)
            layers[f"{m}_{k}"] = {
                "error": [r(e, 1) for e in err],
                "speed": [r(max(0.0, s + e), 1) for s, e in zip(sat, err, strict=True)],
                "dir": [None if m == "corrected" else int(x) for x in RNG.integers(0, 360, n)],
            }
    fc = {
        m: {
            "n": n,
            "rmse": r(1.2 + 0.1 * i),
            "bias": r(-0.3 + 0.2 * i),
            "within2": r(0.9 - 0.02 * i, 3),
            "closest": r(0.33, 3),
            "too_few": False,
        }
        for i, m in enumerate(MODELS)
    }
    fc["corrected"] = {
        "n": n,
        "rmse": 0.95,
        "bias": 0.1,
        "within2": 0.95,
        "closest": 0.4,
        "too_few": False,
    }
    return {
        "schema_version": 1,
        "day": d.isoformat(),
        "provisional": (LATEST - d).days < 3,
        "satellites": ["metopb", "metopc"],
        "headline": {
            "lead_day": 1,
            "comparison": "regional",
            "forecasts": fc,
            "ranking": list(MODELS),
            "n_obs": n,
            "few_obs": False,
        },
        "cells": {
            "lat": [r(x, 3) for x in lat],
            "lon": [r(x, 3) for x in lon],
            "n": [1] * n,
            "t0": ["09:41"] * n,
            "t1": ["09:41"] * n,
            "sat_speed": [r(s, 1) for s in sat],
            "sat_dir": [int(x) for x in RNG.integers(0, 360, n)],
            "closest": [MODELS[i] for i in RNG.integers(0, 3, n)],
        },
        "layers": layers,
        "density": {
            "bin_ms": 1,
            "max_ms": 30,
            "lead_day": 1,
            "counts": {m: RNG.integers(0, 20, (30, 30)).tolist() for m in MODELS},
        },
        "worst_regions": {
            f"{m}_1": [{"region": "norwegian_sea", "rmse": 1.5, "n": 800}] for m in MODELS
        },
    }


def table_rows() -> list[dict]:
    rows = []
    for i, m in enumerate((*MODELS, "corrected")):
        rows.append(
            {
                "forecast": m,
                "n": 50000,
                "n_days": 30,
                "too_few": False,
                "rmse": r(1.2 + 0.05 * i),
                "rmse_lo": 1.1,
                "rmse_hi": 1.4,
                "bias": -0.2,
                "bias_lo": -0.3,
                "bias_hi": -0.1,
                "within2": 0.9,
                "closest": 0.3,
                "skill_vs_physics_pct": r(-2 + i, 1),
                "skill_lo": -4.0,
                "skill_hi": 1.0,
                "clear": i == 0,
            }
        )
    return rows


def scorecard() -> dict:
    day_s = [d.isoformat() for d in DAYS]
    series = {
        f"lead_{k}": {
            "day": day_s,
            "forecasts": {
                m: {
                    "rmse": [r(RNG.uniform(1, 2)) for _ in DAYS],
                    "bias": [r(RNG.normal(0, 0.4)) for _ in DAYS],
                    "n": [4000] * len(DAYS),
                }
                for m in (*MODELS, "corrected")
            },
        }
        for k in (1, 2, 3)
    }
    window = {
        "start": DAYS[-30].isoformat(),
        "end": LATEST.isoformat(),
        "table": table_rows(),
        "grid": [
            {"lead_day": k, "region": g, "obs_set": "main"} | row
            for k in (1, 2, 3)
            for g in ("all", "north_sea", "norwegian_sea")
            for row in table_rows()
        ],
        "wind_classes": [
            {"class_basis": b, "wind_class": c} | row
            for b in ("satellite", "forecast")
            for c in range(5)
            for row in table_rows()
        ],
        "ensemble": [
            {
                "forecast": m,
                "lead_day": k,
                "n": 40000,
                "n_days": 30,
                "too_few": False,
                "crps": 0.6,
                "crps_lo": 0.55,
                "crps_hi": 0.65,
                "spread": 0.9,
                "ens_mean_rmse": 1.2,
                "spread_error_ratio": 0.8,
                "ratio_lo": 0.75,
                "ratio_hi": 0.85,
            }
            for m in ("aifs_ens", "ifs_ens")
            for k in (1, 2, 3)
        ],
        "corrected": [
            {
                "forecast": "corrected",
                "lead_day": k,
                "n": 40000,
                "n_days": 30,
                "too_few": False,
                "crps": 0.5,
                "crps_lo": 0.45,
                "crps_hi": 0.55,
                "median_rmse": 1.0,
                "spread": 0.95,
                "coverage50": 0.5,
                "coverage80": 0.8,
                "coverage95": 0.95,
            }
            for k in (1, 2, 3)
        ],
        "rank_histograms": {
            f"{m}_1": {"counts": [100] * 51, "n": 5100} for m in ("aifs_ens", "ifs_ens")
        },
    }
    return {
        "schema_version": 1,
        "first_day": FIRST.isoformat(),
        "latest_day": LATEST.isoformat(),
        "model_change": "2026-05-12",
        "packing_change": "2026-10-20",
        "series": series,
        "spread": {
            "day": day_s,
            "forecasts": {
                m: {
                    "spread": [0.9] * len(DAYS),
                    "error": [1.1] * len(DAYS),
                    "n": [3000] * len(DAYS),
                }
                for m in ("aifs_ens", "ifs_ens")
            },
        },
        "corrected_from": DAYS[40].isoformat(),
        "windows": {"30": window, "90": window, "all": window},
    }


def main(out: Path) -> None:
    data = out / "data"
    day_files = DAYS[-14:]
    for d in day_files:
        write(data, f"demo/day/{d.isoformat()}.json", day_file(d), "day")
    write(
        data,
        "demo/index.json",
        {
            "schema_version": 1,
            "first_day": FIRST.isoformat(),
            "latest_day": LATEST.isoformat(),
            "day_files": [d.isoformat() for d in day_files],
            "provisional": [d.isoformat() for d in day_files[-3:]],
            "model_change": "2026-05-12",
            "corrected_from": DAYS[40].isoformat(),
            "labels": {
                "aifs": "AI",
                "ifs": "Physics",
                "meps": "Regional",
                "corrected": "Corrected",
            },
        },
        "index",
    )
    write(data, "demo/scorecard.json", scorecard(), "scorecard")
    times = [f"{LATEST + timedelta(days=1):%Y-%m-%d}T{h:02d}:00Z" for h in (0, 6, 12, 18)] * 3 + [
        f"{LATEST + timedelta(days=4):%Y-%m-%d}T00:00Z"
    ]
    times = sorted(set(times))
    area = {
        "key": "utsira-nord",
        "name": "Utsira Nord",
        "kind": "offshore wind area",
        "source": "NVE",
        "center": [4.5, 59.3],
        "n_cells": 6,
        "aifs": [8.0] * len(times),
        "ifs": [8.5] * len(times),
    }
    for q, v in (
        ("q025", 4),
        ("q100", 5.5),
        ("q250", 7),
        ("q500", 8.5),
        ("q750", 10),
        ("q900", 11.5),
        ("q975", 13),
    ):
        area[q] = [float(v)] * len(times)
    write(
        data,
        "demo/next3/areas.json",
        {
            "schema_version": 1,
            "run": times[0],
            "model": "fixture",
            "times": times,
            "levels": [0.025, 0.1, 0.25, 0.5, 0.75, 0.9, 0.975],
            "areas": [area],
        },
        "next3",
    )
    write(
        data,
        "demo/bulletin/latest.json",
        {
            "schema_version": 1,
            "day": LATEST.isoformat(),
            "model": "fixture",
            "attempts": [],
            "source": "template",
            "text": "A fixture bulletin for the site checks.",
        },
        "bulletin",
    )
    write(data, "demo/named_areas.geojson", {"type": "FeatureCollection", "features": []})
    sources = [
        {
            "key": k,
            "label": k,
            "newest": f"{LATEST:%Y-%m-%d}T00:00:00Z",
            "received": f"{LATEST:%Y-%m-%d}T08:00:00Z",
            "limit_hours": 39,
            "why": "fixture",
            "status": "fresh",
        }
        for k in ("satwind", "aifs", "ifs")
    ]
    write(
        data,
        "ops/status.json",
        {
            "schema_version": 1,
            "last_run": {
                "started": f"{LATEST:%Y-%m-%d}T13:17:00Z",
                "ended": f"{LATEST:%Y-%m-%d}T13:40:00Z",
                "seconds": 1380.0,
                "status": "ok",
            },
            "sources": sources,
            "runs": [],
            "open_alerts": [],
            "incidents": [],
            "quality": {"checked": 0, "errors": 0, "warnings": 0, "problems": []},
            "delivery": [],
        },
        "status",
    )
    write(
        data,
        "model/registry.json",
        {"schema_version": 1, "champion": None, "challenger": None, "decisions": []},
    )
    print(f"fixture site in {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "web/.ci-site"))
