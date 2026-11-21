"""Daily products outside the verification tables, and their publish steps.

- the corrected 3-day forecast from the latest 00 UTC run (kept in the work
  folder; the publish step copies the most recent 14 runs);
- the Next 3 days series per named area, the map outlines;
- the daily bulletin (stored per satellite day; visitors read the stored file);
- the model registry, the champion's files and the drift report.
"""

from __future__ import annotations

import json
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

from mfv.config import data_dir

GRIDDED_DAYS = 14


def corrected_root() -> Path:
    return data_dir() / "work" / "products" / "corrected"


def bulletin_root() -> Path:
    return data_dir() / "work" / "products" / "bulletin"


def make_corrected(today: date) -> dict:
    """Corrected forecast from the latest run that has both global forecasts."""
    from mfv.correct import registry
    from mfv.ingest import forecasts as fc
    from mfv.products import corrected as cp

    model = registry.champion_model()
    if model is None:
        return {"status": "no champion"}
    for back in range(0, 4):
        run = today - timedelta(days=back)
        if all(run.isoformat() in fc.done_days(m) for m in ("aifs", "ifs")):
            break
    else:
        return {"status": "no recent run"}
    ds = cp.forecast(datetime(run.year, run.month, run.day), model)
    paths = cp.write(ds, corrected_root(), run)
    series = cp.area_series(ds, model.version)
    (cp.run_dir(corrected_root(), run) / "areas.json").write_text(
        json.dumps(series, separators=(",", ":"))
    )
    return {"status": "ok", "run": run.isoformat(), "files": len(paths), "model": model.version}


def _recent_run_dirs(root: Path, n: int) -> list[Path]:
    dirs = sorted(d for d in root.glob("*/*") if d.is_dir())
    return dirs[-n:]


def products_step(stage: Path, inp) -> None:
    from mfv import named_areas
    from mfv.correct import registry
    from mfv.products.demo import write_json

    data = stage / "data"
    dirs = _recent_run_dirs(corrected_root(), GRIDDED_DAYS)
    for d in dirs:
        dst = data / "corrected" / d.parent.name / d.name
        dst.mkdir(parents=True, exist_ok=True)
        for p in d.iterdir():
            if p.suffix in (".nc", ".tif"):
                shutil.copy2(p, dst / p.name)
    if dirs and (dirs[-1] / "areas.json").exists():
        (data / "demo" / "next3").mkdir(parents=True, exist_ok=True)
        shutil.copy2(dirs[-1] / "areas.json", data / "demo" / "next3" / "areas.json")
    if (data_dir() / "regions" / "named_areas.parquet").exists():
        write_json(data / "demo" / "named_areas.geojson", named_areas.geojson_for_map())
    if registry.registry_path().exists():
        registry.publish_files(data / "model")
        for extra in ("drift.json", "evaluation_initial.json", "loro.json"):
            src = registry.root() / extra
            if src.exists():
                shutil.copy2(src, data / "model" / extra)


def bulletin_step(stage: Path, inp) -> None:
    """Generate (once per satellite day) and publish the bulletin of the latest day."""
    from mfv import bulletin

    data = stage / "data"
    day_file = data / "demo" / "day" / f"{inp.latest.isoformat()}.json"
    status_file = data / "ops" / "status.json"
    if not day_file.exists():
        return
    store = bulletin_root() / f"{inp.latest.isoformat()}.json"
    day = json.loads(day_file.read_text())
    if not store.exists() or day.get("provisional"):
        # Provisional days are regenerated as late passes arrive; final days are kept.
        status = json.loads(status_file.read_text()) if status_file.exists() else None
        rec = bulletin.generate(day, status)
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(json.dumps(rec, separators=(",", ":")))
    out = data / "demo" / "bulletin"
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(store, out / "latest.json")
    keep = sorted(bulletin_root().glob("*.json"))[-60:]
    index = []
    for p in keep:
        rec = json.loads(p.read_text())
        index.append({"day": rec["day"], "source": rec["source"]})
        shutil.copy2(p, out / p.name)
    (out / "index.json").write_text(json.dumps({"schema_version": 1, "bulletins": index}))
