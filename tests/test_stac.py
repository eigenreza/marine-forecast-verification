import json

import numpy as np
import pandas as pd
import pytest

from mfv.products import stac


@pytest.fixture
def data_root(tmp_path):
    root = tmp_path / "data"
    d = root / "fields" / "2026" / "20261119"
    d.mkdir(parents=True)
    (d / "error_aifs_lead1.tif").write_bytes(b"II*\x00")
    (d / "verification_20261119.nc").write_bytes(b"\x89HDF")
    c = root / "collocated" / "2026"
    c.mkdir(parents=True)
    pd.DataFrame({"x": np.arange(3)}).to_parquet(c / "20261119.parquet")
    (root / "scores").mkdir()
    pd.DataFrame({"n": [1]}).to_parquet(root / "scores" / "daily_stats.parquet")
    return root


def test_catalogue_is_valid_offline_and_relative(data_root, monkeypatch):
    # Any attempt to fetch a schema over the network fails the test.
    import urllib.request

    def no_net(*a, **k):
        raise AssertionError("network access during validation")

    monkeypatch.setattr(urllib.request, "urlopen", no_net)
    cat = stac.build(data_root, data_root / "stac")
    ids = {c.id for c in cat.get_children()}
    assert ids == {"verification-fields", "collocations", "scores"}
    assert stac.validate(data_root / "stac") > 0
    item = json.loads(
        (data_root / "stac/verification-fields/fields-20261119/fields-20261119.json").read_text()
    )
    href = item["assets"]["error_aifs_lead1"]["href"]
    assert not href.startswith(("/", "C:", "file:"))
    assert (data_root / "stac/verification-fields/fields-20261119" / href).resolve().exists()
    assert item["assets"]["netcdf"]["type"] == "application/netcdf"
