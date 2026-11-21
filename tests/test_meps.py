import numpy as np
import pyproj

from mfv.ingest.meps import cell_grid, rotation
from mfv.sources.metno import dds_shape, parse_dods_array


def _lambert_grid():
    proj = pyproj.Proj(proj="lcc", lat_1=63.3, lat_2=63.3, lat_0=63.3, lon_0=15, R=6371000)
    x = np.arange(-1_000_000, 1_000_001, 2500.0 * 4)
    y = np.arange(-800_000, 800_001, 2500.0 * 4)
    xx, yy = np.meshgrid(x, y)
    lon, lat = proj(xx, yy, inverse=True)
    return lat, lon


def test_rotation_matches_lambert_meridian_convergence():
    lat, lon = _lambert_grid()
    cos_a, sin_a = rotation(lat, lon)
    angle = np.degrees(np.arctan2(sin_a, cos_a))
    expected = np.sin(np.radians(63.3)) * (15.0 - lon)
    np.testing.assert_allclose(angle, expected, atol=0.2)


def test_cell_grid_matches_satellite_cell_centers():
    lat, lon = cell_grid()
    assert lat[0] == 56.125 and lat[-1] == 70.875 and lat.size == 60
    assert lon[0] == 0.125 and lon[-1] == 19.875 and lon.size == 80


def test_parse_dods_float32_array():
    header = b"Dataset {\n    Float32 x_wind_10m[time = 1][x = 3];\n} f;\n"
    values = np.array([1.5, -2.0, 3.25], dtype=">f4")
    body = np.array([3, 3], dtype=">u4").tobytes() + values.tobytes()
    out = parse_dods_array(header + b"\nData:\n" + body)
    np.testing.assert_array_equal(out, [1.5, -2.0, 3.25])


def test_dds_shape():
    dds = "Dataset {\n  Grid {\n    ARRAY:\n      Float32 x_wind_10m[time = 67][height7 = 1][y = 1069][x = 949];\n"
    assert dds_shape(dds, "x_wind_10m") == [67, 1, 1069, 949]
