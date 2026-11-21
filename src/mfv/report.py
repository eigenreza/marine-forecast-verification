"""Frozen results and the generated parts of the README.

Every number in the README comes from ``docs/results/frozen.json``, which this
module computes from the score tables over the frozen evaluation period. The
README's generated blocks sit between ``<!-- generated:NAME -->`` markers; CI
regenerates them from the committed JSON and fails if they differ.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from mfv.config import data_dir

FROZEN_START = date(2025, 2, 26)
FROZEN_END = date(2026, 11, 20)
ROOT = Path(__file__).resolve().parents[2]
FROZEN = ROOT / "docs" / "results" / "frozen.json"
README = ROOT / "README.md"
NAMES = {
    "aifs": "AI (ECMWF AIFS)",
    "ifs": "Physics (ECMWF IFS)",
    "meps": "Regional (MET Norway MEPS)",
    "corrected": "Corrected",
    "aifs_ens": "AI ensemble (AIFS ENS)",
    "ifs_ens": "Physics ensemble (IFS ENS)",
    "emos": "EMOS baseline",
}
SHORT = {"aifs": "AI forecast", "ifs": "physics forecast", "meps": "regional forecast"}
REGIONS = {
    "north_sea": "North Sea",
    "norwegian_sea": "Norwegian Sea",
    "skagerrak": "Skagerrak",
    "coastal_waters": "Coastal waters",
}


def _r(x, nd=2):
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def crps_estimator_ratio(n: int = 400_000, seed: int = 20260512) -> float:
    """Mean 7-level quantile CRPS over the true CRPS, calibrated normal (simulation)."""
    from scipy import stats

    from mfv.correct import metrics as mt

    rng = np.random.default_rng(seed)
    y = rng.normal(10, 1, n)
    q = np.tile(stats.norm.ppf(mt.LEVELS, 10, 1), (n, 1))
    return float(mt.crps_quantiles(q, y).mean() / (1 / np.sqrt(np.pi)))


def build() -> dict:
    from mfv.pipeline import period

    scores = data_dir() / "work" / "scores"
    daily = pd.read_parquet(scores / "daily_stats.parquet")
    ens = pd.read_parquet(scores / "daily_ensemble.parquet")
    for t in (daily, ens):
        t["day"] = pd.to_datetime(t["day"])
    s, e = FROZEN_START, FROZEN_END

    def table(sel):
        t = period.period_scores(daily, sel, s, e)
        return [
            {
                "forecast": r.model,
                "rmse": _r(r.rmse),
                "rmse_lo": _r(r.rmse_lo),
                "rmse_hi": _r(r.rmse_hi),
                "bias": _r(r.bias),
                "within2": _r(r.within2, 3),
                "closest": _r(r.closest, 3),
                "skill_pct": _r(r.get("skill_vs_ifs_pct"), 1),
                "skill_lo": _r(r.get("skill_lo"), 1),
                "skill_hi": _r(r.get("skill_hi"), 1),
                "clear": bool(r.get("clear_vs_ifs", False)),
                "n": int(r.n_cells),
                "n_days": int(r.n_days),
                "too_few": bool(r.too_few),
            }
            for _, r in t.iterrows()
        ]

    out: dict = {
        "period": {"start": s.isoformat(), "end": e.isoformat()},
        "by_lead": {},
        "by_region": {},
        "ensembles": [],
    }
    for k in (1, 2, 3):
        comp = "regional" if k <= 2 else "global"
        out["by_lead"][str(k)] = {
            "comparison": comp,
            "rows": table(period.Selection(comp, lead_day=k)),
        }
    for reg in REGIONS:
        for obs_set in ("main", "near_coast"):
            rows = table(period.Selection("regional", obs_set=obs_set, lead_day=1, region=reg))
            out["by_region"][f"{reg}:{obs_set}"] = rows
    for k in (1, 2, 3):
        t = period.ensemble_scores(ens, k, start=s, end=e)
        for _, r in t.iterrows():
            out["ensembles"].append(
                {
                    "forecast": r.model,
                    "lead_day": k,
                    "crps": _r(r.crps, 3),
                    "crps_lo": _r(r.crps_lo, 3),
                    "crps_hi": _r(r.crps_hi, 3),
                    "spread_error_ratio": _r(r.spread_error_ratio, 2),
                    "n": int(r.n_cells),
                    "n_days": int(r.n_days),
                    "start": r.start,
                }
            )
    reg_path = data_dir() / "work" / "models" / "registry.json"
    ev_path = data_dir() / "work" / "models" / "evaluation_initial.json"
    if reg_path.exists() and ev_path.exists():
        reg = json.loads(reg_path.read_text())
        ev = json.loads(ev_path.read_text())
        champ = reg["champion"]
        out["corrected"] = {
            "version": champ["version"],
            "train_start": champ["train_start"],
            "cutoff": champ["cutoff"],
            "calib_end": champ["calib_end"],
            "test": champ["test"],
            "window_test": {
                k: reg["window_test"][k] for k in ("decision", "diff", "diff_lo", "diff_hi")
            }
            | {
                "short_crps": reg["window_test"]["short"]["crps"],
                "long_crps": reg["window_test"]["long"]["crps"],
            },
            "by_lead": {
                k: {
                    m: {kk: _r(vv, 3) if isinstance(vv, float) else vv for kk, vv in v.items()}
                    for m, v in d.items()
                    if v
                }
                for k, d in ev["by_lead"].items()
            },
            "differences": ev["differences"],
            "coverage": {k: _r(v, 3) for k, v in ev["coverage"].items()},
            "reliability": ev["reliability"],
        }
    loro = data_dir() / "work" / "models" / "loro.json"
    if loro.exists():
        keep = (
            "region",
            "crps_with",
            "crps_without",
            "diff",
            "diff_lo",
            "diff_hi",
            "clear",
            "coverage80_without",
        )
        out["leave_one_region_out"] = [
            {k: _r(v, 3) if isinstance(v, float) else v for k, v in r.items() if k in keep}
            for r in json.loads(loro.read_text())
        ]
    out["crps_estimator_ratio"] = _r(crps_estimator_ratio(), 3)
    return out


def write_frozen() -> Path:
    FROZEN.parent.mkdir(parents=True, exist_ok=True)
    FROZEN.write_text(json.dumps(build(), indent=1) + "\n")
    return FROZEN


# ------------------------------------------------------------------ rendering


def _fmt_day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b %Y}"


def _interval(r, key="rmse"):
    return f"{r[key]:.2f} ({r[key + '_lo']:.2f} to {r[key + '_hi']:.2f})"


def answer(f: dict) -> str:
    p = f["period"]
    lead1 = sorted(f["by_lead"]["1"]["rows"], key=lambda r: r["rmse"])
    best, ifs = lead1[0], next(r for r in lead1 if r["forecast"] == "ifs")
    lines = [
        f"Over {_fmt_day(p['start'])} to {_fmt_day(p['end'])} ({best['n_days']} days, "
        f"{best['n']:,} satellite measurements per forecast, 1 day ahead):",
        "",
    ]
    ai = {
        k: next(r for r in f["by_lead"][k]["rows"] if r["forecast"] == "aifs")
        for k in ("1", "2", "3")
    }
    clear = [k for k, r in ai.items() if r["clear"] and r["skill_pct"] < 0]
    lines.append(
        f"- **Lowest typical error, 1 day ahead:** the {SHORT[best['forecast']]}, "
        f"{best['rmse']:.2f} m/s, against {ifs['rmse']:.2f} m/s for the physics forecast."
    )
    lines.append(
        "- **AI against physics at sea:** the AI forecast's typical error relative to the physics "
        "forecast is "
        + ", ".join(f"{ai[k]['skill_pct']:+.1f}% on lead day {k}" for k in ai)
        + (
            f"; clear on lead day{'s' if len(clear) > 1 else ''} {', '.join(clear)}."
            if clear
            else "; no difference is clear."
        )
    )
    e1 = [r for r in f["ensembles"] if r["lead_day"] == 1]
    if e1:
        lines.append(
            "- **Ensembles, 1 day ahead:** spread-to-error ratio "
            + ", ".join(f"{NAMES[r['forecast']]} {r['spread_error_ratio']:.2f}" for r in e1)
            + " (1 is well calibrated; below 1 means the ensemble is too confident)."
        )
    c = f.get("corrected")
    if c:
        cl = c["by_lead"]["1"]
        raw_best = min(("aifs", "ifs", "meps"), key=lambda m: cl[m]["rmse"])
        lines.append(
            f"- **Corrected forecast** (held-out {_fmt_day(c['test']['start'])} to "
            f"{_fmt_day(c['test']['end'])}, 1 day ahead): typical error {cl['corrected']['rmse']:.2f} m/s "
            f"against {cl[raw_best]['rmse']:.2f} m/s for the best raw forecast; its 80% and 95% ranges held "
            f"{round(100 * c['coverage']['80'])} and {round(100 * c['coverage']['95'])} times in 100."
        )
    return "\n".join(lines)


def results_tables(f: dict) -> str:
    out = []
    for k in ("1", "2", "3"):
        b = f["by_lead"][k]
        out += [
            f"**Lead day {k}** ({'with the regional forecast' if b['comparison'] == 'regional' else 'global forecasts'}, "
            "same satellite cells for every forecast; typical error with 95% interval)",
            "",
            "| Forecast | Typical error (m/s) | Bias (m/s) | Within 2 m/s | Closest | Skill vs physics (negative is better) | Measurements |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in sorted(b["rows"], key=lambda r: ("aifs", "ifs", "meps").index(r["forecast"])):
            skill = (
                "reference"
                if r["forecast"] == "ifs"
                else f"{r['skill_pct']:+.1f}%{' (clear)' if r['clear'] else ''}"
            )
            out.append(
                f"| {NAMES[r['forecast']]} | {_interval(r)} | {r['bias']:+.2f} | {round(100 * r['within2'])} of 100 "
                f"| {round(100 * r['closest'])} of 100 | {skill} | {r['n']:,} |"
            )
        out.append("")
    out += [
        "**By region, 1 day ahead** (typical error, m/s)",
        "",
        "| Region | AI | Physics | Regional | Measurements |",
        "|---|---|---|---|---|",
    ]
    for key, rows in f["by_region"].items():
        reg, obs_set = key.split(":")
        if obs_set == "near_coast" and reg not in ("skagerrak", "coastal_waters"):
            continue
        by = {r["forecast"]: r for r in rows}
        if not by or all(r["too_few"] for r in rows):
            vals = ["too few to tell"] * 3
            n = rows[0]["n"] if rows else 0
        else:
            vals = [f"{by[m]['rmse']:.2f}" if m in by else "n/a" for m in ("aifs", "ifs", "meps")]
            n = max(r["n"] for r in rows)
        label = REGIONS[reg] + (" (near-coast set)" if obs_set == "near_coast" else "")
        out.append(f"| {label} | {' | '.join(vals)} | {n:,} |")
    out += [
        "",
        "**Ensembles** (CRPS in m/s with 95% interval; lower is better)",
        "",
        "| Ensemble | Lead day | CRPS | Spread / error | Measurements |",
        "|---|---|---|---|---|",
    ]
    for r in f["ensembles"]:
        out.append(
            f"| {NAMES[r['forecast']]} | {r['lead_day']} | {r['crps']:.3f} ({r['crps_lo']:.3f} to "
            f"{r['crps_hi']:.3f}) | {r['spread_error_ratio']:.2f} | {r['n']:,} |"
        )
    c = f.get("corrected")
    if c:
        out += [
            "",
            f"**Corrected forecast, held-out days {_fmt_day(c['test']['start'])} to {_fmt_day(c['test']['end'])}** "
            f"(trained to {_fmt_day(c['cutoff'])}, calibrated to {_fmt_day(c['calib_end'])})",
            "",
            "| Lead day | Forecast | CRPS (m/s) | Typical error of median or forecast (m/s) |",
            "|---|---|---|---|",
        ]
        for k, d in c["by_lead"].items():
            for m in ("corrected", "emos", "aifs", "ifs", "meps", "aifs_ens", "ifs_ens"):
                if m not in d:
                    continue
                crps = d[m].get("crps")
                out.append(
                    f"| {k} | {NAMES[m]} | {'' if crps is None else f'{crps:.3f}'} | {d[m]['rmse']:.2f} |"
                )
        out += [
            "",
            f"Coverage of the stated ranges (all lead days): 50% range {round(100 * c['coverage']['50'])} of 100, "
            f"80% range {round(100 * c['coverage']['80'])} of 100, 95% range {round(100 * c['coverage']['95'])} of 100. "
            f"The corrected forecast's CRPS comes from its 7 quantiles, which reads about "
            f"{round(100 * (1 - f['crps_estimator_ratio']))}% lower than a full CRPS of the same forecast.",
        ]
    lo = f.get("leave_one_region_out")
    if lo:
        out += [
            "",
            "Leave-one-region-out diagnostic (trained without the region, scored on it, held-out days, "
            "all lead days):",
            "",
            "| Region | CRPS with | CRPS without | Difference (95% interval) | 80% range holds, without |",
            "|---|---|---|---|---|",
        ]
        for r in lo:
            out.append(
                f"| {REGIONS[r['region']]} | {r['crps_with']:.3f} | {r['crps_without']:.3f} | "
                f"{r['diff']:+.3f} ({r['diff_lo']:+.3f} to {r['diff_hi']:+.3f}){' clear' if r['clear'] else ''} | "
                f"{round(100 * r['coverage80_without'])} of 100 |"
            )
    return "\n".join(out)


BLOCK = re.compile(r"(<!-- generated:(\w+) -->\n)(.*?)(<!-- /generated:\2 -->)", re.S)


def render_readme(text: str, f: dict) -> str:
    blocks = {"answer": answer(f), "results": results_tables(f)}
    return BLOCK.sub(lambda m: m.group(1) + blocks[m.group(2)] + "\n" + m.group(4), text)


def update_readme() -> bool:
    f = json.loads(FROZEN.read_text())
    old = README.read_text(encoding="utf-8")
    new = render_readme(old, f)
    README.write_text(new, encoding="utf-8")
    return new != old


def check_readme() -> bool:
    f = json.loads(FROZEN.read_text())
    text = README.read_text(encoding="utf-8")
    return render_readme(text, f) == text
