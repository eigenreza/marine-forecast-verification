"""The named-area cell join (DuckDB spatial) against the same join in GeoPandas."""

from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import box

from mfv.named_areas import LINE_BUFFER_M, METRIC, area_cells

REG = Path(__file__).resolve().parents[1] / "data" / "regions"


def reference(areas: gpd.GeoDataFrame, cells: gpd.GeoDataFrame) -> pd.DataFrame:
    sea = cells[~cells["on_land"]]
    boxes = gpd.GeoDataFrame(
        sea[["cell_id"]],
        geometry=[
            box(x - 0.125, y - 0.125, x + 0.125, y + 0.125)
            for x, y in zip(sea.lon, sea.lat, strict=True)
        ],
        crs="EPSG:4326",
    ).to_crs(METRIC)
    shapes = areas.to_crs(METRIC)
    lines = shapes.geometry.geom_type.isin(["LineString", "MultiLineString"])
    shapes.loc[lines, "geometry"] = shapes.loc[lines].geometry.buffer(LINE_BUFFER_M)
    hit = gpd.sjoin(boxes, shapes[["key", "geometry"]], predicate="intersects")
    return hit[["key", "cell_id"]].drop_duplicates().sort_values(["key", "cell_id"])


def test_duckdb_spatial_join_matches_geopandas():
    got = area_cells(REG / "named_areas.parquet", REG / "cells.parquet")
    want = reference(
        gpd.read_parquet(REG / "named_areas.parquet"), gpd.read_parquet(REG / "cells.parquet")
    )
    assert len(got) > 0
    assert got.reset_index(drop=True).equals(
        want.reset_index(drop=True).astype(got.dtypes.to_dict())
    )


def test_stored_table_matches_the_join():
    stored = pd.read_parquet(REG / "area_cells.parquet").sort_values(["key", "cell_id"])
    got = area_cells(REG / "named_areas.parquet", REG / "cells.parquet")
    assert stored.reset_index(drop=True).equals(got.astype(stored.dtypes.to_dict()))
