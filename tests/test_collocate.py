import numpy as np
import pytest

from mfv.verify.collocate import area_mean_to_cells, bilinear, interp_steps, sample_field


def test_time_interpolation_between_six_hourly_steps():
    steps = np.array([0, 6, 12, 18])
    values = np.array([0.0, 6.0, 18.0, 18.0])
    out = interp_steps(values, steps, np.array([0.0, 3.0, 6.5, 9.0, 18.0]))
    np.testing.assert_allclose(out, [0.0, 3.0, 7.0, 12.0, 18.0])


def test_time_interpolation_outside_range_is_missing():
    out = interp_steps(np.array([1.0, 2.0]), np.array([0, 6]), np.array([-1.0, 7.0]))
    assert np.isnan(out).all()


def test_time_interpolation_with_missing_step_is_missing():
    out = interp_steps(
        np.array([1.0, np.nan, 3.0]), np.array([0, 6, 12]), np.array([3.0, 9.0, 12.0])
    )
    assert np.isnan(out[0]) and np.isnan(out[1])
    assert out[2] == 3.0


def test_bilinear_reproduces_a_linear_field_on_descending_latitudes():
    lat = np.array([60.0, 59.75, 59.5])
    lon = np.array([5.0, 5.25, 5.5])
    field = 2.0 + 0.5 * lat[:, None] - 1.5 * lon[None, :]
    plat = np.array([59.875, 59.6, 60.0])
    plon = np.array([5.125, 5.4, 5.5])
    np.testing.assert_allclose(bilinear(field, lat, lon, plat, plon), 2.0 + 0.5 * plat - 1.5 * plon)


def test_bilinear_outside_grid_is_missing():
    lat = np.array([60.0, 59.75])
    lon = np.array([5.0, 5.25])
    out = bilinear(np.ones((2, 2)), lat, lon, np.array([61.0]), np.array([5.1]))
    assert np.isnan(out[0])


def test_sample_field_interpolates_in_time_and_space():
    steps = np.array([0, 6])
    lat = np.array([60.0, 59.75])
    lon = np.array([5.0, 5.25])
    field = np.stack([np.zeros((2, 2)), np.full((2, 2), 12.0)])
    out = sample_field(field, steps, lat, lon, np.array([59.9]), np.array([5.1]), np.array([3.0]))
    np.testing.assert_allclose(out, [6.0])


def test_area_mean_uses_sea_points_inside_the_cell():
    # Cell centred at 60.125 N, 5.125 E, half-width 0.125 degree.
    plat = np.array([60.05, 60.10, 60.20, 60.24, 60.30])
    plon = np.array([5.05, 5.10, 5.20, 5.24, 5.10])
    values = np.array([4.0, 6.0, 8.0, 100.0, 50.0])
    land = np.array([0.0, 0.2, 0.4, 0.9, 0.0])  # 4th is land, 5th is outside the cell
    out, n_sea, n_all = area_mean_to_cells(
        values, plat, plon, land, np.array([60.125]), np.array([5.125])
    )
    assert out[0] == pytest.approx(6.0)
    assert n_sea[0] == 3 and n_all[0] == 4


def test_area_mean_missing_when_mostly_land():
    plat = np.array([60.05, 60.10, 60.20])
    plon = np.array([5.05, 5.10, 5.20])
    out, n_sea, n_all = area_mean_to_cells(
        np.array([1.0, 2.0, 3.0]),
        plat,
        plon,
        np.array([0.0, 0.8, 0.9]),
        np.array([60.125]),
        np.array([5.125]),
    )
    assert np.isnan(out[0]) and n_sea[0] == 1 and n_all[0] == 3
