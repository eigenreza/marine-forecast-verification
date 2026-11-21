# Data sources

Credits and licences: [DATA_NOTICE.md](../DATA_NOTICE.md).

## Satellite winds

- **What:** scatterometer winds. A scatterometer is a satellite radar that measures wind speed and direction over the sea from the roughness of the surface. Copernicus Marine product `WIND_GLO_PHY_L3_NRT_012_002`, daily 0.25 degree datasets, ascending and descending passes.
- **Main set:** Metop-B and Metop-C ASCAT. **Secondary set:** HY-2B and HY-2C HSCAT, Oceansat-3 OSCAT and FY-3E WindRAD, scored the same way and reported only under Details.
- **Per cell:** wind speed and components (stress-equivalent 10 m wind), the cell's own measurement time, and a status flag. Cells flagged for rain, land, sea ice or low quality are excluded.
- **Timing:** a satellite day is added around midday UTC on the following day, with late passes for two more days.
- **Access:** the Copernicus Marine toolbox (`copernicusmarine.open_dataset`), with a free account.
- **Format in this project:** GeoParquet, one file per day, with region and distance to the coast added.

## AI and physics forecasts (ECMWF)

- **AIFS Single:** ECMWF's machine-learning weather model. **IFS:** ECMWF's physics-based weather model. **AIFS ENS and IFS ENS:** their ensembles (many slightly different runs that show the forecast's uncertainty).
- **Variables:** 10 m wind components, 00 UTC run, 6-hourly steps from 0 to 72 hours, area 56 to 71 N and 0 to 20 E.
- **Access:**
  - AIFS Single and both ensembles: dynamical.org Icechunk Zarr stores on public cloud storage, read without credentials.
  - IFS: ECMWF open data in GRIB2 on its public cloud mirror. Only the needed messages are downloaded, using the byte offsets in each file's `.index` file, then decoded with ecCodes through cfgrib.
  - Fallback: when a Zarr copy is late, the same run is read from GRIB2 open data. The IFS ENS open data has no control member, so a fallback run has 50 members.
- **Check:** a cross-check of the Zarr copies against GRIB2 open data on sample runs found every difference within the packing precision of the two formats (dynamical.org keeps 6 mantissa bits).

## Regional forecast (MET Norway)

- **MEPS:** MET Norway's regional physics-based weather model, 2.5 km grid, run by the MetCoOp collaboration. Deterministic member of the 00 UTC run, read to 48 hours for the history and to 66 hours for the next-3-days product (the model's range is about 2.7 days, so it takes part in lead days 1 and 2 only).
- **Access:** OPeNDAP on MET Norway's THREDDS server, with a small DAP2 reader in this project, one request at a time and a descriptive user agent.
- **Processing:** winds are on the model grid's own axes, so they are rotated to east and north. They are then averaged over the MEPS grid points inside each 0.25 degree cell whose land fraction is below one half. A cell gets a value only if at least half of its points are sea.

## Regions and named areas

- **Regions** (Shapefile in `data/regions`): North Sea, Norwegian Sea, Skagerrak, Coastal waters (sea within 50 km of the coast in the North Sea and Norwegian Sea), drawn by this project. Land from Natural Earth 1:10m land polygons.
- **Offshore wind areas:** NVE "Havvind", the areas Utsira Nord and Sørlige Nordsjø II.
- **Fairways:** Kystverket "Hovedled og biled", main fairways drawn on the map. Three exposed passages (Hustadvika, Vestfjorden, Ytre Oslofjord) have their own 3-day series.
- **Cells of a named area:** a spatial join in DuckDB with its spatial extension (`AREA_CELLS_SQL` in `src/mfv/named_areas.py`) over the GeoParquet files of named areas and grid cells. Both are projected to the European equal-area grid (EPSG:3035), fairway lines are widened by 3 km, and every sea cell whose box touches an area belongs to it. A test checks the join against the same join in GeoPandas.

## Volumes

Measured volumes per source and day are recorded in the ingest logs (`data/work/logs/ingest_*.jsonl`, exact bytes for every read).
