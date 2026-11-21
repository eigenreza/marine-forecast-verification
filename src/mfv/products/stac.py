"""Static STAC catalogue of every published product.

The catalogue is rebuilt from the files actually present in the published data
folder, so it always matches what the retention rules keep. It is
self-contained (relative links) and validated against the STAC 1.1 JSON
Schemas bundled with pystac, so validation needs no network.
"""

from __future__ import annotations

import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pystac
from pystac.extensions.projection import ProjectionExtension

from mfv.config import AREA

TITLE = "Marine forecast verification"
BBOX = [AREA.lon_min, AREA.lat_min, AREA.lon_max, AREA.lat_max]
GEOMETRY = {
    "type": "Polygon",
    "coordinates": [
        [
            [AREA.lon_min, AREA.lat_min],
            [AREA.lon_max, AREA.lat_min],
            [AREA.lon_max, AREA.lat_max],
            [AREA.lon_min, AREA.lat_max],
            [AREA.lon_min, AREA.lat_min],
        ]
    ],
}
MEDIA = {
    ".tif": "image/tiff; application=geotiff; profile=cloud-optimized",
    ".nc": "application/netcdf",
    ".parquet": "application/vnd.apache.parquet",
    ".zarr": "application/vnd+zarr",
    ".json": "application/json",
}
COPERNICUS = (
    "Generated using E.U. Copernicus Marine Service Information; https://doi.org/10.48670/moi-00182"
)
LICENSE = "CC-BY-4.0"

COLLECTIONS = {
    "satellite-winds": (
        "Satellite winds",
        "Scatterometer 10 m winds (Metop-B and Metop-C ASCAT, plus the other scatterometers "
        "of the product) on 0.25 degree cells, with status flags, region and distance to "
        "the coast. GeoParquet, one file per satellite day. " + COPERNICUS,
        "satwind",
    ),
    "collocations": (
        "Collocations",
        "Every satellite observation matched with every forecast at its own time and "
        "position, for lead days 1 to 3, with ensemble mean, variance, fair CRPS and rank. "
        "GeoParquet, one file per satellite day.",
        "collocated",
    ),
    "verification-fields": (
        "Daily verification fields",
        "Mean forecast error (forecast minus satellite) per 0.25 degree cell for each "
        "forecast and lead day: Cloud Optimized GeoTIFF per forecast and lead day, and "
        "CF-compliant NetCDF-4 per day.",
        "fields",
    ),
    "corrected-forecasts": (
        "Corrected forecasts",
        "Corrected 10 m wind speed for the next 3 days at 6-hourly steps with quantiles, "
        "from the correction model that combines the forecasts. CF-compliant NetCDF-4 and "
        "Cloud Optimized GeoTIFF previews of the median.",
        "corrected",
    ),
    "verification-cube": (
        "Verification cube",
        "The recent daily verification fields as one Zarr v3 cube (time, forecast, lead day, "
        "latitude, longitude), sharded.",
        "cube",
    ),
    "scores": (
        "Daily scores",
        "Daily sufficient statistics (counts and sums) for every forecast, lead day, region, "
        "wind class and observation set, for the whole history; any period score is a "
        "re-pooling of these rows. Parquet.",
        "scores",
    ),
}
DAY_DIR = re.compile(r"(\d{8})")


def _day(path: Path) -> datetime | None:
    m = DAY_DIR.search(path.name) or DAY_DIR.search(path.parent.name)
    if not m:
        return None
    return datetime.strptime(m.group(1), "%Y%m%d").replace(tzinfo=UTC)


def _asset(path: Path, root: Path, title: str, roles: list[str]) -> pystac.Asset:
    suffix = path.suffix
    a = pystac.Asset(
        href=path.resolve().as_posix(),
        media_type=MEDIA.get(suffix),
        title=title,
        roles=roles,
    )
    if path.is_file():
        a.extra_fields["file:size"] = path.stat().st_size
    return a


def _item(item_id: str, dt: datetime | None, start=None, end=None) -> pystac.Item:
    item = pystac.Item(
        id=item_id,
        geometry=GEOMETRY,
        bbox=BBOX,
        datetime=dt,
        start_datetime=start,
        end_datetime=end,
        properties={},
    )
    proj = ProjectionExtension.ext(item, add_if_missing=True)
    proj.code = "EPSG:4326"
    return item


def _collection(cid: str, items: list[pystac.Item]) -> pystac.Collection:
    title, desc, _ = COLLECTIONS[cid]
    times = [i.datetime or i.common_metadata.start_datetime for i in items]
    ends = [i.datetime or i.common_metadata.end_datetime for i in items]
    extent = pystac.Extent(
        pystac.SpatialExtent([BBOX]),
        pystac.TemporalExtent([[min(times), max(ends)]] if items else [[None, None]]),
    )
    col = pystac.Collection(
        id=cid,
        title=title,
        description=desc,
        extent=extent,
        license=LICENSE,
        keywords=["wind", "forecast verification", "scatterometer", "Norway"],
        providers=[
            pystac.Provider("Copernicus Marine Service", roles=[pystac.ProviderRole.PRODUCER]),
            pystac.Provider("ECMWF", roles=[pystac.ProviderRole.PRODUCER]),
            pystac.Provider("MET Norway", roles=[pystac.ProviderRole.PRODUCER]),
            pystac.Provider("marine-forecast-verification", roles=[pystac.ProviderRole.PROCESSOR]),
        ],
    )
    for i in items:
        col.add_item(i)
    return col


def _per_day(root: Path, sub: str, pattern: str, title: str) -> list[pystac.Item]:
    items = []
    for p in sorted((root / sub).glob(pattern)):
        dt = _day(p)
        if dt is None:
            continue
        item = _item(f"{sub}-{dt:%Y%m%d}", dt)
        item.add_asset("data", _asset(p, root, title, ["data"]))
        items.append(item)
    return items


def _fields(root: Path) -> list[pystac.Item]:
    items = []
    for d in sorted((root / "fields").glob("*/*")):
        dt = _day(d)
        if dt is None or not d.is_dir():
            continue
        item = _item(f"fields-{dt:%Y%m%d}", dt)
        for p in sorted(d.iterdir()):
            if p.suffix == ".tif":
                key = p.stem  # error_<model>_lead<k>
                item.add_asset(key, _asset(p, root, key.replace("_", " "), ["data"]))
            elif p.suffix == ".nc":
                item.add_asset("netcdf", _asset(p, root, "all forecasts, CF NetCDF-4", ["data"]))
        items.append(item)
    return items


def _corrected(root: Path) -> list[pystac.Item]:
    items = []
    for d in sorted((root / "corrected").glob("*/*")):
        dt = _day(d)
        if dt is None or not d.is_dir():
            continue
        item = _item(f"corrected-{dt:%Y%m%d}", dt)
        item.properties["forecast_reference_time"] = dt.strftime("%Y-%m-%dT00:00:00Z")
        for p in sorted(d.iterdir()):
            roles = ["data"] if p.suffix == ".nc" else ["overview"]
            item.add_asset(p.stem, _asset(p, root, p.stem.replace("_", " "), roles))
        items.append(item)
    return items


def _single(root: Path, cid: str, rel: str, title: str) -> list[pystac.Item]:
    p = root / rel
    if not p.exists():
        return []
    item = _item(cid, None, start=datetime(2025, 2, 26, tzinfo=UTC), end=_latest(root))
    item.add_asset("data", _asset(p, root, title, ["data"]))
    return [item]


def _latest(root: Path) -> datetime:
    days = [_day(p) for p in (root / "collocated").glob("*/*.parquet")]
    days = [d for d in days if d]
    return max(days) if days else datetime(2025, 2, 26, tzinfo=UTC)


def build(root: Path, out: Path | None = None) -> pystac.Catalog:
    """Build and save the catalogue under ``root/stac`` (or ``out``)."""
    out = out or root / "stac"
    cat = pystac.Catalog(
        id="marine-forecast-verification",
        title=TITLE,
        description="Daily verification of AI, physics and regional wind forecasts at sea off "
        "Norway against satellite scatterometer winds, and a corrected forecast.",
    )
    groups = {
        "satellite-winds": _per_day(root, "satwind", "*/*.parquet", "satellite winds, GeoParquet"),
        "collocations": _per_day(root, "collocated", "*/*.parquet", "collocations, GeoParquet"),
        "verification-fields": _fields(root),
        "corrected-forecasts": _corrected(root),
        "verification-cube": _single(
            root, "verification-cube", "cube/verification.zarr", "Zarr v3 cube"
        ),
    }
    score_files = sorted((root / "scores").glob("*.parquet"))
    if score_files:
        item = _item("scores", None, start=datetime(2025, 2, 26, tzinfo=UTC), end=_latest(root))
        for p in score_files:
            item.add_asset(p.stem, _asset(p, root, p.stem.replace("_", " "), ["data"]))
        groups["scores"] = [item]
    for cid, items in groups.items():
        if items:
            cat.add_child(_collection(cid, items))
    shutil.rmtree(out, ignore_errors=True)
    cat.normalize_hrefs(out.as_posix())
    cat.make_all_asset_hrefs_relative()
    cat.save(catalog_type=pystac.CatalogType.SELF_CONTAINED)
    return cat


def validate(out: Path) -> int:
    """Validate every catalogue object; returns the number of objects checked."""
    cat = pystac.Catalog.from_file((out / "catalog.json").as_posix())
    return cat.validate_all()
