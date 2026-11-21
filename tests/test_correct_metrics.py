import numpy as np
import pytest
from scipy import integrate, stats

from mfv.correct import metrics as mt


def _crps_numeric(cdf, y, lo=0.0, hi=80.0):
    f = lambda x: (cdf(x) - (x >= y)) ** 2  # noqa: E731
    a, _ = integrate.quad(f, lo, y, limit=200)
    b, _ = integrate.quad(f, y, hi, limit=200)
    return a + b


@pytest.mark.parametrize(("mu", "sigma", "y"), [(8.0, 2.0, 7.0), (1.0, 2.5, 0.3), (3.0, 1.0, 9.0)])
def test_crps_truncated_normal_matches_numeric_integral(mu, sigma, y):
    a = (0 - mu) / sigma
    dist = stats.truncnorm(a, np.inf, loc=mu, scale=sigma)
    expect = _crps_numeric(dist.cdf, y)
    got = mt.crps_tnorm(np.array([mu]), np.array([sigma]), np.array([y]))[0]
    assert got == pytest.approx(expect, rel=1e-4)


def test_quantile_crps_is_twice_the_trapezoid_of_quantile_scores():
    levels = np.array(mt.LEVELS)
    q = np.array([[4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]])
    y = np.array([6.5])
    qs = (np.where(y[:, None] < q, 1.0, 0.0) - levels) * (q - y[:, None])
    expect = 2 * np.trapezoid(qs[0], levels)
    assert mt.crps_quantiles(q, y)[0] == pytest.approx(expect)


def test_quantile_crps_close_to_true_crps_for_a_normal():
    rng = np.random.default_rng(1)
    mu, sd = 10.0, 2.0
    y = rng.normal(mu, sd, 20000)
    q = np.tile(stats.norm.ppf(mt.LEVELS, mu, sd), (len(y), 1))
    true = sd * (1 / np.sqrt(np.pi)) * 1.0  # E CRPS for a calibrated normal = sd/sqrt(pi)
    # The 7-level trapezoid leaves out the outer tails, so it is a bit lower.
    got = mt.crps_quantiles(q, y).mean()
    assert 0.85 * true < got < 1.0 * true


def test_sort_quantiles_removes_crossing():
    q = np.array([[3.0, 2.0, 5.0, 4.0, 6.0, 8.0, 7.0]])
    s = mt.sort_quantiles(q)
    assert (np.diff(s, axis=1) >= 0).all() and sorted(q[0]) == list(s[0])


def test_conformal_offsets_restore_coverage():
    rng = np.random.default_rng(2)
    n = 4000
    y = rng.normal(10.0, 2.0, n)
    # Overconfident quantiles: built for sd 1 instead of 2.
    q = np.tile(stats.norm.ppf(mt.LEVELS, 10.0, 1.0), (n, 1))
    off = mt.conformal_offsets(q[:2000], y[:2000])
    adj = mt.apply_offsets(q[2000:], off)
    cov = mt.coverage(adj, y[2000:])
    for name, nominal in (("50", 0.5), ("80", 0.8), ("95", 0.95)):
        assert abs(cov[name] - nominal) < 0.03
    assert (np.diff(adj, axis=1) >= 0).all()
    assert np.allclose(adj[:, 3], q[2000:, 3])  # the median is not moved


def test_coverage_counts_central_ranges():
    q = np.array([[0, 1, 2, 3, 4, 5, 6]] * 4, float)
    y = np.array([3.0, 1.5, 0.5, 7.0])
    cov = mt.coverage(q, y)
    assert cov["50"] == 0.25 and cov["80"] == 0.5 and cov["95"] == 0.75


def test_narrowing_offsets_never_cross_the_median():
    q = np.array([[2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0]])
    adj = mt.apply_offsets(q, {"50": -3.0, "80": -1.0, "95": 0.0})
    assert (np.diff(adj, axis=1) >= 0).all() and adj[0, 3] == 8.0


def test_weekly_windows_do_not_overlap():
    from datetime import date, timedelta

    from mfv.correct.experiment import weekly_windows

    cutoff, calib_end, comp = weekly_windows(date(2026, 11, 20))
    assert len(comp) == 14 and comp[-1] == date(2026, 11, 20)
    assert calib_end < comp[0] and (calib_end - cutoff).days == 7
    assert cutoff == date(2026, 11, 20) - timedelta(days=21)
