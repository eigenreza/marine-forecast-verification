# Catalogue and metadata

Every published product is listed in a static [STAC](https://stacspec.org) catalogue (SpatioTemporal Asset Catalog, a JSON standard for describing geospatial data), next to the data at `data/stac/catalog.json`. It is rebuilt at every publish from the files actually present, so it always matches what the retention rules keep.

## Collections

| Collection | Items | Assets |
|---|---|---|
| `satellite-winds` | One per satellite day (last 14) | GeoParquet |
| `collocations` | One per satellite day (last 90) | GeoParquet |
| `verification-fields` | One per satellite day (last 14) | COG per forecast and lead day, CF NetCDF-4 |
| `corrected-forecasts` | One per run (last 14) | CF NetCDF-4 with quantiles, COG previews of the median |
| `verification-cube` | One | Zarr v3 cube |
| `scores` | One | Parquet tables of daily score sums |

Items carry the area's geometry and bounding box, the date, the projection extension (EPSG:4326), file sizes, media types and providers. The catalogue is self-contained (relative links), so it works on any host.

## Validation

The catalogue is validated against the STAC 1.1 JSON Schemas bundled with pystac, so validation needs no network. A test builds a small catalogue and fails on any network access during validation. Every publish validates the full catalogue as one of its quality checks.

## Other metadata

- **NetCDF:** CF-1.10 conventions: standard names (`wind_speed`, `latitude`, `longitude`, `time`, `forecast_reference_time`), units, long names, title, source, references, licence.
- **COG:** band descriptions and tags (forecast, lead day, satellite day, units), CRS EPSG:4326, deflate compression, cloud-optimized layout (checked at every publish).
- **Zarr:** v3 with sharding, so the file count stays small on GitHub Pages.
- **JSON for the site:** each file has a `schema_version` and a JSON Schema in `schemas/`. The publish step validates every file against its schema.
- **Manifest:** `data/manifest.json` lists every data file with size and SHA-256 checksum.
