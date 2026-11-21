# Decisions

The main technical choices and why they were made.

## Data and area

- **Area 56 to 71 N, 0 to 20 E:** where the MEPS domain, the satellites and the seas off Norway overlap. MEPS reaches well beyond it in every direction, so every cell of the area can have a regional value.
- **History from 26 Feb 2025:** the first day with AIFS Single, IFS and the satellites all available. Ensembles from 2 Jul 2025 (AIFS ENS's first day). Model-change points kept for splits: 12 May 2026 (AIFS v2 and IFS cycle 50r1) and 20 Oct 2026 (ECMWF reduced the packing precision of all open data).
- **Zarr copies for AIFS and the ensembles, GRIB2 for IFS:** the dynamical.org stores give an area subset of 51 members in a few reads. A cross-check against GRIB2 open data on sample runs agreed within the packing precision of both formats. IFS is read from GRIB2 byte ranges because only the needed messages are downloaded. Late Zarr copies fall back to GRIB2.
- **MEPS averaged over the sea part of each cell,** not sampled at the center: a point sample of a fine grid is penalized twice for small displacements, and the satellite cell is itself an area average. Grid-relative winds are rotated to east and north with the angle taken from the grid's coordinates (checked against the exact Lambert conformal convergence).
- **Regions drawn by this project:** North Sea, Norwegian Sea, Skagerrak (kept whole because it is narrow), coastal waters within 50 km of the coast. The east limit of the Norwegian Sea runs over land, so the Gulf of Bothnia stays out.

## Verification

- **Rules fixed before any score was computed** (see [verification](verification.md)).
- **The satellite land flag:** it is set on nearly every Metop observation within 50 km of the coast. The main scores keep the strict rule, and a separate near-coast set (land flag ignored for cells whose center is at sea) gives numbers for the Skagerrak and the coastal waters under Details.
- **Daily sums, not daily scores:** each day stores counts and sums, so every period score is pooled exactly and the bootstrap can resample whole days.
- **Moving-block bootstrap with 7-day blocks:** errors on neighboring days are correlated.

## Correction model

- **Quantile boosting with conformal calibration** as the main model, EMOS as the baseline. The boosting model uses every forecast and the place and time. Conformal calibration makes the ranges hold without assuming a distribution.
- **Training window:** chosen by the frozen test (from the model change of 12 May 2026, or the whole history with an indicator for days after it).
- **Only out-of-sample days are shown and scored.** The corrected forecast's first day is the day after its calibration window.
- **Promotion only on a clear gain** (at least 1% lower CRPS with an interval that leaves out zero, and ranges that hold within 3 points of nominal), so a worse model never replaces a better one.

## Operations and hosting

- **The published site is the pipeline's state.** Nothing daily is committed. A run starts from the previous publish, checked against its manifest, and refuses to publish on any mismatch or unexplained shrinkage.
- **Site and data in one Pages deployment,** so the site never reads data of another version.
- **Freshness judged in the visitor's browser,** so a stopped pipeline shows as late even though its last file says everything was fine.
- **API answers from local copies and a cache,** because the free tier gives 60 CPU minutes a day and sleeps when idle.
- **The language model never produces a number:** the bulletin fills placeholders in code and is checked before publishing, and the agent can only call fixed, parameterized, read-only tools.
- **Map library version:** MapLibre GL 6.x, because earlier versions carry a security advisory. It is larger than older versions, and the Today page still meets its performance target.
