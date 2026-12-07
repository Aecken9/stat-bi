# Brief: L-LAB-DIST — the Distribution studio and the Order value card
**Wave:** W5b · **Provider/model:** Gemini (Antigravity, Neon) · **Role card:** `docs/workflow/roles/stats-engineer.md` (+ frontend-engineer.md) · **Branch:** `lane/L-LAB-DIST-distribution`

**Read `docs/workflow/briefs/W5b-COMMON.md` first.** Its rules, definition of done and environment notes apply in full.

## Goal
The Distribution studio silently distorts the very thing it diagnoses: the Q-Q plot clips the wholesale orders, Tukey
fences flag 533 normal orders on skewed money, symmetric trimming throws away small orders, and the "Exclude top 1%"
toggle on the Order value card deletes legitimate retail orders. Wholesale is a segment, not an outlier.

## You own (edit only these, plus the shared-file rules in W5b-COMMON)
`backend/app/services/distributions.py`, the distribution handler in `backend/app/routers/statlab.py` and the `aov`
builder in `backend/app/routers/charts.py` (additive, your functions only), `backend/tests/test_stats_distributions*.py`
and the distribution and AOV cases in API tests, `frontend/src/components/StatLab/DistributionModule.tsx`,
`frontend/src/components/lens/AovOverlay.tsx`, the AOV builder in `charts/lensBuilders.ts`, and the AOV card in
`DashboardGrid.tsx` (additive). Mocks: distribution and AOV fixtures.

## Inputs (read, don't edit)
`docs/stats-audit.md` (§4.4 and D8, D13) · `docs/contracts/API.md` Wave 5 pins (pin 8) ·
`backend/app/services/inference.py` · `frontend/src/explain/LANGUAGE.md` · `AGENTS.md`.

## Deliverables
1. **Segment control** All / Retail / Wholesale (by `is_wholesale`) in the studio and on the Order value card. It
   replaces "Exclude top 1%".
2. **Fences:** the medcouple-adjusted boxplot by default for skewed positive data (`fence_method`); report how many orders
   each method flags.
3. **Q-Q:** a log-normal Q-Q by default for positive money, with the normal Q-Q as an option. Never clip silently: annotate
   `clipped_points`, or don't clip.
4. **Trimming:** top-tail-only sensitivity labelled "robustness check". **Concentration:** "top 0.1% of orders = X% of
   revenue", plus a Lorenz curve.
5. Skewness and kurtosis to 3 significant figures, with "driven by a few orders" when a handful dominate.
6. The interpretation keeps the rule "the mean is what adds up to revenue; the median is the typical order".

## Out of scope
Shift-function plot (optional, later).

## Orchestrator decisions (from L-STATS-CORE, 2026-12-07)
- Use the toolkit's medcouple; statsmodels 0.15 `medcouple` is wrong with ties.
