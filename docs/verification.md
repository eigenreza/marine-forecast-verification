# Verification

The rules below were written down before any score was computed and have not changed since.

## Lead days

For satellite observations on day D (UTC), **lead day 1** is the 00 UTC run of day D (0 to 24 hours ahead), **lead day 2** the run of D minus 1 (24 to 48 hours) and **lead day 3** the run of D minus 2 (48 to 72 hours). The same definition is used everywhere.

## Collocation

- **Time:** each satellite cell's own observation time. Every model is taken at its 6-hourly steps and interpolated linearly in time, so every model gets the same time interpolation.
- **Space:** the 0.25 degree global models (AIFS, IFS, every ensemble member) are interpolated bilinearly to the cell center. MEPS is averaged over the sea part of each cell, because a point sample of a fine grid is penalized twice for small displacements and the satellite cell is itself an area average. MEPS speed is the mean of point speeds (the speed of the mean vector is biased low).
- **Ensembles:** each member is collocated, then reduced at once to the values the scores need: mean, variance, member count, fair CRPS and the rank of the satellite value among the members (ties broken at random with a fixed seed).

## Observation sets

- **Main:** Metop-B and Metop-C, no rain, land, ice or low-quality flag, cell center at least 25 km from the coast, inside a region.
- **Near-coast (Details only):** as main, but the "footprint touches land" flag is ignored for cells whose center is at sea. The satellite footprint reaches land well beyond the cell center, so this flag removes nearly every observation in the Skagerrak and the coastal waters. Satellite winds are less reliable here.
- **Secondary (Details only):** the other scatterometers with the main rules.

## Fair comparison

All forecasts in a comparison use exactly the same satellite cells for each day and lead day. Cells where any compared forecast is missing are dropped from that comparison and counted.

| Comparison | Forecasts | Lead days |
|---|---|---|
| With the regional forecast | AI, Physics, Regional (and Corrected on its out-of-sample days) | 1 and 2 |
| Three days | AI, Physics (and Corrected) | 1 to 3 |
| Ensembles | AI ensemble, Physics ensemble | 1 to 3 |

## Scores

The error is forecast speed minus satellite speed.

- **Typical error:** RMSE (root mean square error) pooled over every cell of the period, not an average of daily values.
- **Bias:** mean error. **Mean absolute error.**
- **Within 2 m/s:** share of cells with an error of at most 2 m/s, shown as "in N of 100 places".
- **How often closest:** per cell, the forecast with the smallest absolute error, ties split equally.
- **Skill against physics:** 100 times (RMSE of a forecast over RMSE of the physics forecast, minus 1), on the same cells. Negative is better.
- **Vector RMSE** and **direction error** (only where the satellite wind is above 5 m/s).
- **Wind classes:** 0 to 5, 5 to 10, 10 to 15, 15 to 20 and over 20 m/s, by satellite speed. Classing by the satellite value makes every forecast look too weak in strong winds and too strong in light winds, because the satellite's own error decides the class. The same scores classed by forecast speed are shown alongside.
- **Ensembles:** fair CRPS (continuous ranked probability score, unbiased for a finite number of members), spread-to-error ratio (ensemble spread over the RMSE of the ensemble mean, corrected for the member count; 1 is well calibrated), rank histogram.
- **Corrected forecast:** CRPS from its 7 quantiles (twice the trapezoid integral of the quantile scores), RMSE of the median, and how often its 50, 80 and 95% ranges contain the satellite value.

Every score is stored with its number of satellite cells and days.

## Intervals

95% intervals come from a **moving-block bootstrap** over days: blocks of 7 consecutive days, 2,000 resamples, fixed seed. Errors on neighboring days and neighboring cells are correlated, so resampling single cells would make intervals too narrow. Each resample re-pools the daily sums, so pooled scores are recomputed exactly. Differences between two forecasts use paired daily values and the same day draws. A difference is called **clear** only if its interval leaves out zero.

**Too few to tell:** any score from fewer than 30 cells or fewer than 5 days. On a single day the cell rule applies, and fewer than 200 cells adds "read with care".

## SQL

The daily statistics are DuckDB SQL over the collocated GeoParquet files (`src/mfv/pipeline/verify.py`). One query per comparison writes counts and sums for every combination of observation set, day, lead day, region and wind class (GROUPING SETS). Model names come from a whitelist before they reach the SQL text. A test checks every SQL score against the Python score functions on the same data.

## Limits

- The satellite value is a measurement with its own error, not the truth. That error is part of every score and is the same for every forecast.
- At lead day 1 the forecasts have already seen earlier satellite passes through data assimilation, so short-range scores are not fully independent of the satellites.
- Scatterometers measure stress-equivalent wind, which differs slightly from the true 10 m wind in stable or unstable air. Every forecast is compared the same way, so the difference cancels out of the comparison but not out of the absolute scores.
- Coastal waters and the Skagerrak have few measurements in the main set.

## Results

Results over the frozen evaluation period are in the [README](../README.md#results), generated from [results/frozen.json](results/frozen.json).
