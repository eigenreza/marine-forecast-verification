"""Publish: assemble the data site, write the manifest, apply the safety rules.

Layout of the published site (the same locally and on GitHub Pages)::

    index.html, assets/...        the built demo
    data/manifest.json            every data file with size and SHA-256
    data/scores/*.parquet         daily score tables, whole history
    data/collocated/YYYY/*.parquet  last 90 days (scored rows, 0.01 rounding)
    data/satwind/YYYY/*.parquet   last 14 days
    data/fields/YYYY/YYYYMMDD/    last 14 days: COG per forecast and lead day, NetCDF
    data/cube/verification.zarr   last 14 days as one sharded Zarr cube
    data/corrected/...            last 14 days of corrected forecasts
    data/demo/...                 small JSON files the demo reads
    data/ops/...                  run log, alerts, freshness (rolling 60 days)
    data/stac/catalog.json        the STAC catalogue of all of the above

Safety rules (state lives in the published data, not in git):
- the previous publish must be readable completely with matching checksums,
  otherwise nothing is published and an alert is raised;
- a publish that is more than 10% smaller than what the retention rules keep of
  the previous one is refused.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import geopandas as gpd
import numpy as np

from mfv.config import data_dir

SCHEMA_VERSION = 1
COLLOCATED_DAYS = 90
GRIDDED_DAYS = 14
SATWIND_DAYS = 14
SHRINK_LIMIT = 0.10
SITE_BUDGET_BYTES = 500 * 1024 * 1024
DROP_COLUMNS = ("rain", "land", "ice", "low_quality", "excluded")
KEEP_DECIMALS = 2


class PublishRefusedError(RuntimeError):
    """The safety rules stop this publish; the site stays as it was."""


def site_dir() -> Path:
    return data_dir() / "published" / "site"


def stage_dir() -> Path:
    return data_dir() / "work" / "stage" / "site"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------ retention


def keep_collocated(day: date, latest: date) -> bool:
    return (latest - day).days < COLLOCATED_DAYS


def keep_gridded(day: date, latest: date) -> bool:
    return (latest - day).days < GRIDDED_DAYS


def _file_day(rel: str) -> date | None:
    import re

    m = re.search(r"(\d{8})", rel)
    if not m:
        return None
    s = m.group(1)
    return date(int(s[:4]), int(s[4:6]), int(s[6:]))


def retained(rel: str, latest: date) -> bool:
    """Whether the retention rules keep a published file once ``latest`` is the
    latest satellite day."""
    d = _file_day(rel)
    if d is None:
        return True
    if rel.startswith("data/collocated/"):
        return keep_collocated(d, latest)
    if rel.startswith(("data/fields/", "data/corrected/", "data/satwind/")):
        return keep_gridded(d, latest)
    return True


# ------------------------------------------------------------------ assembly


def slim_collocated(src: Path, dst: Path) -> None:
    """Published collocations: rows in a region without rain, ice or low-quality
    flag (the land flag is kept for the near-coast set), values rounded to 0.01."""
    from mfv.ingest.satwind import EXCLUDE_MASK, LAND

    g = gpd.read_parquet(src)
    keep = (
        (g["region"] != "none")
        & ((g["flags"] & (EXCLUDE_MASK & ~LAND)) == 0)
        & (g["dist_coast_km"] > 0)
    )
    g = g[keep].drop(columns=[c for c in DROP_COLUMNS if c in g.columns])
    for c in g.columns:
        if c not in ("lat", "lon") and g[c].dtype in (np.float32, np.float64):
            g[c] = g[c].round(KEEP_DECIMALS).astype(np.float32)
    dst.parent.mkdir(parents=True, exist_ok=True)
    g.to_parquet(dst, compression="zstd", compression_level=12, index=False)


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dst)


@dataclass
class Inputs:
    latest: date  # latest satellite day
    days: list[date]  # every satellite day of the history


def assemble(
    inp: Inputs,
    stage: Path | None = None,
    extra: list[Callable[[Path, Inputs], None]] | None = None,
) -> Path:
    """Build the data part of the site in a fresh staging folder."""
    from mfv.ingest.satwind import day_path as satwind_path
    from mfv.pipeline.collocate import out_path as collocated_path
    from mfv.products import fields

    stage = stage or stage_dir()
    shutil.rmtree(stage, ignore_errors=True)
    data = stage / "data"
    data.mkdir(parents=True)

    for t in ("daily_stats", "daily_ensemble", "rank_counts", "daily_corrected"):
        src = data_dir() / "work" / "scores" / f"{t}.parquet"
        if src.exists():
            _copy(src, data / "scores" / f"{t}.parquet")

    # Days rebuilt from local work files; every other retained file is carried
    # forward from the previous publish (a fresh runner only has the days it
    # just processed).
    previous = site_dir() / "data"
    recent = [d for d in inp.days if keep_collocated(d, inp.latest)]
    for d in recent:
        rel = Path("collocated") / f"{d:%Y}" / f"{d:%Y%m%d}.parquet"
        src = collocated_path(d)
        if src.exists():
            slim_collocated(src, data / rel)
        elif (previous / rel).exists():
            _copy(previous / rel, data / rel)

    grid_days = [d for d in inp.days if keep_gridded(d, inp.latest)]
    for d in grid_days:
        rel_sat = Path("satwind") / f"{d:%Y}" / f"{d:%Y%m%d}.parquet"
        if satwind_path(d).exists():
            _copy(satwind_path(d), data / rel_sat)
        elif (previous / rel_sat).exists():
            _copy(previous / rel_sat, data / rel_sat)
        rel_fields = Path("fields") / f"{d:%Y}" / f"{d:%Y%m%d}"
        if collocated_path(d).exists():
            ds = fields.day_fields(d)
            fields.write_cogs(ds, data / "fields", d)
            fields.write_netcdf(ds, data / "fields", d)
        elif (previous / rel_fields).exists():
            _copy(previous / rel_fields, data / rel_fields)
    # The cube is rebuilt from the staged daily NetCDF files.
    ncs = sorted((data / "fields").glob("*/*/verification_*.nc"))
    if ncs:
        fields.cube_from_netcdf(ncs, data / "cube" / "verification.zarr")

    from mfv.products import stac

    # The catalogue covers the products; the extra steps (demo and operations
    # files, which check the products) run after it, the manifest last.
    stac.build(data, data / "stac")
    for step in extra or []:
        step(stage, inp)
    write_manifest(stage)
    return stage


# ------------------------------------------------------------------ manifest


def manifest_path(site: Path) -> Path:
    return site / "data" / "manifest.json"


def build_manifest(site: Path) -> dict:
    files = []
    for p in sorted((site / "data").rglob("*")):
        if p.is_file() and p.name != "manifest.json":
            files.append(
                {
                    "path": p.relative_to(site).as_posix(),
                    "size": p.stat().st_size,
                    "sha256": sha256(p),
                }
            )
    return {
        "schema_version": SCHEMA_VERSION,
        "n_files": len(files),
        "total_bytes": sum(f["size"] for f in files),
        "files": files,
    }


def write_manifest(site: Path) -> dict:
    m = build_manifest(site)
    manifest_path(site).write_text(json.dumps(m, indent=1))
    return m


# ------------------------------------------------------------------ safety


@dataclass
class Check:
    ok: bool
    problems: list[str]
    manifest: dict | None


def check_previous(read: Callable[[str], bytes | None]) -> Check:
    """Read the previous publish through ``read(path) -> bytes or None`` and
    verify every file against its manifest entry."""
    raw = read("data/manifest.json")
    if raw is None:
        return Check(False, ["previous manifest missing"], None)
    try:
        man = json.loads(raw)
    except ValueError:
        return Check(False, ["previous manifest is not valid JSON"], None)
    problems = []
    for f in man.get("files", []):
        blob = read(f["path"])
        if blob is None:
            problems.append(f"missing {f['path']}")
        elif len(blob) != f["size"] or hashlib.sha256(blob).hexdigest() != f["sha256"]:
            problems.append(f"checksum mismatch {f['path']}")
    return Check(not problems, problems, man)


def local_reader(site: Path) -> Callable[[str], bytes | None]:
    def read(rel: str) -> bytes | None:
        p = site / rel
        return p.read_bytes() if p.is_file() else None

    return read


def http_reader(base_url: str, timeout: float = 60.0) -> Callable[[str], bytes | None]:
    import httpx

    from mfv.config import USER_AGENT

    client = httpx.Client(
        headers={"User-Agent": USER_AGENT}, timeout=timeout, follow_redirects=True
    )

    def read(rel: str) -> bytes | None:
        r = client.get(base_url.rstrip("/") + "/" + rel)
        return r.content if r.status_code == 200 else None

    return read


def check_shrink(previous: dict, new: dict, latest: date) -> str | None:
    """Refusal reason if the new data is more than 10% smaller than what the
    retention rules keep of the previous data, else None."""
    kept = sum(f["size"] for f in previous["files"] if retained(f["path"], latest))
    if kept and new["total_bytes"] < (1 - SHRINK_LIMIT) * kept:
        return (
            f"new data {new['total_bytes']} bytes is more than {SHRINK_LIMIT:.0%} smaller "
            f"than the retained previous data ({kept} bytes)"
        )
    return None


def check_budget(new: dict, site: Path) -> str | None:
    total = sum(p.stat().st_size for p in site.rglob("*") if p.is_file())
    if total > SITE_BUDGET_BYTES:
        return f"site is {total} bytes, over the {SITE_BUDGET_BYTES} byte budget"
    return None


def publish_local(
    stage: Path,
    target: Path,
    latest: date,
    first: bool = False,
    previous: Callable[[str], bytes | None] | None = None,
) -> dict:
    """Replace the published site folder with the staged one, if the rules allow.

    ``previous`` reads the previous publish (default: the target folder; on the
    hosted runner: the live site over HTTP). ``first`` allows a publish when no
    previous manifest exists at all; a previous manifest that exists but does not
    match its files always stops the publish.
    """
    new = json.loads(manifest_path(stage).read_text())
    prev = check_previous(previous or local_reader(target))
    if prev.manifest is None and not first:
        raise PublishRefusedError("previous state unreadable: " + "; ".join(prev.problems[:5]))
    if prev.manifest is not None:
        if not prev.ok:
            raise PublishRefusedError("previous state unreadable: " + "; ".join(prev.problems[:5]))
        reason = check_shrink(prev.manifest, new, latest)
        if reason:
            raise PublishRefusedError(reason)
    reason = check_budget(new, stage)
    if reason:
        raise PublishRefusedError(reason)
    tmp = target.with_name(target.name + ".new")
    old = target.with_name(target.name + ".old")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(stage, tmp)
    shutil.rmtree(old, ignore_errors=True)
    try:
        if target.exists():
            target.rename(old)
        tmp.rename(target)
    except PermissionError:
        # Another program holds the folder open (Windows refuses the rename):
        # mirror the files in place instead; the manifest is written last.
        if old.exists() and not target.exists():
            old.rename(target)
        mirror(tmp, target)
    shutil.rmtree(old, ignore_errors=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return {"files": new["n_files"], "bytes": new["total_bytes"]}


def mirror(src: Path, dst: Path) -> None:
    """Make ``dst`` an exact copy of ``src``: copy changed files, remove extra
    ones, write the manifest last so readers never see a new manifest with old files."""
    dst.mkdir(parents=True, exist_ok=True)
    manifest = Path("data") / "manifest.json"
    wanted = {p.relative_to(src) for p in src.rglob("*") if p.is_file()}
    for rel in sorted(wanted):
        if rel == manifest:
            continue
        s, d = src / rel, dst / rel
        if d.is_file() and d.stat().st_size == s.stat().st_size and sha256(d) == sha256(s):
            continue
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s, d)
    for p in sorted(dst.rglob("*"), reverse=True):
        rel = p.relative_to(dst)
        if p.is_file() and rel not in wanted:
            p.unlink()
        elif p.is_dir() and not any(p.iterdir()):
            p.rmdir()
    if (src / manifest).exists():
        shutil.copy2(src / manifest, dst / manifest)


def recent_days(latest: date, n: int) -> list[date]:
    return [latest - timedelta(days=i) for i in range(n - 1, -1, -1)]


# ------------------------------------------------------------------ state restore


def restore(read: Callable[[str], bytes | None]) -> dict:
    """Bring the pipeline state back from the previous publish on a fresh runner.

    Restores, only where no local copy exists: the run log, the alert state and
    the per-day score tables (split from the published whole-history tables).
    Every file read is checked against the previous manifest first; a mismatch
    raises, so a run never builds on a damaged state.
    """
    import io

    import pandas as pd

    from mfv.ops import alerts, runlog
    from mfv.pipeline import verify as vf

    prev = check_previous(read)
    if prev.manifest is None:
        return {"restored": [], "reason": "no previous publish"}
    if not prev.ok:
        raise PublishRefusedError("previous state unreadable: " + "; ".join(prev.problems[:5]))
    done = []
    if not runlog.log_path().exists() and (raw := read("data/ops/run_log.json")):
        runlog.log_path().parent.mkdir(parents=True, exist_ok=True)
        with runlog.log_path().open("w") as f:
            for r in json.loads(raw)["records"]:
                f.write(json.dumps(r) + "\n")
        done.append("run_log")
    if not alerts.path().exists() and (raw := read("data/ops/alerts.json")):
        state = json.loads(raw)
        alerts.save({"open": state.get("open", []), "history": state.get("history", [])})
        done.append("alerts")
    # Model registry and the champion's files.
    from mfv.correct import registry

    if not registry.registry_path().exists() and (raw := read("data/model/registry.json")):
        reg = json.loads(raw)
        registry.save(reg)
        champ = (reg.get("champion") or {}).get("version")
        if champ:
            for f in prev.manifest["files"]:
                if f["path"].startswith("data/model/champion/"):
                    dst = registry.model_dir(champ) / Path(f["path"]).name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(read(f["path"]))
        done.append("model")
    # Stored bulletins and the recent corrected forecasts.
    from mfv.pipeline import products

    n_b = n_c = 0
    for f in prev.manifest["files"]:
        rel = f["path"]
        if rel.startswith("data/demo/bulletin/") and rel.split("/")[-1][:4].isdigit():
            dst = products.bulletin_root() / rel.split("/")[-1]
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(read(rel))
                n_b += 1
        elif rel.startswith("data/corrected/"):
            dst = products.corrected_root() / Path(rel).relative_to("data/corrected")
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(read(rel))
                n_c += 1
    done += [f"bulletins:{n_b}", f"corrected_files:{n_c}"]
    for t in vf.TABLES:
        raw = read(f"data/scores/{t}.parquet")
        if raw is None:
            continue
        df = pd.read_parquet(io.BytesIO(raw))
        df["day"] = pd.to_datetime(df["day"])
        n = 0
        for day, g in df.groupby(df["day"].dt.date):
            out = vf.day_outputs(day)[t]
            if not out.exists():
                out.parent.mkdir(parents=True, exist_ok=True)
                g.to_parquet(out, index=False)
                n += 1
        done.append(f"{t}:{n}")
    return {"restored": done}


def download_site(base_url: str, dest: Path | None = None) -> dict:
    """Copy the previous publish (every file in its manifest, checksums verified)
    into the local site folder, so a fresh runner starts from the published state.
    Raises if any file is missing or does not match."""
    import httpx

    from mfv.config import USER_AGENT

    dest = dest or site_dir()
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=120, follow_redirects=True) as c:
        r = c.get(base_url.rstrip("/") + "/data/manifest.json")
        if r.status_code == 404:
            return {"files": 0, "reason": "no previous publish"}
        r.raise_for_status()
        man = r.json()
        for f in man["files"]:
            blob = c.get(base_url.rstrip("/") + "/" + f["path"]).content
            if len(blob) != f["size"] or hashlib.sha256(blob).hexdigest() != f["sha256"]:
                raise PublishRefusedError(
                    f"previous state unreadable: checksum mismatch {f['path']}"
                )
            out = dest / f["path"]
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(blob)
    (dest / "data" / "manifest.json").write_text(json.dumps(man, indent=1))
    return {"files": len(man["files"]), "bytes": man["total_bytes"]}
