from datetime import date

import pandas as pd

from mfv.pipeline import collocate as co


def test_expected_inputs_follow_lead_days_and_meps_range():
    available = {m: set() for m in co.MODELS}
    available["aifs"] = {"2026-03-10", "2026-03-09", "2026-03-08"}
    available["meps"] = {"2026-03-10", "2026-03-09", "2026-03-08"}
    available["ifs"] = {"2026-03-10", "2026-03-08"}  # run of 9 March missing
    exp = co.expected_inputs(date(2026, 3, 10), available)
    assert exp["aifs"] == [1, 2, 3]
    assert exp["ifs"] == [1, 3]
    assert exp["meps"] == [1, 2]  # MEPS takes part in lead days 1 and 2 only
    assert exp["ifs_ens"] == []


def test_inputs_used_reads_the_collocated_columns():
    nan = float("nan")
    res = pd.DataFrame(
        {
            "lead_day": [1, 2, 3],
            "aifs_speed": [5.0, 6.0, 7.0],
            "ifs_speed": [5.0, nan, 7.0],
            "meps_speed": [5.0, 6.0, nan],
            "aifs_ens_n": [50, 50, 50],
            "ifs_ens_n": [0, 0, 51],
        }
    )
    used = co.inputs_used(res)
    assert used == {
        "aifs": [1, 2, 3],
        "ifs": [1, 3],
        "meps": [1, 2],
        "aifs_ens": [1, 2, 3],
        "ifs_ens": [3],
    }
