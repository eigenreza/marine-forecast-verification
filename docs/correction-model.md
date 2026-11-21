# Correction model

The corrected forecast combines the raw forecasts into one calibrated forecast of 10 m wind speed with ranges. It is shown and scored only on days it did not learn from.

## Target and inputs

- **Target:** the satellite wind speed at each collocated cell. Direction is not corrected.
- **Inputs, all known at forecast time:** AI, physics and regional forecast speed and components (the regional forecast is missing on lead day 3 and stays missing), mean and spread of both ensembles, lead hours, region, position, time of day and day of year (both as sine and cosine), distance to the coast. With the longer training window, an indicator for days after the model change of 12 May 2026.
- **Training table:** a seeded random sample of the scored cells of each satellite day and lead day.

## Models

1. **Baseline, EMOS** (ensemble model output statistics): a normal distribution truncated at zero, whose mean is linear in the AI and physics forecasts and both ensemble means, and whose variance is linear in the two ensemble variances. Fitted by minimizing CRPS (closed form for the truncated normal), one fit per lead day.
2. **Main, quantile boosting:** LightGBM gradient boosting, one model per quantile level (2.5, 10, 25, 50, 75, 90 and 97.5%). The quantiles are sorted so they never cross.
3. **Conformal calibration:** on a separate, more recent window of whole days, conformalized quantile regression widens or narrows the 50, 80 and 95% ranges so they contain the satellite value as often as they claim. The median does not move.

## Evaluation

Strictly forward in time, split by whole days:

- Initial version: training up to a cutoff 42 days before the end of the history, calibration on the next 14 days, test on the 28 days after that.
- **Training window test:** training from 12 May 2026 against training from 26 Feb 2025 (with the model-change indicator), on the same held-out days. The longer window is kept only if its CRPS is clearly lower.
- **Scores on held-out days:** CRPS, RMSE of the median, coverage of each stated range, reliability (stated level against the observed share below it), against every raw forecast and both ensembles, by lead day, region and wind class.
- **Diagnostic:** leave one region out (train without it, score on it), because the model learns at satellite cells and pass times but is applied everywhere.

The CRPS of the corrected forecast comes from its 7 quantiles, which leaves out the outer tails. For a calibrated forecast this reads a little lower than a full CRPS. The size of that effect is computed by simulation and stated with the results.

Results of the current version: [README](../README.md#results), generated from [results/frozen.json](results/frozen.json).

## Registry, retraining and promotion

- **Registry:** `data/model/registry.json`, published with the data, holds the champion (the version in use) and the challenger (the newest candidate), their training periods, their scores on held-out days and every decision. The champion's model files are published next to it, so a fresh runner can restore and apply it. MLflow (local file store) keeps the experiments during development.
- **Weekly retraining:** a challenger is trained up to the latest day minus 21, calibrated on the next 7 days and compared with the champion on the latest 14 days, which neither model saw.
- **Promotion rule:** the challenger replaces the champion only if its CRPS is at least 1% lower with a 95% paired-bootstrap interval of the difference that leaves out zero, and its 80% and 95% ranges each hold within 3 percentage points of nominal on the comparison days. Otherwise the champion stays.

## Drift

Weekly, written to `data/model/drift.json`:

- **Input drift:** population stability index of each key input (AI, physics and regional speed, both ensemble spreads) over the latest 7 days against the training window, warning at 0.10, alert at 0.25, with the Kolmogorov-Smirnov statistic alongside.
- **Skill drift:** the corrected forecast's 14-day RMSE more than 15% above its 90-day value, or its 80% range holding less than 72 times in 100 over 14 days, raises an alert.

## Where it can and cannot be trusted

- It learns only where and when satellites pass: mostly open sea away from the coast, at the satellites' pass times. It is applied to every sea cell at every 6-hourly step. Near the coast, and at hours the satellites never see, it has no direct evidence.
- Strong winds are rare in the training data, so its ranges there rest on few examples.
- It inherits the satellites' own error: it predicts what a scatterometer would measure, not the true wind.
- It needs the AI and physics forecasts of the day. Without them there is no corrected forecast.
