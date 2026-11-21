"""Command line interface: `mfv <command>`."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import typer

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Marine forecast verification.")


def _date(value: str) -> date:
    return date.fromisoformat(value)


@app.command("ingest-forecasts")
def ingest_forecasts(
    model: str = typer.Option(..., help="aifs, ifs, aifs_ens, ifs_ens or meps"),
    start: str = typer.Option(..., help="first run date, YYYY-MM-DD"),
    end: str = typer.Option(..., help="last run date, YYYY-MM-DD"),
    force: bool = typer.Option(False, help="re-ingest days already done"),
    meps_max_step: int = typer.Option(
        48, help="last MEPS step in hours (66 for the 3-day product)"
    ),
) -> None:
    """Ingest 00 UTC forecast runs into the local Zarr cube of a model."""
    from mfv.ingest.forecasts import ingest

    def show(rec: dict) -> None:
        typer.echo(
            f"{rec['model']} {rec['day']} {rec['status']} "
            f"{rec.get('bytes', 0) / 1e6:.1f} MB {rec['seconds']} s",
        )

    recs = ingest(
        model, _date(start), _date(end), force=force, progress=show, meps_max_step=meps_max_step
    )
    bad = [r for r in recs if r["status"] == "failed"]
    typer.echo(f"done: {len(recs)} days, {len(bad)} failed")
    raise typer.Exit(1 if bad else 0)


@app.command("ingest-satwind")
def ingest_satwind(
    start: str = typer.Option(..., help="first satellite day, YYYY-MM-DD"),
    end: str = typer.Option(..., help="last satellite day, YYYY-MM-DD"),
    main_only: bool = typer.Option(False, help="only Metop-B and Metop-C ASCAT"),
) -> None:
    """Ingest scatterometer winds into one GeoParquet file per day."""
    from mfv.ingest.satwind import MAIN_SET, SECONDARY_SET, ingest

    sats = MAIN_SET if main_only else MAIN_SET + SECONDARY_SET
    for rec in ingest(_date(start), _date(end), sats):
        typer.echo(
            f"{rec['start']}..{rec['end']} days {rec['days_written']} {rec['seconds']} s {rec['datasets']}"
        )


@app.command("crosscheck")
def crosscheck(
    runs: list[str] = typer.Argument(..., help="run dates YYYY-MM-DD"),
    out: Path = typer.Option(Path("data/work/checks/zarr_vs_grib2.json")),
) -> None:
    """Compare the dynamical.org Zarr copies with ECMWF GRIB2 open data."""
    from datetime import datetime

    from mfv.checks.crosscheck import run_crosscheck

    res = run_crosscheck([datetime.fromisoformat(r) for r in runs], out)
    typer.echo(
        f"all within tolerance: {res['all_within_tolerance']}; max abs diff {res['max_abs_diff']:.4f} m/s"
    )
    raise typer.Exit(0 if res["all_within_tolerance"] else 1)


@app.command("collocate")
def collocate(
    start: str = typer.Option(..., help="first satellite day, YYYY-MM-DD"),
    end: str = typer.Option(..., help="last satellite day, YYYY-MM-DD"),
    force: bool = typer.Option(False, help="redo days that are already up to date"),
    workers: int = typer.Option(4, help="parallel processes"),
) -> None:
    """Match every satellite cell with every forecast (one GeoParquet file per day)."""
    from mfv.ingest.forecasts import days
    from mfv.pipeline.collocate import run

    def show(rec: dict) -> None:
        typer.echo(
            f"{rec['day']} {rec['status']} {rec.get('rows', 0)} rows {rec.get('seconds', '')} s"
        )

    recs = run(days(_date(start), _date(end)), force=force, workers=workers, progress=show)
    bad = [r for r in recs if r["status"] == "failed"]
    typer.echo(f"done: {len(recs)} days, {len(bad)} failed")
    raise typer.Exit(1 if bad else 0)


@app.command("verify")
def verify() -> None:
    """Daily sufficient statistics for every comparison, set, region and wind class."""
    from mfv.pipeline.verify import run

    for name, path in run().items():
        typer.echo(f"{name}: {path}")


@app.command("daily")
def daily(
    today: str = typer.Option("", help="run as if on this UTC date, YYYY-MM-DD (default: today)"),
    previous_url: str = typer.Option(
        "", help="URL of the published site to start from (a fresh runner); empty: local state"
    ),
    first_publish: bool = typer.Option(False, help="allow a publish when no previous one exists"),
) -> None:
    """The daily run through the Prefect flows."""
    from mfv.flows import daily_flow

    daily_flow(
        today=_date(today) if today else None,
        previous_url=previous_url or None,
        first_publish=first_publish,
    )


@app.command("report")
def report_cmd(
    recompute: bool = typer.Option(True, help="recompute docs/results/frozen.json from the scores"),
) -> None:
    """Frozen-period results and the generated blocks of the README."""
    from mfv import report

    if recompute:
        typer.echo(f"wrote {report.write_frozen()}")
    typer.echo("README updated" if report.update_readme() else "README unchanged")


@app.command("check-readme")
def check_readme() -> None:
    """Fail if the README's generated blocks differ from docs/results/frozen.json."""
    from mfv import report

    ok = report.check_readme()
    typer.echo(
        "README matches the frozen results" if ok else "README differs from the frozen results"
    )
    raise typer.Exit(0 if ok else 1)


@app.command("agent-eval")
def agent_eval(
    live: bool = typer.Option(False, help="ask the live language model and record its messages"),
) -> None:
    """Score the question box on its 30 evaluation questions (recorded responses by default)."""
    from mfv import secrets
    from mfv.api import agent, evaluation

    chat = agent.groq_chat(secrets.require("LLM_API_KEY")) if live else None
    s = evaluation.run(chat)
    typer.echo(
        f"{s['correct']} of {s['questions']} correct: data questions {s['data_questions_correct']} "
        f"of {s['data_questions']}, refusals {s['refusals_correct']} of {s['refusal_questions']}"
    )
    if live:
        typer.echo(f"wrote {evaluation.write_result(s)}")


@app.command("weekly")
def weekly(
    today: str = typer.Option("", help="run as if on this UTC date, YYYY-MM-DD (default: today)"),
    previous_url: str = typer.Option("", help="URL of the published site to start from"),
) -> None:
    """Weekly: retrain a challenger, apply the promotion rule, drift report, publish."""
    from mfv.flows import weekly_flow

    weekly_flow(today=_date(today) if today else None, previous_url=previous_url or None)


@app.command("backfill")
def backfill(
    start: str = typer.Option(..., help="first satellite day, YYYY-MM-DD"),
    end: str = typer.Option(..., help="last satellite day, YYYY-MM-DD"),
    workers: int = typer.Option(4, help="parallel collocation processes"),
) -> None:
    """Replay the history day by day through ingest, collocation and verification."""
    from mfv.flows import backfill_flow

    backfill_flow(_date(start), _date(end), workers=workers)


if __name__ == "__main__":
    app()
