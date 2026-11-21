"""The correction model: EMOS baseline and conformalized LightGBM quantiles.

1. EMOS: a normal distribution truncated at zero whose mean is linear in the AI
   and physics forecasts and both ensemble means, and whose variance is linear in
   the ensemble variances; fitted by minimizing CRPS, one fit per lead day.
2. Main model: LightGBM quantile regression at 2.5, 10, 25, 50, 75, 90 and 97.5%
   (one booster per level), sorted so quantiles never cross, then conformal
   calibration of the 50, 80 and 95% central ranges on a separate recent window
   split by whole days.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy import optimize

from mfv.correct import metrics as mt
from mfv.correct.features import CATEGORICAL, FEATURES

SEED = 20260512
LGB_PARAMS = {
    "objective": "quantile",
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_data_in_leaf": 200,
    "feature_fraction": 0.9,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "verbose": -1,
    "seed": SEED,
    "deterministic": True,
    "force_row_wise": True,
    "num_threads": 4,
}
N_ROUNDS = 400
EMOS_MEAN = ("aifs_speed", "ifs_speed", "aifs_ens_mean", "ifs_ens_mean")
EMOS_VAR = ("aifs_ens_var", "ifs_ens_var")


# ------------------------------------------------------------------ EMOS


def _emos_params(theta: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    k = len(EMOS_MEAN)
    return theta[: k + 1], theta[k + 1 :]


def _emos_moments(theta: np.ndarray, x: np.ndarray, s2: np.ndarray):
    beta, gam = _emos_params(theta)
    mu = beta[0] + x @ beta[1:]
    sigma = np.sqrt(gam[0] ** 2 + s2 @ (gam[1:] ** 2))
    return mu, np.maximum(sigma, 1e-3)


def fit_emos(df: pd.DataFrame) -> dict[int, list[float]]:
    """One CRPS-minimizing fit per lead day, on rows with both ensembles."""
    out = {}
    for k, g in df.dropna(subset=[*EMOS_MEAN, *EMOS_VAR]).groupby("lead_day"):
        x = g[list(EMOS_MEAN)].to_numpy(float)
        s2 = g[list(EMOS_VAR)].to_numpy(float)
        y = g["speed"].to_numpy(float)
        theta0 = np.r_[0.0, [0.25] * len(EMOS_MEAN), 1.0, [0.5] * len(EMOS_VAR)]

        def loss(theta, x=x, s2=s2, y=y):
            mu, sigma = _emos_moments(theta, x, s2)
            return float(np.mean(mt.crps_tnorm(mu, sigma, y)))

        res = optimize.minimize(loss, theta0, method="L-BFGS-B")
        out[int(k)] = [float(v) for v in res.x]
    return out


def predict_emos(params: dict[int, list[float]], df: pd.DataFrame) -> np.ndarray:
    q = np.full((len(df), len(mt.LEVELS)), np.nan)
    for k, theta in params.items():
        m = (df["lead_day"] == k).to_numpy()
        sub = df[m]
        ok = sub[[*EMOS_MEAN, *EMOS_VAR]].notna().all(axis=1).to_numpy()
        if not ok.any():
            continue
        mu, sigma = _emos_moments(
            np.asarray(theta),
            sub[list(EMOS_MEAN)].to_numpy(float)[ok],
            sub[list(EMOS_VAR)].to_numpy(float)[ok],
        )
        idx = np.flatnonzero(m)[ok]
        q[idx] = mt.tnorm_quantiles(mu, sigma)
    return q


# ------------------------------------------------------------------ quantile boosting


@dataclass
class CorrectionModel:
    version: str
    train_start: str
    cutoff: str  # last training day
    calib_end: str  # last calibration day; out-of-sample days start after it
    features: list[str]
    boosters: dict[float, lgb.Booster] = field(default_factory=dict)
    offsets: dict[str, float] = field(default_factory=dict)
    emos: dict[int, list[float]] = field(default_factory=dict)
    n_train: int = 0
    n_calib: int = 0

    def raw_quantiles(self, df: pd.DataFrame) -> np.ndarray:
        x = df[self.features]
        q = np.column_stack([self.boosters[lv].predict(x) for lv in mt.LEVELS])
        return np.maximum(mt.sort_quantiles(q), 0.0)

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        """Calibrated quantiles, shape (n, 7), in m/s."""
        return mt.apply_offsets(self.raw_quantiles(df), self.offsets)

    # -------------------------------------------------------------- files

    def save(self, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        for lv, b in self.boosters.items():
            b.save_model(str(folder / f"quantile_{lv:.3f}.txt"))
        meta = {
            "version": self.version,
            "train_start": self.train_start,
            "cutoff": self.cutoff,
            "calib_end": self.calib_end,
            "features": self.features,
            "levels": list(mt.LEVELS),
            "offsets": self.offsets,
            "emos": {str(k): v for k, v in self.emos.items()},
            "n_train": self.n_train,
            "n_calib": self.n_calib,
        }
        (folder / "model.json").write_text(json.dumps(meta, indent=1))
        return folder

    @classmethod
    def load(cls, folder: Path) -> CorrectionModel:
        meta = json.loads((folder / "model.json").read_text())
        boosters = {
            lv: lgb.Booster(model_file=str(folder / f"quantile_{lv:.3f}.txt")) for lv in mt.LEVELS
        }
        return cls(
            version=meta["version"],
            train_start=meta["train_start"],
            cutoff=meta["cutoff"],
            calib_end=meta["calib_end"],
            features=meta["features"],
            boosters=boosters,
            offsets=meta["offsets"],
            emos={int(k): v for k, v in meta["emos"].items()},
            n_train=meta["n_train"],
            n_calib=meta["n_calib"],
        )


def _version(train_start: str, cutoff: str, features: list[str]) -> str:
    h = hashlib.sha256(f"{train_start}|{cutoff}|{','.join(features)}|{N_ROUNDS}".encode())
    return f"{cutoff.replace('-', '')}-{h.hexdigest()[:6]}"


def train(
    table: pd.DataFrame,
    train_start: str,
    cutoff: str,
    calib_end: str,
    features: list[str] | None = None,
) -> CorrectionModel:
    """Train on [train_start, cutoff], calibrate on (cutoff, calib_end], by whole days."""
    features = features or FEATURES
    day = pd.to_datetime(table["day"])
    tr = table[(day >= pd.Timestamp(train_start)) & (day <= pd.Timestamp(cutoff))]
    ca = table[(day > pd.Timestamp(cutoff)) & (day <= pd.Timestamp(calib_end))]
    cats = [c for c in CATEGORICAL if c in features]
    model = CorrectionModel(
        version=_version(train_start, cutoff, features),
        train_start=train_start,
        cutoff=cutoff,
        calib_end=calib_end,
        features=features,
        n_train=len(tr),
        n_calib=len(ca),
    )
    data = lgb.Dataset(
        tr[features], label=tr["speed"], categorical_feature=cats, free_raw_data=False
    )
    for lv in mt.LEVELS:
        model.boosters[lv] = lgb.train(LGB_PARAMS | {"alpha": lv}, data, num_boost_round=N_ROUNDS)
    model.offsets = mt.conformal_offsets(model.raw_quantiles(ca), ca["speed"].to_numpy(float))
    model.emos = fit_emos(tr)
    return model
