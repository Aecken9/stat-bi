# Brief: L-STATS — Stat Lab engines as pure functions
**Wave:** W1 · **Provider/model:** Claude / Sonnet · **Role card:** `roles/stats-engineer.md` · **Branch:** `lane/L-STATS-engines`

## Goal
The statistical core, independent of the data and the API: DataFrame/arrays in, typed results + interpretation out.

## You own
`backend/app/services/{__init__,hypothesis,modeling,timeseries,distributions,interpret}.py`, `backend/tests/test_stats_*.py`

## Inputs
`backend/app/schemas.py` (read only; result shapes and `Interpretation`), `docs/contracts/API.md`
("v1 conventions": percent units, trimming, changepoint fields), `docs/contracts/DATA_SPEC.md`.

## Deliverables
- **hypothesis.py:** `compare_two_groups(a, b, kind="auto")` choosing Welch t / Mann-Whitney U / two-proportion z,
  with the reason logged; bootstrap CI (seeded); Cohen's d / relative lift; power + MDE; `wilson_ci`; `bh_fdr`.
- **modeling.py:** `naive_vs_adjusted(df, outcome, treatment, controls, family)` → coefficient tables + R²/AUC + VIF;
  `kitagawa_decomposition(rates_a, mix_a, rates_b, mix_b)`; `eb_beta_binomial_shrink(successes, trials)` + funnel-plot limits.
- **timeseries.py:** `stl_decompose(series, period=7)` (non-robust by default: DATA_SPEC T6), `cusum_changepoints(resid)`, `forecast(series, horizon)` with 80/95% PIs (statsmodels ETS).
- **distributions.py:** `describe(x)` (mean, median, 5% trimmed mean, skew, kurtosis), `trim_sensitivity(x, 0..5%)`, histogram/KDE/Q-Q payloads, IQR outliers.
- **interpret.py:** builders for `Interpretation` (executive + details) shared by all engines.

## Definition of done
- [ ] `uv run pytest -q tests/test_stats_*.py` green, ≥ 1 known-value test per public function, plus edge cases
- [ ] Run the `stats-verifier` subagent on your diff and address what it finds
- [ ] Handoff written

## Verification commands
```bash
cd backend && uv sync && uv run ruff check . && uv run pytest -q
```
