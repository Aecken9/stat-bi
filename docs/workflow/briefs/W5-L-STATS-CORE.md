# Brief: L-STATS-CORE — the inference toolkit for Wave 5
**Wave:** W5a · **Provider/model:** Claude Sonnet · **Role card:** `docs/workflow/roles/stats-engineer.md` · **Branch:** `lane/L-STATS-CORE-inference`

## Goal
Both statistical audits (`docs/stats-audit.md`) ask for the same building blocks across the product. Build them once as
pure, tested functions so the W5b lanes (KPI, hypothesis, driver, distribution, time series, lens cards) only wire
them in.

## You own (edit only these)
New `backend/app/services/inference.py` · new `backend/tests/test_stats_inference.py`. Add dependencies with `uv add`
only if unavoidable, and note them in the handoff.

## Inputs (read, don't edit)
`docs/stats-audit.md` · `AGENTS.md` · `backend/app/services/{hypothesis,modeling,timeseries,distributions}.py` (reuse
their conventions: dataclass results, seeded `numpy.random.Generator`, `SEED = 20261203`).

## Deliverables (pure functions: arrays in, dataclass out, no FastAPI)
1. **Three-state verdict with TOST:** `verdict(estimate, ci_low, ci_high, threshold, p_value, tost_p) ->
   clear_change | inconclusive | no_meaningful_change`, plus `tost(...)` for a difference in means and in proportions.
   The rule (stats-audit D1): clear change if the CI excludes 0; no meaningful change if the CI lies inside
   ±threshold; otherwise inconclusive.
2. **Proportions:** Newcombe hybrid-score CI for a difference with its matching score test, so p and CI agree.
3. **Cluster-robust ratio SE** (delta method) for a rate Σy/Σn with clusters, for one group and for a difference
   between two groups. Rows without a cluster id are singleton clusters.
4. **Means of heavy-tailed money:** BCa bootstrap CI for a mean and for a difference in means; quantile (median)
   difference with a bootstrap CI. Seeded.
5. **Power:** MDE at 80% power for proportions and means (state the method), power at a target effect, and the n
   needed. A plain-language MDE sentence helper.
6. **Per-day normalization:** a change on a per-day basis with its CI for flow totals (daily series in, change out).
   Day-of-week-aware where possible; document the choice.
7. **Revenue bridge:** a log decomposition of revenue change into days × traffic/day × conversion × AOV, with bootstrap
   CIs per component. The components must sum to the total log change.
8. **E-value** for a regression estimate (VanderWeele & Ding); **Cook's distance** helper for OLS.
9. **Skewed-data fences:** the medcouple-adjusted boxplot (Hubert & Vandervieren). Revenue concentration (top share) and
   Lorenz points.
10. **Moving-block bootstrap** for a CUSUM-type statistic on autocorrelated series, returning p, the number of
    resamples and whether the floor was hit.
11. **Rate vs mix (Kitagawa) with bootstrap CIs**, a sign test, and Cochran-Mantel-Haenszel for stratified 2×2 tables.
12. **Hierarchical (two-level) shrinkage** for rates, with campaigns within channels: a beta-binomial or normal
    approximation, τ with an interval, credible intervals, and rank intervals by simulation.

## Tests (definition of the numbers)
Each function has a test that asserts a number against an independent calculation (scipy/statsmodels, or a hand
derivation in the test docstring). Include the audits' recomputations:
- Oct→Nov conversion, 600/4,620 vs 550/4,480: pooled z = −1.019, p = 0.308. The Newcombe CI is close to Wald −2.08 to +0.65 pp.
- Sessions per day 4,620/31 vs 4,480/30: z ≈ 0.10, p ≈ 0.92.
- MDE at a 12.99% baseline is about 1.9 pp.

Include a simulation test: a 95% CI covers the truth 93–97% of the time on 1,000 seeded draws, for the clustered
ratio SE and for the BCa mean CI.

## Definition of done
- [ ] `cd backend && uv run pytest -q` and `uv run ruff check .` green; new tests run in under 30 s total
- [ ] `stats-verifier` run on the module, with its findings addressed in the handoff
- [ ] Handoff per `playbooks/lane-handoff.md` with `cross-reviewer`

## Out of scope
Wiring into routers or UI (the W5b lanes). Schema changes (L-CONTRACT-W5).
