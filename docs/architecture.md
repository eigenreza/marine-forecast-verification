# Architecture

The project has four parts: a daily pipeline, the published data, a static site and a small API.

```
Sources                       Pipeline (Prefect flows, Python)                 Published (GitHub Pages)
Copernicus Marine  ──┐        ingest ─ collocate ─ correct ─ verify ─┐          data/  (Parquet, GeoParquet,
ECMWF open data    ──┤──────► (Zarr cubes)  (GeoParquet)  (DuckDB)   ├─ publish ► COG, NetCDF, Zarr, STAC,
dynamical.org Zarr ──┤        corrected forecast ─ bulletin ─ ops ───┘          JSON for the site)
MET Norway THREDDS ──┘                                                          site/  (React build)
                                                                                     │
                              API (FastAPI, Azure App Service F1) ◄── local copies ──┘
                              scores · forecast at a point · catalogue · questions (Groq)
```

## Pipeline

Python 3.12, one package (`src/mfv`) and one command line (`mfv`). The stages are Prefect 3 flows (see [pipeline](pipeline.md)):

- **Ingest:** scatterometer winds through the Copernicus Marine toolbox, ECMWF forecasts from dynamical.org Icechunk Zarr stores and GRIB2 open data (byte ranges), MET Norway MEPS over OPeNDAP. Forecasts go into one local Zarr cube per model on the 0.25 degree grid, one 00 UTC run per day.
- **Collocate:** every satellite cell is matched with every forecast at its own observation time and position, for lead days 1 to 3. One GeoParquet file per satellite day.
- **Correct:** the champion correction model adds calibrated quantiles to the collocated rows of the days it did not learn from.
- **Verify:** DuckDB SQL computes daily sums (counts, sums of errors and squared errors) for every forecast, lead day, region, wind class and observation set. Any period score is a re-pooling of these sums.
- **Products and publish:** daily error fields (COG, NetCDF, a Zarr cube), the corrected 3-day forecast, the STAC catalogue, the site's JSON files, the bulletin and the operations data, written to a staging folder, checked and then published.

## Published data

Everything the site shows is a static file next to it, listed in `data/manifest.json` with sizes and SHA-256 checksums. The published data is also the pipeline's state: a fresh runner starts from it (see [pipeline](pipeline.md#state-and-safety)).

## Site

React, TypeScript and Vite, built to static files. MapLibre GL draws the maps on OpenFreeMap vector tiles, Observable Plot draws the charts. Only the question box and clicked-point forecasts call the API. The site stays fully useful when the API is asleep or down.

## API

FastAPI on the Azure App Service free tier. It copies the small published tables to local disk every 30 minutes and answers from them (see [API](api.md)).

## Repository layout

| Path | Contents |
|---|---|
| `src/mfv/sources` | Readers: GRIB2 byte ranges, dynamical.org Zarr, MET Norway OPeNDAP |
| `src/mfv/ingest` | Forecast cubes, MEPS regridding, satellite cells |
| `src/mfv/verify` | Lead days, collocation maths, scores, bootstrap, ensemble scores |
| `src/mfv/pipeline` | Collocation and verification drivers, period scores, daily products |
| `src/mfv/correct` | Correction model: features, EMOS, quantile boosting, calibration, registry, drift |
| `src/mfv/products` | Fields, corrected forecast, STAC, the site's JSON files |
| `src/mfv/ops` | Run log, freshness, quality checks, alerts |
| `src/mfv/api` | HTTP API, fixed queries, agent and its evaluation |
| `src/mfv/flows.py` | Prefect flows |
| `src/mfv/publish.py` | Publishing, manifest, safety rules, state restore |
| `web/` | The site |
| `schemas/` | JSON Schemas of the site's data files |
| `infra/` | Terraform and API packaging |
| `.github/workflows` | CI, daily and weekly workflows |
