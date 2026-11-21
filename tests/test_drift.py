import numpy as np

from mfv.correct import drift


def test_psi_zero_for_same_distribution_and_large_for_a_shift():
    rng = np.random.default_rng(0)
    a = rng.normal(8, 3, 20000)
    assert drift.psi(a, rng.normal(8, 3, 5000)) < 0.02
    shifted = drift.psi(a, rng.normal(11, 3, 5000))
    assert shifted > drift.PSI_ALERT and drift.level(shifted) == "alert"


def test_levels():
    assert drift.level(0.05) == "ok"
    assert drift.level(0.15) == "warning"
    assert drift.level(float("nan")) == "n/a"
