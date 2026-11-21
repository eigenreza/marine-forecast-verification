# API

A small HTTP API (FastAPI) serves scores, the corrected forecast at a point, catalogue search and the question box. Interactive OpenAPI documentation is at `/docs` on the API host, the schema at `/openapi.json`.

It runs on the Azure App Service free tier, which sleeps when idle: the first request after a quiet spell can take up to a minute. The site wakes it in the background when a visitor opens Bulletin or Next 3 days.

## Endpoints

| Endpoint | Returns |
|---|---|
| `GET /health` | Status, latest satellite day, when the data was loaded, questions left today |
| `GET /scores` | Pooled scores of every forecast and the SQL that produced them. Parameters: `lead_day` (1 to 3), `region` (`all`, `north_sea`, `norwegian_sea`, `skagerrak`, `coastal_waters`), `wind_class` (`all`, `0` to `4`), `window` (`last_7_days`, `last_30_days`, `last_90_days`, `all`) or `start` and `end` (YYYY-MM-DD) |
| `GET /forecast` | Corrected wind speed for the next 3 days at the nearest sea cell: times and the 7 quantiles. Parameters: `lat`, `lon` |
| `GET /catalog/search` | STAC items with links to their files. Parameters: `collection`, `start`, `end`, `limit` |
| `POST /ask` | Answer to a question about the data (`{"question": "..."}`), with the tool calls and SQL used |
| `GET /stats` | Counts of questions, outcomes and tool use (no question text) |

## Examples

```sh
curl "https://<api-host>/scores?lead_day=1&region=north_sea&window=last_30_days"
curl "https://<api-host>/forecast?lat=59.3&lon=4.5"
curl "https://<api-host>/catalog/search?collection=verification-fields&start=2026-11-01"
curl -X POST "https://<api-host>/ask" -H "Content-Type: application/json" \
     -d '{"question": "Which forecast was best last week in the North Sea?"}'
```

## Design for a free plan

- **Data:** at start and every 30 minutes, a background thread copies the small published tables it needs (listed in the site's manifest, checksums verified) to local disk. Requests never read the published site.
- **Cache:** answers are cached in memory per data version.
- **Rate limits:** 120 requests a minute and 10 questions an hour per visitor (IP addresses hashed with a random salt, in memory only), and a daily cap on questions for everyone.
- **Safety of queries:** fixed, parameterized SQL on an in-memory DuckDB with external access switched off (see [bulletin and agent](bulletin-and-agent.md)).
- **CORS:** only the site's origin may call it from a browser.

Running locally: `.\run.ps1 api` (Windows) or `./run.sh api`, then open http://localhost:8000/docs.
