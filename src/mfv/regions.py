"""Sea regions and coast distance for the 0.25 degree satellite cells.

Four mutually exclusive regions are built from simple outlines that follow the
International Hydrographic Organization limits closely enough for scoring,
with land removed using Natural Earth 10 m land polygons (public domain):

- Skagerrak: between the line Lindesnes to Hanstholm in the west and the line
  Skagen to the Swedish coast near Marstrand in the east.
- North Sea: south of 61 N and west of the Skagerrak.
- Norwegian Sea: 61 N to 71 N.
- Coastal waters: sea within 50 km of the coast in the North Sea and the
  Norwegian Sea (the Skagerrak is narrow and keeps its whole area).

Cells farther than 25 km from the coast count for the main scores; cells
closer are "coastal cells" and are scored separately. Kattegat and the Baltic
Sea inside the latitude and longitude box belong to no region and are left out.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

from mfv.config import AREA, data_dir
from mfv.ingest.meps import cell_grid

METRIC_CRS = "EPSG:3035"  # ETRS89 Lambert azimuthal equal-area, meters
COASTAL_BAND_KM = 50.0
COASTAL_CELL_KM = 25.0

REGIONS = ("north_sea", "norwegian_sea", "skagerrak", "coastal_waters")
REGION_NAMES = {
    "north_sea": "North Sea",
    "norwegian_sea": "Norwegian Sea",
    "skagerrak": "Skagerrak",
    "coastal_waters": "Coastal waters",
}

SKAGERRAK = Polygon(
    [(7.05, 57.98), (8.60, 57.12), (10.60, 57.75), (11.70, 57.90), (11.70, 59.95), (7.05, 59.95)]
)
NORTH_SEA = Polygon(
    [
        (-1.0, 55.5),
        (8.30, 55.5),
        (8.60, 57.12),
        (7.05, 57.98),
        (8.5, 59.0),
        (8.5, 61.0),
        (-1.0, 61.0),
    ]
)
# East limit runs inland through Norway so the Gulf of Bothnia (Baltic) stays out.
NORWEGIAN_SEA = Polygon(
    [(-1.0, 61.0), (12.0, 61.0), (16.0, 66.0), (21.0, 69.5), (21.0, 71.5), (-1.0, 71.5)]
)


def land_path() -> Path:
    return data_dir() / "raw" / "naturalearth" / "ne_10m_land.zip"


def load_land(path: Path | None = None) -> gpd.GeoDataFrame:
    """Natural Earth land polygons clipped to the area with a margin."""
    path = path or land_path()
    land = gpd.read_file(f"zip://{path}!ne_10m_land.shp")
    frame = box(AREA.lon_min - 3, AREA.lat_min - 2, AREA.lon_max + 3, AREA.lat_max + 2)
    return gpd.clip(land.to_crs("EPSG:4326"), frame)


def build_regions(land: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Region polygons in EPSG:4326 (sea only, mutually exclusive)."""
    land_union = unary_union(land.geometry)
    area_box = box(AREA.lon_min, AREA.lat_min, AREA.lon_max, AREA.lat_max)
    skag = SKAGERRAK.intersection(area_box).difference(land_union)
    north = NORTH_SEA.difference(SKAGERRAK).intersection(area_box).difference(land_union)
    norw = NORWEGIAN_SEA.intersection(area_box).difference(land_union)
    sea = gpd.GeoSeries([north, norw, skag], crs="EPSG:4326").to_crs(METRIC_CRS)
    land_m = gpd.GeoSeries([land_union], crs="EPSG:4326").to_crs(METRIC_CRS).iloc[0]
    band = land_m.buffer(COASTAL_BAND_KM * 1000)
    # Skagerrak is narrow (most of it lies within 50 km of a coast), so it keeps
    # its whole sea area; the coastal band is cut from the two open seas only.
    north_m, norw_m, skag_m = sea
    open_parts = [north_m.difference(band), norw_m.difference(band), skag_m]
    coastal = unary_union([north_m.intersection(band), norw_m.intersection(band)])
    geoms = gpd.GeoSeries([*open_parts, coastal], crs=METRIC_CRS).to_crs("EPSG:4326")
    return gpd.GeoDataFrame(
        {
            "region": ["north_sea", "norwegian_sea", "skagerrak", "coastal_waters"],
            "name": [
                REGION_NAMES[r]
                for r in ("north_sea", "norwegian_sea", "skagerrak", "coastal_waters")
            ],
        },
        geometry=geoms.values,
        crs="EPSG:4326",
    )


def build_cells(regions: gpd.GeoDataFrame, land: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """One row per satellite cell: id, center, region (or none), distance to coast."""
    lat, lon = cell_grid()
    la, lo = np.meshgrid(lat, lon, indexing="ij")
    cells = gpd.GeoDataFrame(
        {
            "cell_id": np.arange(la.size, dtype=np.int32),
            "lat": la.ravel(),
            "lon": lo.ravel(),
        },
        geometry=[Point(x, y) for x, y in zip(lo.ravel(), la.ravel(), strict=True)],
        crs="EPSG:4326",
    )
    joined = gpd.sjoin(cells, regions[["region", "geometry"]], how="left", predicate="within")
    joined = joined[~joined.index.duplicated(keep="first")]
    cells["region"] = joined["region"].fillna("none").values
    land_m = unary_union(land.to_crs(METRIC_CRS).geometry)
    pts = cells.to_crs(METRIC_CRS).geometry
    dist = np.array([0.0 if land_m.contains(p) else p.distance(land_m) for p in pts]) / 1000.0
    cells["dist_coast_km"] = dist.round(2)
    cells["on_land"] = dist == 0.0
    cells["coastal_cell"] = dist < COASTAL_CELL_KM
    return cells


def write(regions: gpd.GeoDataFrame, cells: gpd.GeoDataFrame, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "regions_shp": out_dir / "regions.shp",
        "regions_parquet": out_dir / "regions.parquet",
        "cells_parquet": out_dir / "cells.parquet",
    }
    regions.to_file(paths["regions_shp"], driver="ESRI Shapefile")
    regions.to_parquet(paths["regions_parquet"])
    cells.to_parquet(paths["cells_parquet"])
    return paths


def summary(cells: gpd.GeoDataFrame) -> pd.DataFrame:
    return (
        cells.assign(main=~cells.coastal_cell & (cells.region != "none"))
        .groupby("region")
        .agg(cells=("cell_id", "size"), main=("main", "sum"), coastal=("coastal_cell", "sum"))
    )
