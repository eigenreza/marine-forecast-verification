from datetime import date

import pytest

from mfv import publish as pb


def _site(tmp_path, files):
    site = tmp_path / "site"
    for rel, content in files.items():
        p = site / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
    pb.write_manifest(site)
    return site


def test_previous_state_verified_against_checksums(tmp_path):
    site = _site(tmp_path, {"data/scores/a.parquet": b"x" * 100, "data/ops/b.json": b"{}"})
    assert pb.check_previous(pb.local_reader(site)).ok
    (site / "data/ops/b.json").write_bytes(b"{ }")
    res = pb.check_previous(pb.local_reader(site))
    assert not res.ok and "checksum mismatch data/ops/b.json" in res.problems


def test_missing_manifest_or_file_is_refused(tmp_path):
    assert not pb.check_previous(pb.local_reader(tmp_path)).ok
    site = _site(tmp_path, {"data/x.json": b"1"})
    (site / "data/x.json").unlink()
    assert pb.check_previous(pb.local_reader(site)).problems == ["missing data/x.json"]


def test_retention_rules():
    latest = date(2026, 11, 20)
    assert pb.retained("data/collocated/2026/20260823.parquet", latest)  # 89 days back
    assert not pb.retained("data/collocated/2026/20260822.parquet", latest)  # 90 days back
    assert pb.retained("data/fields/2026/20261107/error_aifs_lead1.tif", latest)
    assert not pb.retained("data/fields/2026/20261106/error_aifs_lead1.tif", latest)
    assert pb.retained("data/scores/daily_stats.parquet", latest)  # whole history


def test_shrink_beyond_retention_is_refused():
    latest = date(2026, 11, 20)
    prev = {
        "files": [
            {"path": "data/scores/daily_stats.parquet", "size": 1000},
            {"path": "data/collocated/2026/20260801.parquet", "size": 5000},  # expires
        ]
    }
    assert pb.check_shrink(prev, {"total_bytes": 950}, latest) is None  # only the expiry
    assert pb.check_shrink(prev, {"total_bytes": 899}, latest) is not None


def test_publish_local_swaps_site_and_refuses_corrupt_previous(tmp_path):
    target = _site(tmp_path, {"data/scores/a.parquet": b"a" * 50})
    stage = tmp_path / "stage"
    (stage / "data/scores").mkdir(parents=True)
    (stage / "data/scores/a.parquet").write_bytes(b"b" * 60)
    pb.write_manifest(stage)
    pb.publish_local(stage, target, date(2026, 11, 20))
    assert (target / "data/scores/a.parquet").read_bytes() == b"b" * 60
    (target / "data/scores/a.parquet").write_bytes(b"tampered")
    with pytest.raises(pb.PublishRefusedError):
        pb.publish_local(stage, target, date(2026, 11, 20))


def test_mirror_makes_an_exact_copy(tmp_path):
    src = _site(tmp_path / "a", {"data/x.json": b"new", "data/sub/y.bin": b"y"})
    dst = _site(tmp_path / "b", {"data/x.json": b"old", "data/gone.json": b"z"})
    pb.mirror(src, dst)
    assert (dst / "data/x.json").read_bytes() == b"new"
    assert not (dst / "data/gone.json").exists()
    assert pb.check_previous(pb.local_reader(dst)).ok
