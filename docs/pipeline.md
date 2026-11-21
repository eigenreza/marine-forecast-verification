# Pipeline

## Flows

All stages are [Prefect 3](https://www.prefect.io) flows and tasks in `src/mfv/flows.py`. Live runs use an ephemeral Prefect server inside the GitHub Actions runner. For development and backfills, `docker compose up` starts a local Prefect server with a browsable run history.

| Flow | What it does |
|---|---|
| `satwind_ingest` | Copernicus Marine L3 scatterometer winds, subset to the area, status flags decoded (rain, land, ice, quality), one GeoParquet file per satellite day |
| `ecmwf_ingest` | AIFS Single and both ensembles from dynamical.org Zarr (area subset), IFS from GRIB2 byte ranges; GRIB2 open data replaces a Zarr copy that is late |
| `metno_ingest` | MEPS control member over OPeNDAP, rotated to east and north, averaged over the sea part of each 0.25 degree cell |
| `collocate` | Every satellite cell with every forecast at its own time and position |
| `verify` | Daily DuckDB statistics, one task per day, cached on the input checksum and the SQL text |
| `daily` | The daily run: catch-up of missed days, ingest, collocate, correct, verify, corrected forecast, checks, bulletin, publish |
| `weekly` | Training table update, challenger training and promotion decision, drift report, publish |
| `backfill` | Replays any period through ingest, collocation and verification |

The command line runs every flow: `mfv daily`, `mfv weekly`, `mfv backfill --start ... --end ...`, and each stage on its own (`mfv ingest-forecasts`, `mfv ingest-satwind`, `mfv collocate`, `mfv verify`).

## Retries, caching and limits

- Ingest tasks retry with growing delays. A source that answers "slow down" (HTTP 429 or 503) is given at least 15 seconds, then exponential backoff with jitter.
- Every flow is idempotent: re-running a day replaces that day's outputs exactly. Forecast cubes have their time axis allocated in advance, so a day is a region write.
- Verification is cached per day on the SHA-256 of the collocated file and a hash of the generated SQL. A changed input or a changed rule re-scores the day.
- Request limits per process: at most 2 requests to MET Norway, 4 range requests to ECMWF data and 8 concurrent chunk reads from dynamical.org. Flows run at most 4 tasks at a time.
- A collocation log records which forecast runs each day used, so a day is redone when a missing run arrives later.

## Schedules

- **Daily, 13:17 UTC:** after the satellite product's midday update and after every 00 UTC run is published. An odd minute, because scheduled runs on the hour are often delayed.
- **Weekly, Sunday 16:23 UTC:** retraining, drift, housekeeping.
- The last three satellite days are re-processed every run, because the satellite product adds late passes for two days. If runs were missed, the next run starts from the day after the newest satellite file and catches up by itself.

## Publishing

The publish step writes everything into a staging folder: score tables, collocations (last 90 days), satellite cells, error fields and corrected forecasts (last 14 days), the verification cube, the site's JSON files, operations data and the STAC catalogue. It runs the quality checks on the staged files, then writes `data/manifest.json` with every file's size and SHA-256 checksum. Retention keeps the site well under the GitHub Pages size limit.

## State and safety

The repository holds no daily data. The published site is the state:

1. A run on a fresh runner downloads the previous publish and checks every file against the previous manifest. Any missing file or checksum mismatch stops the run before it publishes, so the site stays as it was, and an alert is raised.
2. It restores the run log, alerts, per-day score tables, the model registry and champion, the bulletins and the recent corrected forecasts from that copy.
3. Files it does not rebuild (older collocations, fields, satellite cells, day files) are carried forward from the previous publish.
4. A publish that would shrink the data by more than 10% beyond what the retention rules remove is refused.
5. The training table for the weekly retrain lives in the Actions cache, a second copy of the state.

Site and data are deployed together, so the site never reads data of another version. Every data file carries a `schema_version`, and the site refuses a version it does not know.

## Backfill

The history starts on 26 Feb 2025 (the first day with AIFS Single, IFS and the satellites) and on 2 Jul 2025 for the ensembles. `mfv backfill` replays any period day by day through the same flows.
