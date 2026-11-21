# Infrastructure

Everything runs on free tiers.

## GitHub Actions

| Workflow | When | What |
|---|---|---|
| `ci.yml` | Every push | Lint, unit tests, STAC and schema validation, README tables against the frozen results, hygiene scan, web build with bundle sizes, every tab at phone and laptop widths with axe-core, Lighthouse on Today |
| `daily.yml` | 13:17 UTC | The daily run (Prefect flows in ephemeral mode), then the site and data deployed together to GitHub Pages |
| `weekly.yml` | Sunday 16:23 UTC | Retraining and promotion decision, drift report, deploy; keeps the scheduled workflows enabled; deletes workflow runs and Pages deployments older than 60 days |
| `seed.yml` | Once, by hand, before the first daily run | Deploys the history computed by the backfill as the site's first version (from two archives attached to a temporary release, every file checked against the manifest) and stores the training state for the weekly run. Every later run starts from the live site |

Secrets (repository settings): `CMEMS_USERNAME`, `CMEMS_PASSWORD` (Copernicus Marine account), `LLM_API_KEY` (language model service), `SCAN_KEY` (hygiene scan). Variable: `API_URL` (the API's address, built into the site). Secrets are never printed and never written to the published data.

**Keeping the schedule alive:** GitHub disables scheduled workflows in a public repository after 60 days without commits, and this repository gets no daily commits by design (daily data is published to Pages, never committed). The weekly workflow re-enables both scheduled workflows through the API, which resets the counter.

## GitHub Pages

The site and its data are one Pages deployment. Limits from GitHub's documentation: a published site of at most 1 GB, a soft bandwidth limit of 100 GB a month, deployments that time out after 10 minutes. The retention rules keep the site well under half the size limit, and each tab's first data load stays small (see [pipeline](pipeline.md#publishing)).

## Azure App Service (API)

Terraform in `infra/terraform`: one resource group, one Linux App Service plan on the **F1 (free) tier** and one web app with Python 3.12. F1 gives 60 CPU minutes a day and 1 GB of memory and has no always-on, which is why the API answers from local copies and a cache, and why the site shows a waking state.

```sh
cd infra/terraform
terraform init
terraform apply -var subscription_id=<subscription>
```

The language model key is set outside Terraform, so the Terraform state never holds it:

```sh
az webapp config appsettings set --resource-group <name>-rg --name <name> --settings LLM_API_KEY=<key>
```

Deploying the API code: `.\infra\api\deploy.ps1 -App <name> -Group <name>-rg` packages `src/mfv` with the API's own small requirements (`infra/api/requirements.txt`) and deploys it as a zip. The Terraform state stays local and private.

If the region refuses another free Linux plan (Azure can limit them per region), set `-var location=<another European region>`.

## External services

| Service | Used for | Free basis | Published limits, and what this project does |
|---|---|---|---|
| GitHub Actions | Daily, weekly and CI runs | Free for public repositories | Standard runners, each limited to 6 hours of work per run. The daily run takes minutes |
| GitHub Pages | Site and data | Free for public repositories | See above: 1 GB site, 100 GB a month soft bandwidth, 10 minute deployments |
| Azure App Service | API | F1 (free) tier | 60 CPU minutes a day, 1 GB memory, no always-on. Answers come from local copies |
| Copernicus Marine | Scatterometer winds | Free account | No request limit published for the toolbox; one dataset read at a time |
| ECMWF open data on AWS | IFS and AIFS GRIB2 files | Open data, no account | No limit published; the shared bucket throttles busy files, so at most 4 byte-range requests at a time, with backoff on throttling answers |
| dynamical.org | IFS, AIFS and ensemble Zarr archives | Open data, no account | No limit published; at most 8 chunk reads at a time |
| MET Norway THREDDS | MEPS regional forecast | Open data, no account | No numeric limit published for THREDDS; at most 2 requests at a time |
| Groq | Bulletin text and question box | Free plan | For this model 30 requests a minute, 1,000 a day, 8,000 tokens a minute and 200,000 tokens a day (Groq's rate-limit page, matching the service's own rate-limit headers). The site allows 15 questions a day for everyone, and the bulletin uses at most 3 requests a day |
| OpenFreeMap | Map tiles | Free public instance, no key | No limit published for map views |

## Local stack

- `docker compose up` starts a Prefect server (http://localhost:4200) and the API (http://localhost:8000/docs). `docker compose run --rm pipeline mfv daily` runs the pipeline against the Prefect server.
- `run.ps1` and `run.sh` run every task on Windows and Linux.
- Before the hosted schedule, the daily cycle ran on a local schedule (Windows Task Scheduler) publishing to a local folder with the same layout as the site.

## Cost

Zero: GitHub Actions and Pages for a public repository, the Azure App Service F1 tier, the Groq free plan, and free accounts for Copernicus Marine.
