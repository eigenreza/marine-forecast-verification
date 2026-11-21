"""Named areas for the 3-day product and the map outlines.

- Offshore wind areas: NVE dataset "Havvind" (NLOD 1.0), the two areas the
  government opened for licensing: Utsira Nord and Sorlige Nordsjo II.
- Main fairways: Kystverket dataset "Hovedled og biled" (NLOD 2.0). All main
  fairways (hovedled) in the area are drawn as outlines; a few exposed passages
  are also named areas with their own 3-day series.

A named area's series is the mean over the sea cells (0.25 degree) that its
outline touches (fairway lines are widened by 3 km first).
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import box

from mfv.config import AREA, data_dir

RAW = Path("data/raw/named_areas")
NVE_SOURCE = "NVE, Havvind (NLOD 1.0)"
KYV_SOURCE = "Kystverket, Hovedled og biled (NLOD 2.0)"
NAMED_FAIRWAYS = {
    "hustadvika": "Hustadvika",
    "vestfjorden": "Vestfjorden",
    "ytre-oslofjord": "Ytre Oslofjord - Langesundsbukta",
}
WIND = {
    "utsira-nord": ("nve_havvind_utsira.geojson", "Utsira Nord"),
    "sorlige-nordsjo-2": ("nve_havvind_opened.geojson", "Sørlige Nordsjø II"),
}
LINE_BUFFER_M = 3000
METRIC = "EPSG:3035"


def raw_dir() -> Path:
    return data_dir() / "raw" / "named_areas"


def fairways() -> gpd.GeoDataFrame:
    g = gpd.read_file(raw_dir() / "fairways.gml")
    g = g[g["farledtype"] == "Hovedled"].to_crs("EPSG:4326")
    g = g.clip(box(AREA.lon_min, AREA.lat_min, AREA.lon_max, AREA.lat_max))
    g = g[~g.geometry.is_empty]
    return gpd.GeoDataFrame(
        {"name": g["farlednavn"].fillna(""), "number": g["farlednummer"]},
        geometry=g.geometry,
        crs="EPSG:4326",
    ).reset_index(drop=True)


def named_areas() -> gpd.GeoDataFrame:
    rows = []
    for key, (fname, label) in WIND.items():
        g = gpd.read_file(raw_dir() / fname).to_crs("EPSG:4326")
        rows.append(
            {
                "key": key,
                "name": label,
                "kind": "offshore wind area",
                "source": NVE_SOURCE,
                "geometry": g.geometry.union_all(),
            }
        )
    fw = fairways()
    for key, label in NAMED_FAIRWAYS.items():
        sel = fw[fw["name"] == label]
        if sel.empty:
            continue
        rows.append(
            {
                "key": key,
                "name": label,
                "kind": "main fairway",
                "source": KYV_SOURCE,
                "geometry": _widen(sel.geometry.union_all()),
            }
        )
    return gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")


def _widen(line):
    """A fairway line as a polygon LINE_BUFFER_M wide on each side."""
    g = gpd.GeoSeries([line], crs="EPSG:4326").to_crs(METRIC).buffer(LINE_BUFFER_M)
    return g.to_crs("EPSG:4326").iloc[0]


AREA_CELLS_SQL = """
WITH boxes AS (
  SELECT cell_id,
         ST_Transform(ST_MakeEnvelope(lon - 0.125, lat - 0.125, lon + 0.125, lat + 0.125),
                      'EPSG:4326', $metric, always_xy := true) AS g
  FROM read_parquet($cells)
  WHERE NOT on_land
), shapes AS (
  SELECT key,
         CASE WHEN ST_GeometryType(g)::VARCHAR IN ('LINESTRING', 'MULTILINESTRING')
              THEN ST_Buffer(g, $buffer, 16) ELSE g END AS g
  FROM (SELECT key,
               ST_Transform(geometry::GEOMETRY, 'EPSG:4326', $metric, always_xy := true) AS g
        FROM read_parquet($areas))
)
SELECT DISTINCT shapes.key, boxes.cell_id
FROM boxes JOIN shapes ON ST_Intersects(boxes.g, shapes.g)
ORDER BY 1, 2
"""


def area_cells(areas_path: Path, cells_path: Path) -> pd.DataFrame:
    """(key, cell_id) pairs: sea cells whose 0.25 degree box the area touches.

    A spatial join in DuckDB (spatial extension) over the two GeoParquet files,
    in a metric projection so fairway lines can be widened in meters.
    """
    import duckdb

    con = duckdb.connect()
    con.execute("INSTALL spatial")
    con.execute("LOAD spatial")
    params = {
        "metric": METRIC,
        "buffer": float(LINE_BUFFER_M),
        "cells": str(cells_path),
        "areas": str(areas_path),
    }
    out = con.execute(AREA_CELLS_SQL, params).df()
    out["cell_id"] = out["cell_id"].astype("int32")
    return out


def write(out: Path | None = None) -> dict[str, Path]:
    """Shapefile and GeoParquet of named areas and fairways, plus the cell table."""
    out = out or data_dir() / "regions"
    out.mkdir(parents=True, exist_ok=True)
    areas = named_areas()
    fw = fairways()
    paths = {
        "named_areas_shp": out / "named_areas.shp",
        "named_areas": out / "named_areas.parquet",
        "fairways_shp": out / "fairways.shp",
        "fairways": out / "fairways.parquet",
        "area_cells": out / "area_cells.parquet",
    }
    areas.to_file(paths["named_areas_shp"], encoding="utf-8")
    areas.to_parquet(paths["named_areas"])
    fw.to_file(paths["fairways_shp"], encoding="utf-8")
    fw.to_parquet(paths["fairways"])
    area_cells(paths["named_areas"], out / "cells.parquet").to_parquet(
        paths["area_cells"], index=False
    )
    return paths


def geojson_for_map(tolerance_deg: float = 0.005) -> dict:
    """Simplified outlines for the map (offshore wind areas and main fairways)."""
    import json

    reg = data_dir() / "regions"
    areas = gpd.read_parquet(reg / "named_areas.parquet")
    fw = gpd.read_parquet(reg / "fairways.parquet")
    wind = areas[areas.kind == "offshore wind area"][["key", "name", "kind", "geometry"]]
    lines = fw.dissolve(by="name", as_index=False)[["name", "geometry"]].assign(kind="main fairway")
    both = pd.concat([wind, lines], ignore_index=True)
    both["geometry"] = both.geometry.simplify(tolerance_deg, preserve_topology=True)
    gj = json.loads(
        gpd.GeoDataFrame(both, geometry="geometry", crs="EPSG:4326").to_json(drop_id=True)
    )
    for f in gj["features"]:
        f["geometry"]["coordinates"] = _round(f["geometry"]["coordinates"])
    return gj


def _round(c):
    if isinstance(c, (list, tuple)) and c and isinstance(c[0], (int, float)):
        return [round(c[0], 4), round(c[1], 4)]
    return [_round(x) for x in c]
