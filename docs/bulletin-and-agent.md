# Bulletin and question box

Both use a language model (`openai/gpt-oss-120b` on the Groq service, free plan). Neither may ever be the source of a number, and the site stays fully useful without them.

## Daily bulletin

1. The pipeline builds a fact list for the latest satellite day: the ranking of the forecasts by typical error, the best forecast's share of places within 2 m/s, the corrected forecast, the region where the best forecast missed most, the strongest measured wind, and the pipeline's freshness status. Every number and every forecast or region name is a placeholder such as `{best_rmse}`.
2. The model writes 120 to 200 words of plain English that use the placeholders and add no facts.
3. Code checks the text. It is rejected if it contains a digit or a number word of its own, the name of a forecast, model, organization or sea area outside a placeholder, a number placeholder used other than exactly once, an unknown placeholder, a ranking word ("best", "closest" and similar) in a sentence that does not name the best forecast, markup, or a dash character. Name placeholders may repeat (a repeated name adds no fact).
4. Code fills the placeholders. After three rejected attempts, or if the service fails, a template bulletin is published instead.

The bulletin is generated once per day by the pipeline and stored. Visitors only read the stored file. The Bulletin page says whether the day's text came from the language model or the template.

## Question box

A tool-calling agent: the model chooses among four read-only tools, the code runs them and returns the results, the model writes the answer.

| Tool | What it runs |
|---|---|
| `query_scores` | One fixed DuckDB query (pooled scores of every forecast) with parameters for lead day, region, wind class and window or dates |
| `get_runs` | The recent daily runs from the run log |
| `search_catalog` | The STAC catalogue, by collection and date |
| `get_forecast_at` | The corrected forecast at the nearest sea cell |

- The model never writes SQL. Tool arguments are checked against whitelists, queries are parameterized, results are capped at 50 rows, and a timer interrupts any query after 5 seconds.
- DuckDB runs on the API's local copy of the tables. After loading, external access is switched off and the configuration locked, so no query can read files or the network.
- Every answer shows the tool calls and the SQL they ran, under "How this was answered".

## Limits and abuse

- Questions up to 300 characters, at most 5 tool calls, 20 seconds in total once the service is awake, answers up to about 120 words of plain text (shown as text, no links or markup).
- Anything not about this site's data gets one fixed sentence. The system prompt and the key are never revealed.
- Per visitor: 10 questions an hour (the IP address is hashed with a random per-process salt and kept in memory only). For everyone: a daily cap set well below the service's free limits. Identical questions are answered from a cache until the data changes.
- When the service is down, slow or over its limit, the box says so in one line and the rest of the site is unaffected.

## Privacy

Questions are sent to the Groq service to be answered and are not stored by this site. The API keeps counts only: questions, outcomes, tool use and total seconds.

## Evaluation

30 questions with exact expected answers computed by code from a frozen snapshot of the score tables (`tests/fixtures/agent_eval`), including 5 off-topic or malicious questions that must be refused. An answer counts as correct when it names the expected forecast first, contains the expected number at the precision the question implies, or refuses where it should. The model's messages from a live run are recorded and replayed in CI, so CI makes no live calls. `mfv agent-eval --live` records a new run.

Accuracy of the latest recorded run: [results/agent_eval.json](results/agent_eval.json).
