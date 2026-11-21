import numpy as np
import pandas as pd
import pytest

from mfv.pipeline import verify
from mfv.verify import scores as sc


def _fixture(tmp_path):
    rng = np.random.default_rng(0)
    n = 60
    sat = rng.uniform(1, 22, n)
    df = pd.DataFrame(
        {
            "obs_time": pd.to_datetime("2026-01-10T10:00", utc=True)
            + pd.to_timedelta(rng.integers(0, 600, n), "min"),
            "lead_day": np.int8(1),
            "region": np.where(np.arange(n) < 40, "north_sea", "norwegian_sea"),
            "main_set": True,
            "flags": np.where(np.arange(n) == 0, 512, 0).astype(
                np.int64
            ),  # first row: rain, excluded
            "coastal_cell": np.arange(n) == 1,  # second row: coastal
            "dist_coast_km": np.where(np.arange(n) == 1, 10.0, 80.0),
            "speed": sat,
            "u": sat * 0.6,
            "v": sat * 0.8,
        }
    )
    for m, shift in (("aifs", 0.5), ("ifs", -0.8), ("meps", 1.5)):
        f = sat + shift + rng.normal(0, 1, n)
        df[f"{m}_speed"] = f
        df[f"{m}_u"] = f * 0.6
        df[f"{m}_v"] = f * 0.8
    df.loc[5, "meps_speed"] = np.nan  # missing regional value: cell dropped from the regional group
    path = tmp_path / "c.parquet"
    df.to_parquet(path)
    return df, path.as_posix()


def test_regional_group_matches_python_scores(tmp_path):
    df, src = _fixture(tmp_path)
    con = verify.connect()
    out = con.execute(verify.deterministic_sql(verify.GROUPS[0], src)).df()
    keep = (df["flags"] == 0) & ~df["coastal_cell"] & df["meps_speed"].notna()
    sel = df[keep]
    row = out.query(
        "obs_set == 'main' and region == 'all' and wind_class == 'all' and class_basis == 'satellite'"
    )
    assert set(row.model) == {"aifs", "ifs", "meps"}
    for m in ("aifs", "ifs", "meps"):
        e = (sel[f"{m}_speed"] - sel.speed).to_numpy()
        r = row[row.model == m].iloc[0]
        assert r.n == len(sel)
        assert np.sqrt(r.sum_e2 / r.n) == pytest.approx(sc.rmse(e))
        assert r.sum_e / r.n == pytest.approx(sc.bias(e))
        assert r.n_within / r.n == pytest.approx(sc.within(e))
    abs_err = np.column_stack(
        [np.abs(sel[f"{m}_speed"] - sel.speed) for m in ("aifs", "ifs", "meps")]
    )
    shares = sc.closest_share(abs_err)
    got = [row[row.model == m].iloc[0].closest / len(sel) for m in ("aifs", "ifs", "meps")]
    np.testing.assert_allclose(got, shares)


def test_wind_classes_partition_the_cells(tmp_path):
    _, src = _fixture(tmp_path)
    out = verify.connect().execute(verify.deterministic_sql(verify.GROUPS[1], src)).df()
    q = out.query(
        "obs_set == 'main' and region == 'all' and class_basis == 'satellite' and model == 'aifs'"
    )
    total = q[q.wind_class == "all"].n.iloc[0]
    assert q[q.wind_class != "all"].n.sum() == total


def test_regions_partition_the_cells(tmp_path):
    _, src = _fixture(tmp_path)
    out = verify.connect().execute(verify.deterministic_sql(verify.GROUPS[1], src)).df()
    q = out.query(
        "obs_set == 'main' and wind_class == 'all' and class_basis == 'satellite' and model == 'ifs'"
    )
    assert q[q.region != "all"].n.sum() == q[q.region == "all"].n.iloc[0]
    assert set(q.region) == {"all", "north_sea", "norwegian_sea"}


def test_only_whitelisted_models_reach_sql():
    with pytest.raises(ValueError):
        verify.deterministic_sql(verify.Group("x", ("aifs; DROP TABLE t",), (1,), ()), "f.parquet")


def test_corrected_group_and_probabilistic_stats(tmp_path):
    df, _ = _fixture(tmp_path)
    rng = np.random.default_rng(3)
    med = df.speed + rng.normal(0, 0.8, len(df))
    for name, z in (
        ("q025", -1.96),
        ("q100", -1.28),
        ("q250", -0.67),
        ("q750", 0.67),
        ("q900", 1.28),
        ("q975", 1.96),
    ):
        df[f"corrected_{name}"] = med + z
    df["corrected_speed"] = med
    df["corrected_crps"] = 0.5
    df["corrected_sd"] = 1.0
    path = tmp_path / "c2.parquet"
    df.to_parquet(path)
    con = verify.connect()
    out = con.execute(verify.deterministic_sql(verify.CORRECTED_GROUPS[1], path.as_posix())).df()
    row = out.query(
        "obs_set == 'main' and region == 'all' and wind_class == 'all' and class_basis == 'satellite'"
    )
    assert set(row.model) == {"aifs", "ifs", "corrected"}
    assert row[row.model == "corrected"].n_dir.iloc[0] == 0  # no direction for corrected
    keep = (df["flags"] == 0) & ~df["coastal_cell"]
    sel = df[keep]
    c = con.execute(verify.corrected_sql(path.as_posix())).df().query("region == 'all'").iloc[0]
    assert c.n == len(sel)
    assert c.sum_crps == pytest.approx(0.5 * len(sel))
    inside = ((sel.speed >= sel.corrected_q100) & (sel.speed <= sel.corrected_q900)).sum()
    assert c.n_in80 == inside
