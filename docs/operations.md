# Operations

The pipeline runs every day without anyone at the keyboard. The Operations tab shows whether it is healthy now.

## Freshness

Each source has a freshness limit, measured from the time the newest data refers to (the end of the newest satellite day, or the time of the newest 00 UTC run):

| Source | Limit | Why |
|---|---|---|
| Satellite winds | 39 hours | The product adds a satellite day around midday UTC on the following day, so the day before must be there by the daily run |
| AI and physics forecasts | 39 hours | ECMWF publishes the 00 UTC run within hours, well before the daily run |
| Ensembles | 39 hours | Complete within hours; a late Zarr copy is replaced by GRIB2 open data |
| Regional forecast | 39 hours | MET Norway publishes the 00 UTC run within about 3 hours |

The newest data is about 13 hours old right after a daily run and about 37 hours old just before the next one, so 39 hours flags a day that a run should have brought within about 2 hours of that run.

The status word is computed in the visitor's browser against the current time. A pipeline that stopped therefore shows as late even though its last published file says everything was fine. If the last run finished more than 30 hours ago, the Operations tab says the run is overdue.

## Quality checks

Every run checks what it touched and what it publishes:

- **Satellite days:** expected variables, cells on the 0.25 degree grid inside the area, wind speeds in a physical range, observation times inside the day, the expected number of Metop passes.
- **Forecast runs:** share of values present, wind speeds in a physical range.
- **Collocations:** rows present, share of scored cells with both global forecasts.
- **Published files:** COGs open with a cloud-optimized layout and the right CRS, NetCDF files follow CF conventions, Parquet files open, the Zarr cube opens, every JSON file matches its schema, the STAC catalogue validates.

Failures are listed on the Operations tab under Details and raised as alerts.

## Alerts and incidents

Every finding has a stable key (for example a late source or a failed check). A new finding opens an alert, a finding that is no longer there clears it, and the cleared alert becomes an incident kept for 60 days. Alerts are written to `data/ops/alerts.json` and shown on the Operations tab. A failed run also fails its workflow, and GitHub notifies the repository owner by e-mail. There are no public issues.

## Run log and delivery times

`data/ops/run_log.json` holds one record per stage of every run (start, end, seconds, status, counts, error type and message), rolling 60 days. It survives the ephemeral Prefect server of the hosted runner because it is published with the data. Delivery times (hours from a forecast's run time to its storage by the pipeline) are shown under Details.

## Runbook

| Symptom | Likely cause | What to do |
|---|---|---|
| Satellite source late | The product is late, or a satellite stopped delivering | Wait one run: the next run catches up by itself. If it stays late for days, check the product's status page and whether the dataset version changed |
| Dataset version change (satellite) | Copernicus Marine retires dataset versions on announced dates | The ingest asks for the latest version. If quality checks fail after a change, compare the variables and flag definitions with the product manual and update `src/mfv/ingest/satwind.py` |
| A forecast late or missing | ECMWF or MET Norway delay, or the Zarr copy is late | Late Zarr copies are replaced by GRIB2 automatically. A missing MEPS run drops that day from the comparison with the regional forecast and the counts show it |
| Throttling (HTTP 429 or 503) | Busy public storage | Retried with backoff. A day that still fails is retried by the next run |
| "Publish refused: previous state unreadable" | The previous publish could not be read completely or a checksum did not match | The site stays as it was. Check the Pages deployment, then rerun the daily workflow. If the published data is damaged, restore it from the Actions cache copy |
| "Publish refused: smaller than retained data" | Files missing from the new publish | Look at the run log for the stage that produced nothing, fix, rerun |
| Stage failed | Error in a stage (message in the run log) | Rerun the daily workflow (every stage is idempotent). The outputs of the last good run stay published |
| Drift alert | Inputs or skill of the corrected forecast changed | Read `data/model/drift.json`. A model change at ECMWF or MET Norway is the usual reason. The weekly retrain adapts, and the promotion rule decides |
| Question box says live questions are unavailable | The language model service is down, slow or over its limit, or the API is asleep | Nothing to do: the rest of the site works. The daily cap resets at midnight UTC |
| Scheduled workflows disabled | GitHub disables schedules in quiet repositories | The weekly workflow re-enables them. If it was disabled too, enable it in the Actions tab |
