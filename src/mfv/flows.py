"""Prefect 3 flows: every pipeline stage, the daily run and the backfill.

Each flow is idempotent: re-running a day replaces that day's outputs exactly.
Tasks retry with growing delays; each stage also writes a run-log record
(``mfv.ops.runlog``) that survives the ephemeral Prefect server of a live run.

Request limits hold per process: at most 2 MET Norway requests and 4 ECMWF
range requests at a time (semaphores in the source clients) and 8 concurrent
dynamical.org chunk reads (zarr async concurrency). The three forecast sources
are ingested side by side, each model of a source one after the other.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from prefect import flow, get_run_logger, task
from prefect.cache_policies import NONE as NO_CACHE
from prefect.task_runners import ThreadPoolTaskRunner

from mfv.ops import runlog

ECMWF_MODELS = ("aifs", "ifs", "aifs_ens", "ifs_ens")
HISTORY_START = date(2025, 2, 26)  # first day of the verified history
PROVISIONAL_DAYS = 3  # the satellite product revises its last days
# Concurrent tasks per flow (DuckDB uses 4 threads each): keeps memory bounded.
MAX_TASKS = 4
LIVE_MEPS_MAX_STEP = 66  # the 3-day product uses the whole MEPS range


class StageError(RuntimeError):
    """A stage finished with failures that a retry may fix."""


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


# ------------------------------------------------------------------ tasks


@task(retries=2, retry_delay_seconds=[120, 600], cache_policy=NO_CACHE)
def ingest_forecast(
    model: str, start: date, end: date, run_id: str, force: bool = False, meps_max_step: int = 48
) -> dict:
    """Ingest runs of one model; days already done are skipped, failed days raise."""
    from mfv.ingest.forecasts import ingest

    with runlog.stage(run_id, "ingest", f"ingest_{model}", start=start, end=end) as c:
        recs = ingest(model, start, end, force=force, meps_max_step=meps_max_step)
        for status in ("ok", "missing", "failed"):
            c[status] = sum(r["status"] == status for r in recs)
        c["bytes"] = sum(r.get("bytes", 0) for r in recs)
        c["sources"] = sorted({r["source"] for r in recs if r.get("source")})
        if c["failed"]:
            raise StageError(f"{model}: {c['failed']} runs failed")
    return c


@task(retries=2, retry_delay_seconds=[300, 900], cache_policy=NO_CACHE)
def ingest_satwind(start: date, end: date, run_id: str, main_only: bool = False) -> dict:
    """Ingest scatterometer days; a period with no dataset readable at all raises."""
    from mfv.ingest.satwind import MAIN_SET, SECONDARY_SET, ingest

    sats = MAIN_SET if main_only else MAIN_SET + SECONDARY_SET
    with runlog.stage(run_id, "ingest", "ingest_satwind", start=start, end=end) as c:
        recs = ingest(start, end, sats)
        c["days_written"] = sum(r["days_written"] for r in recs)
        c["bytes_decoded"] = sum(r["bytes_decoded"] for r in recs)
        main_ok = any(
            v.startswith("ok")
            for r in recs
            for k, v in r["datasets"].items()
            if k.startswith(MAIN_SET)
        )
        if not main_ok:
            raise StageError("no main-set scatterometer dataset could be read")
    return c


@task(retries=1, retry_delay_seconds=60, cache_policy=NO_CACHE)
def collocate(days: list[date], run_id: str, force: bool = False, workers: int = 4) -> dict:
    from mfv.pipeline import collocate as co

    with runlog.stage(run_id, "collocate", "collocate", start=min(days), end=max(days)) as c:
        recs = co.run(days, force=force, workers=workers)
        for status in ("ok", "missing", "failed"):
            c[status] = sum(r["status"] == status for r in recs)
        c["rows"] = sum(r.get("rows", 0) for r in recs)
        if c["failed"]:
            raise StageError(f"collocation failed on {c['failed']} days")
    return c


def _verify_cache_key(_ctx, params: dict) -> str | None:
    """Cache on the collocated file's checksum and the SQL rules, while the
    day's outputs exist; a changed input or rule set gives a new key."""
    from mfv.pipeline import collocate as co
    from mfv.pipeline import verify as vf

    day = params["day"]
    src = co.out_path(day)
    outs = vf.day_outputs(day)
    if not src.exists() or not all(outs[t].exists() for t in vf.TABLES[:3]):
        return None
    return f"verify-day-{day.isoformat()}-{vf.fingerprint(src)}"


@task(cache_key_fn=_verify_cache_key, persist_result=True)
def verify_day(day: date) -> dict:
    from mfv.pipeline import verify as vf

    return vf.verify_day(day)


@task(cache_policy=NO_CACHE)
def combine_scores() -> dict:
    from mfv.pipeline import verify as vf

    return {t: str(p) for t, p in vf.combine().items()}


def verify(days: list[date], run_id: str) -> dict:
    """Daily statistics per day, run concurrently as Prefect tasks (cached while
    the collocated file and the rules are unchanged), then the combined tables.
    Called inside a flow."""
    with runlog.stage(run_id, "verify", "verify", start=min(days), end=max(days)) as c:
        futures = verify_day.map(days)
        # A Prefect cache hit returns the result of the run that computed it.
        recs = [
            f.result() | ({"status": "cached"} if f.state.name == "Cached" else {}) for f in futures
        ]
        for status in ("ok", "cached", "missing"):
            c[status] = sum(r["status"] == status for r in recs)
        combine_scores()
    return c


@task(cache_policy=NO_CACHE)
def correct(days: list[date], run_id: str) -> dict:
    """Apply the champion to collocated rows of its out-of-sample days."""
    from mfv.correct import registry
    from mfv.correct.apply import apply_days

    with runlog.stage(run_id, "correct", "correct", start=min(days), end=max(days)) as c:
        model = registry.champion_model()
        c["champion"] = model.version if model else None
        c.update(apply_days(days, model))
    return c


# ------------------------------------------------------------------ flows


@flow(name="satwind_ingest")
def satwind_ingest_flow(start: date, end: date, run_id: str | None = None) -> dict:
    return ingest_satwind(start, end, run_id or runlog.new_run_id())


@flow(name="ecmwf_ingest")
def ecmwf_ingest_flow(
    start: date, end: date, models: tuple[str, ...] = ECMWF_MODELS, run_id: str | None = None
) -> dict:
    run_id = run_id or runlog.new_run_id()
    return {m: ingest_forecast(m, start, end, run_id) for m in models}


@flow(name="metno_ingest")
def metno_ingest_flow(
    start: date, end: date, max_step: int = 48, run_id: str | None = None
) -> dict:
    return ingest_forecast(
        "meps", start, end, run_id or runlog.new_run_id(), meps_max_step=max_step
    )


@flow(name="collocate", task_runner=ThreadPoolTaskRunner(max_workers=MAX_TASKS))
def collocate_flow(start: date, end: date, force: bool = False, run_id: str | None = None) -> dict:
    return collocate(_days(start, end), run_id or runlog.new_run_id(), force=force)


@flow(name="verify", task_runner=ThreadPoolTaskRunner(max_workers=MAX_TASKS))
def verify_flow(start: date, end: date, run_id: str | None = None) -> dict:
    return verify(_days(start, end), run_id or runlog.new_run_id())


@task(cache_policy=NO_CACHE)
def check_inputs(sat_days: list[date], run_days: list[date], colloc_days: list[date]) -> list[dict]:
    """Quality checks on the inputs this run touched."""
    from mfv.ingest import forecasts as fc
    from mfv.ops import quality

    recs = []
    for d in sat_days:
        recs += quality.satwind_day(d)
    for m in (*ECMWF_MODELS, "meps"):
        done = fc.done_days(m)
        for d in run_days:
            if d.isoformat() in done:
                recs += quality.forecast_run(m, d)
    for d in colloc_days:
        recs += quality.collocated_day(d)
    return recs


@task(cache_policy=NO_CACHE)
def publish_site(
    latest: date,
    days: list[date],
    run_id: str,
    quality_records: list[dict],
    previous_url: str | None = None,
    first: bool = False,
    flow: str = "daily",
) -> dict:
    """Assemble products, demo and operations files, then publish under the safety rules."""
    from mfv import publish as pb
    from mfv.ops import alerts, freshness, quality, report
    from mfv.products import demo

    def demo_step(stage, inp):
        demo.write_all(stage / "data", inp.days, inp.latest)

    def ops_step(stage, inp):
        recs = quality_records + quality.outputs(stage)
        this_run = [r for r in runlog.read() if r.get("run_id") == run_id]
        findings = (
            alerts.from_freshness(freshness.check())
            + alerts.from_quality(recs)
            + alerts.from_stages(this_run)
        )
        alerts.save(alerts.update(alerts.load(), findings))
        report.build(stage / "data" / "ops", recs)

    with runlog.stage(run_id, flow, "publish") as c:
        from mfv.pipeline import products

        stage = pb.assemble(
            pb.Inputs(latest, days),
            extra=[products.products_step, demo_step, ops_step, products.bulletin_step],
        )
        # The previous publish is the local site folder (downloaded first on a fresh runner).
        reader = None
        try:
            res = pb.publish_local(stage, pb.site_dir(), latest, first=first, previous=reader)
        except pb.PublishRefusedError as exc:
            alerts.save(
                alerts.add(
                    alerts.load(),
                    alerts.Finding(
                        "publish:refused",
                        f"Publish refused: {exc}",
                        "The site stays as it was; the next run tries again.",
                    ),
                )
            )
            raise
        c.update(res)
    return res


@task(cache_policy=NO_CACHE)
def corrected_forecast(today: date, run_id: str) -> dict:
    """The corrected 3-day forecast from the latest 00 UTC run."""
    from mfv.pipeline import products

    with runlog.stage(run_id, "daily", "corrected_forecast") as c:
        c.update(products.make_corrected(today))
    return c


def _safe(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # recorded by the stage's run-log record
        return exc


def catch_up_start(sat_end: date, history_start: date, max_days: int = 60) -> date:
    """First satellite day to (re)ingest: the provisional days, or earlier if
    runs were missed (laptop asleep, outage), so a run catches up by itself."""
    start = sat_end - timedelta(days=PROVISIONAL_DAYS - 1)
    latest = _latest_satellite_day(sat_end, history_start)
    if latest is not None and latest + timedelta(days=1) < start:
        start = latest + timedelta(days=1)
    return max(start, sat_end - timedelta(days=max_days - 1), history_start)


def latest_day(today: date) -> date | None:
    """Newest data day before ``today``: the newer of the local satellite files and
    the published site's latest verified day. A fresh runner has no satellite files
    unless it ingested some, but it always has the restored copy of the site."""
    local = _latest_satellite_day(today - timedelta(days=1), HISTORY_START)
    published = _latest_published_day()
    if published is not None:
        published = min(published, today - timedelta(days=1))
    days = [d for d in (local, published) if d is not None]
    return max(days) if days else None


def _latest_published_day() -> date | None:
    import json

    from mfv.config import data_dir

    index = data_dir() / "published" / "site" / "data" / "demo" / "index.json"
    try:
        return date.fromisoformat(json.loads(index.read_text())["latest_day"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _latest_satellite_day(end: date, start: date) -> date | None:
    from mfv.ingest.satwind import day_path

    d = end
    while d >= start:
        if day_path(d).exists():
            return d
        d -= timedelta(days=1)
    return None


@flow(name="daily", task_runner=ThreadPoolTaskRunner(max_workers=MAX_TASKS))
def daily_flow(
    today: date | None = None,
    history_start: date = HISTORY_START,
    previous_url: str | None = None,
    first_publish: bool = False,
) -> dict:
    """The daily run: restore state if the runner is fresh, re-ingest the last
    satellite days (provisional) and the forecast runs that verify them, collocate,
    verify, check, then publish data and demo files together."""
    import time

    log = get_run_logger()
    t0 = time.time()
    started = runlog.now()
    today = today or datetime.now(UTC).date()
    run_id = runlog.new_run_id()
    out: dict = {"run_id": run_id, "today": today.isoformat()}
    if previous_url:
        from mfv import publish as pb

        with runlog.stage(run_id, "daily", "restore") as c:
            # A fresh runner: copy the previous publish (checksums verified), then
            # restore the pipeline state from that local copy.
            c.update(pb.download_site(previous_url))
            c.update(pb.restore(pb.local_reader(pb.site_dir())))

    sat_end = today - timedelta(days=1)
    sat_start = catch_up_start(sat_end, history_start)
    run_start = sat_start - timedelta(days=2)  # lead day 3 of the first satellite day
    out["satellite_days"] = [sat_start.isoformat(), sat_end.isoformat()]

    sat = ingest_satwind.submit(sat_start, sat_end, run_id)
    meps = ingest_forecast.submit(
        "meps", run_start, today, run_id, meps_max_step=LIVE_MEPS_MAX_STEP
    )
    ecmwf = {m: ingest_forecast.submit(m, run_start, today, run_id) for m in ECMWF_MODELS}
    results = {"satwind": sat, "meps": meps} | ecmwf
    for k, fut in results.items():
        out[k] = fut.result(raise_on_failure=False)

    history = _days(history_start, sat_end)
    # Satellite days just rewritten are newer than their collocations, and runs
    # that arrived late are picked up: `collocate.todo` finds both.
    # A failing stage is recorded (run log, alert) and the run goes on, so the
    # operations data still reaches the site; the stage outputs of the previous
    # successful run stay in place.
    out["collocate"] = _safe(collocate, history, run_id)
    out["correct"] = _safe(correct, history, run_id)
    out["verify"] = _safe(verify, history, run_id)
    out["corrected_forecast"] = _safe(corrected_forecast, today, run_id)
    qrecs = check_inputs(
        _days(sat_start, sat_end), _days(run_start, today), _days(sat_start, sat_end)
    )

    failed = [k for k, v in out.items() if isinstance(v, BaseException)]
    runlog.append(
        {
            "run_id": run_id,
            "flow": "daily",
            "stage": "daily",
            "started": started,
            "ended": runlog.now(),
            "seconds": round(time.time() - t0, 1),
            "status": "failed" if failed else "ok",
            "counts": {"failed_stages": failed},
        }
    )
    latest = _latest_satellite_day(sat_end, history_start)
    if latest is not None:
        out["publish"] = publish_site(
            latest, _days(history_start, latest), run_id, qrecs, previous_url, first_publish
        )
    if failed:
        log.error("stages with failures: %s", failed)
        raise StageError(f"stages with failures: {failed}")
    return out


@flow(name="backfill", task_runner=ThreadPoolTaskRunner(max_workers=MAX_TASKS))
def backfill_flow(start: date, end: date, workers: int = 4) -> dict:
    """Replay the history: ingest every source, then collocate and verify every day."""
    run_id = runlog.new_run_id()
    out = {
        "satwind": ingest_satwind(start, end, run_id),
        "meps": ingest_forecast("meps", start - timedelta(days=2), end, run_id),
    }
    for m in ECMWF_MODELS:
        out[m] = ingest_forecast(m, start - timedelta(days=2), end, run_id)
    out["collocate"] = collocate(_days(start, end), run_id, workers=workers)
    out["correct"] = correct(_days(start, end), run_id)
    out["verify"] = verify(_days(start, end), run_id)
    return out


@task(cache_policy=NO_CACHE)
def update_training_table(latest: date, run_id: str, cap: int = 1500) -> dict:
    """Add the days that are missing from the training table (seeded sample)."""
    import pandas as pd

    from mfv.correct import features as ft

    with runlog.stage(run_id, "weekly", "training_table") as c:
        path = ft.training_path()
        table = pd.read_parquet(path) if path.exists() else None
        have = set(pd.to_datetime(table["day"]).dt.date) if table is not None else set()
        start = ft.MODEL_CHANGE if table is None else min(have)
        new_days = [
            d for d in _days(start, latest - timedelta(days=PROVISIONAL_DAYS)) if d not in have
        ]
        parts = [ft.day_rows(d, cap) for d in new_days]
        parts = [p for p in parts if len(p)]
        if parts:
            table = (
                pd.concat([table, *parts], ignore_index=True)
                if table is not None
                else pd.concat(parts)
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            table.to_parquet(path, index=False, compression="zstd")
        c["added_days"] = len(parts)
        c["rows"] = 0 if table is None else len(table)
    return c


@task(cache_policy=NO_CACHE)
def retrain(latest: date, run_id: str) -> dict:
    import pandas as pd

    from mfv.correct import experiment, features

    with runlog.stage(run_id, "weekly", "retrain") as c:
        table = pd.read_parquet(features.training_path())
        rec = experiment.weekly(table, latest)
        c.update({k: rec[k] for k in ("challenger", "promoted", "reason")})
    return rec


@task(cache_policy=NO_CACHE)
def drift_report(latest: date, run_id: str) -> dict:
    import json

    import pandas as pd

    from mfv.config import data_dir
    from mfv.correct import drift, features, registry

    with runlog.stage(run_id, "weekly", "drift") as c:
        reg = registry.load()
        table = pd.read_parquet(features.training_path())
        champ = reg.get("champion") or {}
        day = pd.to_datetime(table["day"])
        train_rows = table[
            (day >= pd.Timestamp(champ.get("train_start", "2026-05-12")))
            & (day <= pd.Timestamp(champ.get("cutoff", latest.isoformat())))
        ]
        dc_path = data_dir() / "work" / "scores" / "daily_corrected.parquet"
        dc = pd.read_parquet(dc_path) if dc_path.exists() else None
        rep = drift.report(train_rows, latest, dc)
        (registry.root() / "drift.json").write_text(json.dumps(rep, indent=1))
        c["inputs_alert"] = sum(i["level"] == "alert" for i in rep["inputs"])
        c["skill"] = rep["skill"]["status"]
    return rep


@flow(name="weekly", task_runner=ThreadPoolTaskRunner(max_workers=MAX_TASKS))
def weekly_flow(today: date | None = None, previous_url: str | None = None) -> dict:
    """Weekly: extend the training table, train a challenger, apply the promotion
    rule, write the drift report, re-apply the champion and publish."""
    today = today or datetime.now(UTC).date()
    run_id = runlog.new_run_id()
    if previous_url:
        from mfv import publish as pb

        with runlog.stage(run_id, "weekly", "restore") as c:
            # A fresh runner: copy the previous publish (checksums verified), then
            # restore the pipeline state from that local copy.
            c.update(pb.download_site(previous_url))
            c.update(pb.restore(pb.local_reader(pb.site_dir())))
    from mfv.correct.features import training_path

    if previous_url and not training_path().exists():
        # The training table lives only in the Actions cache; without it the
        # champion stays until the table is restored (seed workflow, state_only).
        raise StageError("Training table is missing; restore it before weekly training")
    latest = latest_day(today)
    if latest is None:
        raise StageError("No published or local data day found to train on")
    out = {"run_id": run_id}
    out["training_table"] = update_training_table(latest, run_id)
    out["retrain"] = retrain(latest, run_id)
    out["drift"] = drift_report(latest, run_id)
    history = _days(HISTORY_START, latest)
    out["correct"] = correct(history, run_id)
    out["verify"] = verify(history, run_id)
    out["publish"] = publish_site(latest, history, run_id, [], previous_url, flow="weekly")
    return out
