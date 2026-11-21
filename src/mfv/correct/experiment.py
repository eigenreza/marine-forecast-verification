"""Initial champion, training-window test and weekly retraining (rules frozen in D5).

Initial champion: training from 2026-05-12 to the cutoff (last backfill day
minus 42 days), conformal calibration on the next 14 days, test on the 28 days
after that. Training-window test: the same held-out weeks with training from
2025-02-26 plus an "after 12 May 2026" indicator; the longer window is kept only
if its CRPS is clearly lower.

Weekly: a challenger is trained up to the latest day minus 21, calibrated on the
next 7, and compared with the champion on the latest 14 days, which neither
model saw; promotion follows ``registry.decide``.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import pandas as pd

from mfv.correct import evaluate as ev
from mfv.correct import metrics as mt
from mfv.correct import registry
from mfv.correct.features import FEATURES, MODEL_CHANGE, day_rows
from mfv.correct.model import CorrectionModel, predict_emos, train

SHORT_START = "2026-05-12"
LONG_START = "2025-02-26"
WINDOW_FEATURE = "after_change"


def _with_window_feature(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out[WINDOW_FEATURE] = (pd.to_datetime(out["day"]) >= pd.Timestamp(MODEL_CHANGE)).astype(
        np.float32
    )
    return out


def held_out(days: list[date]) -> pd.DataFrame:
    """Every scored row of the held-out days (no sampling)."""
    parts = [day_rows(d) for d in days]
    return pd.concat([p for p in parts if len(p)], ignore_index=True)


def _days(a: date, b: date) -> list[date]:
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


def _mlflow_log(name: str, params: dict, metrics: dict) -> None:
    try:
        import os

        import mlflow

        from mfv.config import data_dir

        os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
        os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
        mlflow.set_tracking_uri((data_dir() / "work" / "mlruns").resolve().as_uri())
        mlflow.set_experiment("correction-model")
        with mlflow.start_run(run_name=name):
            mlflow.log_params({k: str(v) for k, v in params.items()})
            mlflow.log_metrics({k: float(v) for k, v in metrics.items() if np.isfinite(v)})
    except Exception as exc:  # tracking is a development aid, never a failure
        print(f"mlflow logging skipped: {type(exc).__name__}: {exc}")


def evaluation_report(model: CorrectionModel, test: pd.DataFrame) -> dict:
    """Held-out scores by lead day, region and wind class, plus reliability."""
    q = model.predict(test)
    q_emos = predict_emos(model.emos, test)
    stats = pd.concat(
        [
            ev.daily_stats(test, q, "corrected"),
            ev.daily_stats(test, q_emos, "emos"),
            ev.raw_daily(test),
        ],
        ignore_index=True,
    )
    report: dict = {"by_lead": {}, "by_region": {}, "differences": {}}
    for k in (1, 2, 3):
        pdk = ev.per_day(stats[stats.lead_day == k])
        report["by_lead"][str(k)] = {
            m: ev.pooled(pdk, m) for m in ("corrected", "emos", *ev.RAW, *ev.ENSEMBLES)
        }
        diffs = []
        for other in ev.RAW:
            if pdk[pdk.model == other].n.sum():
                diffs.append(ev.paired_difference(pdk, "corrected", other, col="e2"))
        for other in (*ev.ENSEMBLES, "emos"):
            if pdk[pdk.model == other].n.sum():
                diffs.append(ev.paired_difference(pdk, "corrected", other, col="crps"))
        report["differences"][str(k)] = diffs
    for reg, g in stats.groupby("region"):
        pdr = ev.per_day(g[g.lead_day == 1])
        report["by_region"][reg] = {m: ev.pooled(pdr, m) for m in ("corrected", *ev.RAW)}
    sat_class = pd.cut(test["speed"], [0, 5, 10, 15, 20, np.inf], right=False, labels=False)
    report["by_wind_class"] = {}
    for c in range(5):
        m = (sat_class == c).to_numpy() & (test["lead_day"] == 1).to_numpy()
        if m.sum() < 30:
            continue
        sub = test[m]
        st = pd.concat([ev.daily_stats(sub, q[m], "corrected"), ev.raw_daily(sub)])
        report["by_wind_class"][str(c)] = {
            k: ev.pooled(ev.per_day(st), k) for k in ("corrected", *ev.RAW)
        }
    report["reliability"] = ev.reliability(test, q)
    report["coverage"] = mt.coverage(q, test["speed"].to_numpy(float))
    report["n_test"] = len(test)
    return report


def initial_champion(table: pd.DataFrame, last_day: date) -> dict:
    cutoff = last_day - timedelta(days=42)
    calib_end = cutoff + timedelta(days=14)
    test_days = _days(calib_end + timedelta(days=1), last_day)
    test = held_out(test_days)

    short = train(table, SHORT_START, cutoff.isoformat(), calib_end.isoformat())
    long_tab = _with_window_feature(table)
    long = train(
        long_tab, LONG_START, cutoff.isoformat(), calib_end.isoformat(), [*FEATURES, WINDOW_FEATURE]
    )
    test_long = _with_window_feature(test)
    st = pd.concat(
        [
            ev.daily_stats(test, short.predict(test), "short"),
            ev.daily_stats(test_long, long.predict(test_long), "long"),
        ]
    )
    pdw = ev.per_day(st)
    window = ev.paired_difference(pdw, "long", "short", col="crps")
    window |= {
        "short": ev.pooled(pdw, "short"),
        "long": ev.pooled(pdw, "long"),
        "decision": "long" if window["clear"] and window["diff"] < 0 else "short",
    }
    champion = long if window["decision"] == "long" else short
    champ_test = test_long if champion is long else test
    report = evaluation_report(champion, champ_test)

    champion.save(registry.model_dir(champion.version))
    reg = registry.load()
    reg["champion"] = {
        "version": champion.version,
        "train_start": champion.train_start,
        "cutoff": champion.cutoff,
        "calib_end": champion.calib_end,
        "out_of_sample_from": (
            date.fromisoformat(champion.calib_end) + timedelta(days=1)
        ).isoformat(),
        "n_train": champion.n_train,
        "n_calib": champion.n_calib,
        "test": {"start": test_days[0].isoformat(), "end": test_days[-1].isoformat()},
        "scores": report["by_lead"]["1"]["corrected"],
    }
    reg["window_test"] = window
    reg["decisions"].append(
        {
            "kind": "initial",
            "champion": champion.version,
            "window": window["decision"],
            "reason": "initial champion; training window chosen by the frozen window test",
        }
    )
    registry.save(reg)
    (registry.root() / "evaluation_initial.json").write_text(json.dumps(report, indent=1))
    _mlflow_log(
        "initial-champion",
        {
            "version": champion.version,
            "train_start": champion.train_start,
            "cutoff": champion.cutoff,
            "window": window["decision"],
        },
        {
            "crps_lead1": report["by_lead"]["1"]["corrected"]["crps"],
            "rmse_median_lead1": report["by_lead"]["1"]["corrected"]["rmse"],
            "coverage80": report["coverage"]["80"],
            "coverage95": report["coverage"]["95"],
        },
    )
    return {"window": window, "report": report, "version": champion.version}


def leave_one_region_out(
    table: pd.DataFrame, test: pd.DataFrame, champion: CorrectionModel
) -> list[dict]:
    """Diagnostic: train without a region, score on it, compare with the full model."""
    out = []
    for reg in ("north_sea", "norwegian_sea"):
        sub = test[test.region == reg]
        if len(sub) < 1000:
            continue
        m = train(
            table[table.region != reg],
            champion.train_start,
            champion.cutoff,
            champion.calib_end,
            champion.features,
        )
        st = pd.concat(
            [
                ev.daily_stats(sub, m.predict(sub), "without"),
                ev.daily_stats(sub, champion.predict(sub), "with"),
            ]
        )
        pdr = ev.per_day(st)
        d = ev.paired_difference(pdr, "without", "with", col="crps")
        out.append(
            {
                "region": reg,
                "crps_with": ev.pooled(pdr, "with")["crps"],
                "crps_without": ev.pooled(pdr, "without")["crps"],
                "coverage80_without": ev.pooled(pdr, "without")["coverage80"],
            }
            | d
        )
    return out


def weekly_windows(latest: date) -> tuple[date, date, list[date]]:
    """Comparison on the latest 14 days, which neither model saw: the challenger is
    trained up to 21 days before the latest day and calibrated on the 7 days after."""
    comp_days = _days(latest - timedelta(days=13), latest)
    calib_end = comp_days[0] - timedelta(days=1)
    return calib_end - timedelta(days=7), calib_end, comp_days


def weekly(table: pd.DataFrame, latest: date) -> dict:
    """Train a challenger and apply the promotion rule against the champion."""
    reg = registry.load()
    champ = registry.champion_model()
    cutoff, calib_end, comp_days = weekly_windows(latest)
    start = champ.train_start if champ else SHORT_START
    feats = champ.features if champ else FEATURES
    tab = _with_window_feature(table) if WINDOW_FEATURE in feats else table
    chal = train(tab, start, cutoff.isoformat(), calib_end.isoformat(), feats)
    comp = held_out(comp_days)
    if WINDOW_FEATURE in feats:
        comp = _with_window_feature(comp)
    st = [ev.daily_stats(comp, chal.predict(comp), "challenger")]
    if champ is not None:
        st.append(ev.daily_stats(comp, champ.predict(comp), "champion"))
    pdc = ev.per_day(pd.concat(st))
    chal_scores = ev.pooled(pdc, "challenger")
    rec = {
        "kind": "weekly",
        "latest": latest.isoformat(),
        "challenger": chal.version,
        "challenger_scores": chal_scores,
    }
    if champ is None:
        promote, reason = True, "no champion yet"
    else:
        diff = ev.paired_difference(pdc, "challenger", "champion", col="crps")
        promote, reason = registry.decide(
            diff, {r: chal_scores[f"coverage{r}"] for r in ("80", "95")}
        )
        rec |= {
            "champion": champ.version,
            "champion_scores": ev.pooled(pdc, "champion"),
            "difference": diff,
        }
    rec |= {"promoted": promote, "reason": reason}
    chal.save(registry.model_dir(chal.version))
    entry = {
        "version": chal.version,
        "train_start": chal.train_start,
        "cutoff": chal.cutoff,
        "calib_end": chal.calib_end,
        "scores": chal_scores,
    }
    if promote:
        entry["out_of_sample_from"] = (calib_end + timedelta(days=1)).isoformat()
        reg["champion"] = entry
        reg["challenger"] = None
    else:
        reg["challenger"] = entry
    reg["decisions"].append(rec)
    registry.save(reg)
    _mlflow_log(
        f"weekly-{latest}",
        {"challenger": chal.version, "promoted": promote},
        {"crps": chal_scores.get("crps", np.nan)},
    )
    return rec
