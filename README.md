# Marine forecast verification

Every day, this project checks how well AI and physics weather forecasts predicted the wind at sea off Norway, using wind measured from satellites. It also builds a corrected forecast that combines them and says how sure it is.

**Live demo: https://eigenreza.github.io/marine-forecast-verification/**

## The question and the answer

How good are AI and physics weather forecasts of wind at sea off Norway when satellites check them every day, and can a small correction model that combines them do better and say honestly how sure it is?

<!-- generated:answer -->
Over 26 Feb 2025 to 20 Nov 2026 (632 days, 3,073,948 satellite measurements per forecast, 1 day ahead):

- **Lowest typical error, 1 day ahead:** the AI forecast, 1.24 m/s, against 1.26 m/s for the physics forecast.
- **AI against physics at sea:** the AI forecast's typical error relative to the physics forecast is -1.8% on lead day 1, -2.7% on lead day 2, -6.7% on lead day 3; clear on lead days 1, 2, 3.
- **Ensembles, 1 day ahead:** spread-to-error ratio AI ensemble (AIFS ENS) 0.72, Physics ensemble (IFS ENS) 0.88 (1 is well calibrated; below 1 means the ensemble is too confident).
- **Corrected forecast** (held-out 24 Oct 2026 to 20 Nov 2026, 1 day ahead): typical error 0.96 m/s against 1.22 m/s for the best raw forecast; its 80% and 95% ranges held 84 and 96 times in 100.
<!-- /generated:answer -->

The live demo shows the same scores for every new day.

## How it works

This is forecast verification: numerical weather prediction (physics-based models) and machine-learning weather prediction (an AI weather model) are checked against satellite observations of the wind at sea. The environmental data are of two kinds: atmospheric data (wind forecasts) and oceanographic data (sea-surface winds measured from space).

- **Satellites:** scatterometers (satellite radars that measure wind speed and direction over the sea from the roughness of the surface) on Metop-B and Metop-C, from the Copernicus Marine Service, on 0.25 degree cells, each with its own observation time.
- **Forecasts:** AIFS (ECMWF's machine-learning weather model), IFS (ECMWF's physics-based weather model), their ensemble forecasts, and MEPS (MET Norway's regional physics-based weather model), all from the 00 UTC run.
- **Matching:** every satellite cell is matched with every forecast at the cell's own time and position, for forecasts made 1, 2 and 3 days ahead. Forecasts are compared on exactly the same cells.
- **Scores:** typical error (root mean square error), bias, the share of places within 2 m/s, how often each forecast was closest, and for probabilistic forecasting CRPS (continuous ranked probability score, the probabilistic counterpart of the typical error) and the ensembles' calibration. Uncertainty intervals come from resampling whole weeks of days.
- **Corrected forecast:** a post-processing model. Gradient boosting (LightGBM, a machine learning method) predicts seven quantiles of the satellite wind from all forecasts, conformal prediction calibrates its ranges so they hold as often as they claim, and a weekly retrain replaces the champion with the challenger only when it is clearly better on weeks neither has seen. MLflow tracks the experiments, a published model registry records every decision, and drift monitoring watches the inputs and the skill. Together this is the MLOps side of the project.
- **Data pipelines:** ETL as [Prefect](https://www.prefect.io) flows (orchestration with retries, caching, concurrency limits and schedules) that ingest, transform, validate and catalogue every product. Metadata standards (STAC, CF conventions, JSON Schemas) make the data discoverable, and the STAC catalogue supports data discovery by collection and date.
- **Every day,** a scheduled workflow in GitHub Actions (Linux runners) runs the pipeline, re-processes the last three satellite days, applies the corrected forecast, writes a plain-language bulletin with a large language model (LLM) whose numbers are filled in by code, checks data quality and freshness, raises alerts, and publishes the data and the site to GitHub Pages. This unattended daily operation runs every day without anyone at the keyboard, with monitoring, alerting and a runbook for incidents.
- **An API** (FastAPI with OpenAPI docs, on Azure App Service, free plan) serves scores, the corrected forecast at a point, catalogue search and a question box backed by an agent that uses tool calling with read-only tools. The agent has its own evaluation set.
- **Named areas:** offshore wind areas and the main shipping fairways off Norway, each with a 3-day corrected forecast.
- **Engineering:** Python and SQL (DuckDB), a React and TypeScript site, unit testing and automated testing in CI/CD (the verification metrics and the collocation were written test-driven, tests first), Docker for containerization of the local stack, infrastructure as code with Terraform for the Azure cloud hosting, Git, and scripting for Windows and UNIX/Linux (`run.ps1`, `run.sh`).

More: [architecture](docs/architecture.md), [pipeline](docs/pipeline.md), [verification](docs/verification.md), [correction model](docs/correction-model.md), [bulletin and agent](docs/bulletin-and-agent.md), [operations](docs/operations.md).

## Data and licences

| Source | Used for | Licence |
|---|---|---|
| Copernicus Marine Service, WIND_GLO_PHY_L3_NRT_012_002 ([doi:10.48670/moi-00182](https://doi.org/10.48670/moi-00182)) | Satellite winds | Copernicus Marine Service licence |
| ECMWF open data (AIFS, IFS, AIFS ENS, IFS ENS) | Forecasts | CC BY 4.0 and ECMWF terms of use |
| dynamical.org Zarr copies of ECMWF data | AIFS and ensemble reading | CC BY 4.0 (ECMWF data) |
| MET Norway THREDDS (MEPS) | Regional forecast | NLOD and CC BY 4.0 |
| NVE, Kystverket | Offshore wind areas, fairways | NLOD 1.0, NLOD 2.0 |
| Natural Earth | Coastline | Public domain |
| OpenFreeMap, OpenStreetMap | Basemap | MIT (tiles service), ODbL (map data) |

Exact attribution texts: [DATA_NOTICE.md](DATA_NOTICE.md). Code: MIT.

## Formats and tools

| Format or tool | Where it is used |
|---|---|
| GRIB2 (cfgrib, ecCodes) | IFS forecasts read with HTTP byte ranges from ECMWF open data |
| Zarr | dynamical.org AIFS and ensemble stores (Icechunk), local forecast cubes, the published verification cube |
| NetCDF-4 / HDF5 | MET Norway forecasts over OPeNDAP, CF-compliant verification fields and corrected forecasts |
| GeoTIFF / COG | Daily error fields and corrected forecast previews (Rasterio, GDAL) |
| GeoParquet | Satellite cells and collocations |
| Shapefile | Regions, offshore wind areas, fairways |
| STAC | Static catalogue of every published product |
| DuckDB SQL | Every score and aggregation, and the agent's fixed queries |
| Xarray | Forecast fields, cubes, NetCDF and Zarr |
| Prefect | Flows, retries, caching, concurrency limits, schedules, backfill |
| LightGBM, MLflow | Correction model, experiments and model registry |
| FastAPI | HTTP API with OpenAPI docs |
| React, TypeScript, Vite, MapLibre GL | The demo site |
| Docker, Terraform, GitHub Actions | Local stack, Azure hosting, CI and daily runs |

## Results

Frozen evaluation period (the backfill). Generated from [docs/results/frozen.json](docs/results/frozen.json) by `mfv report`.

<!-- generated:results -->
**Lead day 1** (with the regional forecast, same satellite cells for every forecast; typical error with 95% interval)

| Forecast | Typical error (m/s) | Bias (m/s) | Within 2 m/s | Closest | Skill vs physics (negative is better) | Measurements |
|---|---|---|---|---|---|---|
| AI (ECMWF AIFS) | 1.24 (1.18 to 1.31) | -0.53 | 91 of 100 | 33 of 100 | -1.8% (clear) | 3,073,948 |
| Physics (ECMWF IFS) | 1.26 (1.20 to 1.32) | -0.41 | 90 of 100 | 29 of 100 | reference | 3,073,948 |
| Regional (MET Norway MEPS) | 1.26 (1.21 to 1.30) | -0.01 | 90 of 100 | 38 of 100 | -0.6% | 3,073,948 |

**Lead day 2** (with the regional forecast, same satellite cells for every forecast; typical error with 95% interval)

| Forecast | Typical error (m/s) | Bias (m/s) | Within 2 m/s | Closest | Skill vs physics (negative is better) | Measurements |
|---|---|---|---|---|---|---|
| AI (ECMWF AIFS) | 1.54 (1.46 to 1.63) | -0.66 | 85 of 100 | 35 of 100 | -2.7% (clear) | 3,069,906 |
| Physics (ECMWF IFS) | 1.59 (1.50 to 1.66) | -0.44 | 84 of 100 | 31 of 100 | reference | 3,069,906 |
| Regional (MET Norway MEPS) | 1.65 (1.58 to 1.72) | +0.00 | 82 of 100 | 34 of 100 | +4.2% (clear) | 3,069,906 |

**Lead day 3** (global forecasts, same satellite cells for every forecast; typical error with 95% interval)

| Forecast | Typical error (m/s) | Bias (m/s) | Within 2 m/s | Closest | Skill vs physics (negative is better) | Measurements |
|---|---|---|---|---|---|---|
| AI (ECMWF AIFS) | 1.95 (1.83 to 2.07) | -0.75 | 76 of 100 | 52 of 100 | -6.7% (clear) | 3,069,666 |
| Physics (ECMWF IFS) | 2.09 (1.97 to 2.20) | -0.49 | 74 of 100 | 48 of 100 | reference | 3,069,666 |

**By region, 1 day ahead** (typical error, m/s)

| Region | AI | Physics | Regional | Measurements |
|---|---|---|---|---|
| North Sea | 1.18 | 1.17 | 1.15 | 367,421 |
| Norwegian Sea | 1.25 | 1.28 | 1.27 | 2,706,501 |
| Skagerrak | too few to tell | too few to tell | too few to tell | 0 |
| Skagerrak (near-coast set) | too few to tell | too few to tell | too few to tell | 5 |
| Coastal waters | too few to tell | too few to tell | too few to tell | 26 |
| Coastal waters (near-coast set) | 1.43 | 1.37 | 1.35 | 12,840 |

**Ensembles** (CRPS in m/s with 95% interval; lower is better)

| Ensemble | Lead day | CRPS | Spread / error | Measurements |
|---|---|---|---|---|
| AI ensemble (AIFS ENS) | 1 | 0.628 (0.597 to 0.662) | 0.72 | 2,493,546 |
| Physics ensemble (IFS ENS) | 1 | 0.627 (0.597 to 0.659) | 0.88 | 2,493,546 |
| AI ensemble (AIFS ENS) | 2 | 0.746 (0.709 to 0.785) | 0.89 | 2,488,043 |
| Physics ensemble (IFS ENS) | 2 | 0.753 (0.714 to 0.793) | 0.98 | 2,488,043 |
| AI ensemble (AIFS ENS) | 3 | 0.922 (0.876 to 0.973) | 0.97 | 2,483,282 |
| Physics ensemble (IFS ENS) | 3 | 0.929 (0.877 to 0.980) | 1.03 | 2,483,282 |

**Corrected forecast, held-out days 24 Oct 2026 to 20 Nov 2026** (trained to 9 Oct 2026, calibrated to 23 Oct 2026)

| Lead day | Forecast | CRPS (m/s) | Typical error of median or forecast (m/s) |
|---|---|---|---|
| 1 | Corrected | 0.490 | 0.96 |
| 1 | EMOS baseline | 0.513 | 1.01 |
| 1 | AI (ECMWF AIFS) |  | 1.22 |
| 1 | Physics (ECMWF IFS) |  | 1.28 |
| 1 | Regional (MET Norway MEPS) |  | 1.34 |
| 1 | AI ensemble (AIFS ENS) | 0.635 | 1.17 |
| 1 | Physics ensemble (IFS ENS) | 0.648 | 1.16 |
| 2 | Corrected | 0.589 | 1.15 |
| 2 | EMOS baseline | 0.603 | 1.18 |
| 2 | AI (ECMWF AIFS) |  | 1.44 |
| 2 | Physics (ECMWF IFS) |  | 1.57 |
| 2 | Regional (MET Norway MEPS) |  | 1.61 |
| 2 | AI ensemble (AIFS ENS) | 0.713 | 1.34 |
| 2 | Physics ensemble (IFS ENS) | 0.748 | 1.38 |
| 3 | Corrected | 0.745 | 1.44 |
| 3 | EMOS baseline | 0.734 | 1.42 |
| 3 | AI (ECMWF AIFS) |  | 1.77 |
| 3 | Physics (ECMWF IFS) |  | 1.91 |
| 3 | AI ensemble (AIFS ENS) | 0.835 | 1.57 |
| 3 | Physics ensemble (IFS ENS) | 0.869 | 1.63 |

Coverage of the stated ranges (all lead days): 50% range 52 of 100, 80% range 84 of 100, 95% range 96 of 100. The corrected forecast's CRPS comes from its 7 quantiles, which reads about 4% lower than a full CRPS of the same forecast.

Leave-one-region-out diagnostic (trained without the region, scored on it, held-out days, all lead days):

| Region | CRPS with | CRPS without | Difference (95% interval) | 80% range holds, without |
|---|---|---|---|---|
| North Sea | 0.611 | 0.636 | +0.025 (-0.004 to +0.052) | 78 of 100 |
| Norwegian Sea | 0.608 | 0.603 | -0.005 (-0.018 to +0.008) | 78 of 100 |
<!-- /generated:results -->

## How to run

Windows (PowerShell):

```powershell
.\run.ps1 setup
.\run.ps1 test
.\run.ps1 daily
.\run.ps1 web
```

Linux or macOS:

```sh
./run.sh setup
./run.sh test
./run.sh daily
./run.sh web
```

The daily run needs Copernicus Marine credentials (`COPERNICUSMARINE_SERVICE_USERNAME`, `COPERNICUSMARINE_SERVICE_PASSWORD`, free registration) and, for the bulletin, an API key for the language model service (`LLM_API_KEY`). Without the key the bulletin falls back to a template. A backfill replays any period: `.\run.ps1 backfill 2026-11-01 2026-11-20`. `docker compose up` starts a local Prefect server and the API.

## Tests

`.\run.ps1 test` runs the linter and the unit tests (verification metrics and collocation were written test first). The CI workflow also validates the STAC catalogue and the data schemas, checks that the README tables match the frozen results, builds the site and runs accessibility checks.

## Limits

- The satellite value is a measurement with its own error, not the truth. That error is in every score and is the same for every forecast.
- On the day itself, the forecasts have already seen earlier satellite passes through data assimilation, so short-range scores are not fully independent of the satellites.
- Scatterometers measure stress-equivalent wind, which differs slightly from the true 10 m wind in stable or unstable air. Every forecast is compared the same way.
- Coastal waters and the Skagerrak have few usable measurements because the satellite footprint touches land. They are reported separately.
- The corrected forecast learns where and when satellites pass and is applied to every sea cell at every hour.

## Further work

- The 0.125 degree coastal ASCAT datasets, to cover coastal waters and the Skagerrak.
- Significant wave height against satellite altimeters, with the same pipeline.
- More forecasts in the comparison as their open data becomes available.

Developed by Reza Azad Gholami.
