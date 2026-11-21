"""Model registry: champion, challenger and every promotion decision.

The registry is a JSON file published with the data, together with the
champion's model files, so a fresh runner can restore and apply it. MLflow (a
local file store) keeps the experiments during development.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from mfv.config import data_dir

SCHEMA_VERSION = 1
PROMOTE_MIN_GAIN = 0.01  # challenger CRPS at least 1% lower ...
COVERAGE_TOLERANCE = 0.03  # ... and 80% and 95% coverage within 3 points of nominal


def root() -> Path:
    return data_dir() / "work" / "models"


def registry_path() -> Path:
    return root() / "registry.json"


def model_dir(version: str) -> Path:
    return root() / version


def load() -> dict:
    p = registry_path()
    if not p.exists():
        return {
            "schema_version": SCHEMA_VERSION,
            "champion": None,
            "challenger": None,
            "decisions": [],
        }
    return json.loads(p.read_text())


def save(reg: dict) -> None:
    registry_path().parent.mkdir(parents=True, exist_ok=True)
    registry_path().write_text(json.dumps(reg, indent=1))


def champion_model():
    from mfv.correct.model import CorrectionModel

    reg = load()
    if not reg.get("champion"):
        return None
    return CorrectionModel.load(model_dir(reg["champion"]["version"]))


def decide(diff: dict, challenger_cov: dict[str, float]) -> tuple[bool, str]:
    """Promotion rule (D5) from the paired CRPS difference (challenger minus
    champion) and the challenger's coverage on the comparison days."""
    gain_ok = diff["relative"] <= -PROMOTE_MIN_GAIN and diff["diff_hi"] < 0
    cov_ok = all(
        abs(challenger_cov[r] - nominal) <= COVERAGE_TOLERANCE
        for r, nominal in (("80", 0.80), ("95", 0.95))
    )
    if gain_ok and cov_ok:
        return True, "challenger CRPS clearly lower by at least 1% and coverage within limits"
    if not gain_ok:
        return False, "challenger CRPS not clearly lower by at least 1%"
    return False, "challenger coverage outside 3 points of nominal"


def publish_files(out: Path) -> list[Path]:
    """Copy the registry and the champion's files into the published data folder."""
    reg = load()
    out.mkdir(parents=True, exist_ok=True)
    paths = [out / "registry.json"]
    shutil.copy2(registry_path(), paths[0])
    if reg.get("champion"):
        src = model_dir(reg["champion"]["version"])
        dst = out / "champion"
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst)
        paths.append(dst)
    return paths
