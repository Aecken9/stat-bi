# Brief: L-LAB-TS — the Time Series studio, done properly
**Wave:** W5b · **Provider/model:** Gemini (Antigravity, Neon) · **Role card:** `docs/workflow/roles/stats-engineer.md` (+ frontend-engineer.md) · **Branch:** `lane/L-LAB-TS-timeseries`

**Read `docs/workflow/briefs/W5b-COMMON.md` first.** Its rules, definition of done and environment notes apply in full.

## Goal
STL smears the Aug 12 step backward, the CUSUM p ignores autocorrelation and hides its permutation floor, daily mean latency
hides the tail, the forecast can't know about holidays, and the recommendation text is generic. Fix all of these without
moving the T6 trap.

## You own (edit only these, plus the shared-file rules in W5b-COMMON)
`backend/app/services/timeseries.py`, the time-series handler and options in `backend/app/routers/statlab.py`
(additive), `backend/tests/test_stats_timeseries*.py` and the time-series cases in API tests, an **additive** latency
percentile column or view in `sql/02_semantic_views.sql` (new columns only, never change existing ones),
`frontend/src/components/StatLab/TimeSeriesModule.tsx`. Mocks: time-series fixtures.

## Inputs (read, don't edit)
`docs/stats-audit.md` (§4.3 and D11 (the studio side)) · `docs/contracts/API.md` Wave 5 pins (pin 9) ·
`backend/app/services/inference.py` · `frontend/src/explain/LANGUAGE.md` · `AGENTS.md`.

## Deliverables
1. **Level-shift intervention** at the detected changepoint: size and CI (`level_shift`), and STL run on the series
   minus the step (`removed_from_stl`) so the trend no longer leaks backward. The T6 detection test must still pass.
2. **CUSUM p by moving-block bootstrap** (`cusum_p`). Print "p < 0.001 (999 resamples)" when the floor is hit. Add a
   variance-change test (`variance_change`).
3. **Latency statistic:** mean, p75 or p95 (`statistic`).
4. **Forecast:** fit on the post-break segment; rolling-origin `backtest` coverage for the 80% and 95% intervals;
   `forecast_caveats` (12 months of history, so no annual or holiday seasonality; Black Friday and December risk).
5. Tailored recommendation text per metric (no "pricing" for latency).
6. Remove the duplicated device filter; show the global filter as a linked chip.

## Out of scope
Event Impact (difference-in-differences) studio (W6 L-DID). The annotation on the dashboard trend card (L-LENS-CARDS).

## Orchestrator decisions (from L-STATS-CORE, 2026-12-07)
- When the block-bootstrap CUSUM returns `few_blocks` (short, persistent series, about 90 days), show a caveat that the p-value
  is optimistic (false-alarm rate 13–16% instead of 5%) and don't call the change clear on that test alone.
