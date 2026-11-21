"""Leave-one-region-out diagnostic for the champion (writes data/work/models/loro.json).

Usage: python -m mfv.correct.loro
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import pandas as pd

from mfv.correct import experiment, features, registry
from mfv.correct.experiment import _with_window_feature


def main() -> list[dict]:
    reg = registry.load()
    champ = registry.champion_model()
    test = reg["champion"]["test"]
    days = [
        date.fromisoformat(test["start"]) + timedelta(days=i)
        for i in range(
            (date.fromisoformat(test["end"]) - date.fromisoformat(test["start"])).days + 1
        )
    ]
    table = pd.read_parquet(features.training_path())
    held = experiment.held_out(days)
    if experiment.WINDOW_FEATURE in champ.features:
        table, held = _with_window_feature(table), _with_window_feature(held)
    out = experiment.leave_one_region_out(table, held, champ)
    (registry.root() / "loro.json").write_text(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    for r in main():
        print(r["region"], round(r["crps_with"], 3), round(r["crps_without"], 3), r["clear"])
