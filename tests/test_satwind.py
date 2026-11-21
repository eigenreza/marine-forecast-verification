import numpy as np
import pandas as pd
import xarray as xr

from mfv.ingest.satwind import EXCLUDE_MASK, MAIN_SET, classify_flags, dataset_id, to_cells


def test_flag_classes():
    flags = np.array([0, 512, 32768, 16384, 64, 2048, 4096, 128, 524288, 512 | 32768])
    c = classify_flags(flags)
    np.testing.assert_array_equal(c["rain"], [0, 1, 0, 0, 0, 0, 0, 0, 0, 1])
    np.testing.assert_array_equal(c["land"], [0, 0, 1, 0, 0, 0, 0, 0, 0, 1])
    np.testing.assert_array_equal(c["ice"], [0, 0, 0, 1, 0, 0, 0, 0, 0, 0])
    np.testing.assert_array_equal(c["low_quality"], [0, 0, 0, 0, 1, 0, 0, 0, 0, 0])
    # Light-wind, strong-wind, redundancy and monitoring-not-used bits are informational.
    np.testing.assert_array_equal(c["excluded"], [0, 1, 1, 1, 1, 0, 0, 0, 0, 1])


def test_exclusion_mask_bits():
    assert EXCLUDE_MASK & 2048 == 0 and EXCLUDE_MASK & 4096 == 0
    for bit in (
        64,
        512,
        1024,
        8192,
        16384,
        32768,
        65536,
        131072,
        262144,
        1048576,
        2097152,
        4194304,
    ):
        assert EXCLUDE_MASK & bit


def test_dataset_ids():
    assert (
        dataset_id("metopb", "asc")
        == "cmems_obs-wind_glo_phy_nrt_l3-metopb-ascat-asc-0.25deg_P1D-i"
    )
    assert dataset_id("hy2c", "des") == "cmems_obs-wind_glo_phy_nrt_l3-hy2c-hscat-des-0.25deg_P1D-i"
    assert set(MAIN_SET) == {"metopb", "metopc"}


def test_to_cells_keeps_observed_cells_with_their_own_time():
    lat = np.array([56.125, 56.375])
    lon = np.array([0.125, 0.375])
    t = np.array(
        [[["2026-11-19T17:00", "NaT"], ["2026-11-19T17:01", "2026-11-19T17:02"]]],
        dtype="datetime64[ns]",
    )
    speed = np.array([[[5.0, np.nan], [7.0, 9.0]]])
    ds = xr.Dataset(
        {
            "eastward_wind": (("time", "latitude", "longitude"), speed * 0.6),
            "northward_wind": (("time", "latitude", "longitude"), speed * 0.8),
            "wind_speed": (("time", "latitude", "longitude"), speed),
            "measurement_time": (("time", "latitude", "longitude"), t),
            "wvc_quality_flag": (
                ("time", "latitude", "longitude"),
                np.array([[[0, 0], [512, 2048]]], float),
            ),
        },
        coords={"time": [np.datetime64("2026-11-19")], "latitude": lat, "longitude": lon},
    )
    cells = pd.DataFrame(
        {
            "cell_id": [0, 1, 2, 3],
            "lat": [56.125, 56.125, 56.375, 56.375],
            "lon": [0.125, 0.375, 0.125, 0.375],
        }
    )
    out = to_cells(ds, "metopb", "asc", cells)
    assert len(out) == 3
    assert out["cell_id"].tolist() == [0, 2, 3]
    assert out["obs_time"].tolist() == list(
        pd.to_datetime(["2026-11-19T17:00", "2026-11-19T17:01", "2026-11-19T17:02"], utc=True)
    )
    assert out["excluded"].tolist() == [False, True, False]
    assert out["main_set"].all()
