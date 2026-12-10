# Validation harness: how often is each method wrong?

`backend/app/validation/` simulates datasets with a **known truth**, runs the **real service functions**
(the ones behind the API) on them, and measures false-positive rates, interval coverage, power, false
discovery rates and detection rates. The numbers are published in the app (Methods page) and checked in CI.

`results.json` here is the committed output of the **full** run; `frontend/src/methods/validation-results.json`
is a byte-for-byte copy that the Methods page imports.

## Regenerate

```bash
cd backend
uv run python -m app.validation.run --fast      # CI run: ~1-2 min on 4 workers, prints a table, writes nothing
uv run python -m app.validation.run --full      # >= 2,000 replicates; writes docs/validation/results.json
                                                # and copies it to frontend/src/methods/validation-results.json
uv run python -m app.validation.run --fast --only simpson changepoint   # check functions by name prefix
uv run python -m app.validation.run --full --jobs 8                     # worker processes (default up to 4;
                                                                        #   or set VALIDATION_JOBS)
```

On Windows run it as `uv run python -m ...` (never an `.exe` shim). A full run takes roughly 10-15 minutes on 4
workers. Commit the code first, then run `--full`, then commit the two JSON files: the `git_sha` recorded in
the file is the code that produced it. `--full` refuses to run (or to write) while anything under `backend/app`,
`backend/pyproject.toml` or `backend/uv.lock` is uncommitted.

## What is checked

| Module | Checks (each runs the production function) |
|---|---|
| Hypothesis studio | `run_hypothesis_test`: two-proportion (Newcombe), clustered proportion and mean, Welch t (cluster-robust t when clustered) on normal, lognormal and Pareto data, with similar and very unequal group sizes, the single-group BCa mean interval, median difference, Mann-Whitney / Brunner-Munzel, three-state verdict with a threshold; false-positive rate, coverage, power curves |
| Simpson detector | `blindspots.simpson` on a six-channel funnel: planted paradox vs three non-paradoxes |
| Changepoint detector | `stl_decompose` + `cusum_changepoints` as `blindspots.latency_shifts` runs them (STL + block-bootstrap CUSUM, seeded per replicate) and `insights_explore.analytic_level_shift` on flat, trending and autocorrelated series, and on planted steps (for STL + CUSUM, also steps riding on a drift) |
| Explore scan (BH-FDR) | `segment_vs_rest_candidates` (the uploaded-CSV scan; the NovaCart scan builds its own candidates, so only the shared pass is covered for it) + `finalize_explore_response` (rate and numeric metrics), global-null family-wise rate, and `bh_fdr` on independent and equicorrelated tests |
| Driver (regression) | `modeling.naive_vs_adjusted` under confounding, heteroskedastic noise and customer clustering |
| Event Impact | `did.weekly_cells` + `did.estimate_did`: no effect, autocorrelated weeks, few weeks, planted effect, non-parallel trends, the pre-trend check |
| Expected-range band | `viz_trend.compute_expected_range` coverage (rate, calendar-normalized flow, trending contrast) |
| Forecast interval | `timeseries.forecast` 80% / 95% coverage with independent and autocorrelated noise |

A check has a `role`:

- **guarantee**: the method must land in its target band (4-6% false-positive rate at alpha = 0.05; 93-97% for 95%
  intervals; at most 5% false discovery rate; power equal to theory where theory exists; a detection floor for
  planted patterns).
- **contrast**: a deliberately naive variant (clusters ignored, no controls, a trailing band on a trend) that is
  *expected* to miss. It shows what the safeguard buys. A contrast "passes" when it shows the problem.

## Seeds and Monte Carlo error

Everything is seeded from `SEED = 20261203`. Replicate `r` of check `c` draws from
`numpy.random.default_rng(SeedSequence([20261203, crc32(c), r]))`; service functions that take `seed=` get a
32-bit integer from the same sequence. A replicate therefore depends only on `(c, r)`: results are identical
whether the checks run serially or on several processes, and adding a check never shifts another check's data.

An estimate is a share of replicates, so it has Monte Carlo (MC) error: the binomial standard error
`sqrt(p(1-p)/R)`, evaluated at the Laplace-adjusted rate `p = (k+1)/(R+2)` so it is never zero at 0% or 100%.
Rates averaged across replicates (false discovery proportion, share of a forecast horizon covered) use
`sd / sqrt(R)` instead. A check **passes** when the estimate lies inside its target band widened by `z` MC
standard errors on each side: `z = 3` in `--fast` (few replicates, wide error) and `z = 2` in `--full`.

Its `verdict` is `pass` (estimate inside the band itself), `borderline` (a guarantee that passes only thanks to
that allowance) or `fail`. Coverage in a scenario with **no true effect** is held to 94-96%, the mirror image of
the 4-6% false-positive band, because missing a true zero and raising a false alarm are the same event.

**Only the full run is the verdict.** `--fast` is a regression guard: at 250 replicates and `z = 3` a method
with about 10.5% false positives still passes it. Known failures are the exception, and are checked against the
raw band.

## `results.json` schema (version 1)

Top level: `schema_version`, `mode` (`fast`/`full`), `run_date`, `git_sha`, `base_seed`, `seed_scheme`,
`tolerance_z`, `replicates` (per speed class), `bands`, `runtime_seconds`, `summary`
(`checks`, `guarantees`, `guarantees_passed` (borderline included), `guarantees_borderline`, `contrasts`,
`contrasts_passed`), `checks`.

Each entry of `checks`:

| field | meaning |
|---|---|
| `id` | unique, stable id (also the seed-stream key); pytest parametrizes on it |
| `module`, `method`, `scenario` | what was run, in words |
| `metric` | `fpr`, `coverage`, `power`, `fdr` or `detection` |
| `estimate`, `mc_se` | proportion in 0..1 and its Monte Carlo standard error |
| `target_lo`, `target_hi` | the target band (`0` / `1` for a one-sided band) |
| `pass` | estimate inside the band widened by `tolerance_z` MC standard errors |
| `verdict` | `pass`, `borderline` or `fail` (see above) |
| `role` | `guarantee` or `contrast` |
| `n_reps`, `seed`, `git_sha`, `run_date`, `tolerance_z` | provenance |
| `note`, `detail` | optional explanation and extra numbers (analytic power, mean estimate, true discovery rate) |
| `curve`, `effect`, `effect_unit` | power-curve membership and x value (`pp` or `SD`) |

## Tests

- `tests/test_validation_core.py`: seeding, MC error, bands and the output schema.
- `tests/test_validation_simulators.py`: each simulator really plants the truth it claims (a Simpson paradox,
  the confounding bias, ICC and anonymous share, step size, gap noise, lognormal / Lomax moments).
- `tests/test_validation_fast.py`: runs the fast suite and fails if any check leaves its band, if the committed
  results no longer describe the checks in the code, or if the page's copy differs from `results.json`. The
  guarantees that miss their band in the committed full run are listed there by hand and marked
  `xfail(strict=True)`, with the numbers as the reason. Adding or removing one is a deliberate edit. The fast
  run is too small to be sure of noticing a fix: after changing a method, re-run `--full`.
- In CI the fast suite runs once, as the `validation` job; the `backend` job skips that file. A plain
  `pytest -q` in `backend/` still includes it.

## Known limits of the simulations

- The scenarios are small, named worlds, not a proof for every dataset. A pass says the method keeps its
  promise in that world; the Methods page lists the worlds.
- `--fast` is a regression guard: with 80-250 replicates it can only catch a method that is clearly off.
  The verdict is the full run.
- Where no effect is planted, a false-positive row and a coverage row can be the same event counted twice
  (a 95% interval excludes zero exactly when p < 0.05), so their bands mirror each other. Count findings by
  scenario, not by row.
- The lognormal (n = 200) and Pareto n = 2,000 Welch null scenarios run at least 1,000 replicates even in
  `--fast`, because their excess false-positive rate is too small to show reliably in fewer.
- Bootstrap-based methods are run with 1,000 bootstrap draws in the full run and 300 in the fast run (the app
  uses 5,000), to keep a run affordable.
- The Explore level-shift scan is run with 399 simulations (the app uses 999).
- The trend scenarios are straight drifts. The STL + CUSUM detector can also read a bend as a step: on curved
  (quadratic) drifts of 2 and 4 SD with no break it raised a false alarm on about 12% and 2% of 180-day series, and
  on a 4 SD bend in weekly series on 4-11% (26 to 104 weeks); each is within about a point of the detector before
  L-STATS-FIX3. Short straight drifts also alarm above 6% (about 9-14% at 52 weeks, as before). The thresholds were
  calibrated on 180 days; none of these are harness rows.
- STL + CUSUM on 180 daily points with AR(1) 0.5 noise and a 2 SD linear drift, no break, raises a false alarm on
  about 24-27% of series. This predates L-STATS-FIX3 and is not a harness row.
- The same detector misses steps that run against the drift. A shift size is net of the slope only when a step
  alone could not beat a straight line; otherwise it is the difference of the two means and includes any drift.
- The STL + CUSUM detector is run stage by stage, as `latency_shifts` runs it, so that each replicate can be
  seeded.
