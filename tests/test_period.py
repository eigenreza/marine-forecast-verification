import numpy as np
import pandas as pd
import pytest

from mfv.pipeline.period import Selection, period_scores


def _daily(n_days=30, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for d in pd.date_range("2026-01-01", periods=n_days):
        n = int(rng.integers(80, 120))
        for m, rmse in (("aifs", 1.4), ("ifs", 1.7)):
            e = rng.normal(0.1, rmse, n)
            rows.append(
                {
                    "comparison": "global",
                    "obs_set": "main",
                    "day": d,
                    "lead_day": 1,
                    "region": "all",
                    "class_basis": "satellite",
                    "wind_class": "all",
                    "model": m,
                    "n": n,
                    "sum_e": e.sum(),
                    "sum_e2": (e * e).sum(),
                    "sum_abs": np.abs(e).sum(),
                    "n_within": int((np.abs(e) <= 2).sum()),
                    "closest": n / 2,
                    "sum_vec2": 2 * (e * e).sum(),
                    "n_dir": 0,
                    "sum_abs_dir": 0.0,
                    "sum_dir": 0.0,
                }
            )
    return pd.DataFrame(rows)


def test_period_rmse_is_pooled_with_interval():
    daily = _daily()
    out = period_scores(daily, Selection(comparison="global"), n_resamples=300).set_index("model")
    a = daily[daily.model == "aifs"]
    assert out.loc["aifs", "rmse"] == pytest.approx(np.sqrt(a.sum_e2.sum() / a.n.sum()))
    assert out.loc["aifs", "rmse_lo"] < out.loc["aifs", "rmse"] < out.loc["aifs", "rmse_hi"]
    assert out.loc["aifs", "n_days"] == 30 and out.loc["aifs", "n_cells"] == a.n.sum()


def test_clearly_better_forecast_is_flagged():
    out = period_scores(_daily(), Selection(comparison="global"), n_resamples=300).set_index(
        "model"
    )
    assert out.loc["aifs", "skill_vs_ifs_pct"] < 0
    assert out.loc["aifs", "clear_vs_ifs"]
    assert not out.loc["ifs", "clear_vs_ifs"]


def test_too_few_days():
    out = period_scores(_daily(n_days=4), Selection(comparison="global"), n_resamples=50)
    assert out.too_few.all()
