# Brief: L-VALIDATE — simulation validation harness + Methods validation page
**Wave:** W7a · **Provider/model:** Claude / Sonnet 5.5 · **Role card:** `docs/workflow/roles/stats-engineer.md` ·
**Branch:** `lane/L-VALIDATE-harness` · **Ports:** API 8021, Vite 5191 · Read `briefs/W7-COMMON.md` first.

## Goal
Prove the statistics are honest. Simulate datasets with a known truth for every module, run the **real service
functions** on them, and measure false-positive rates, CI coverage and power. Run a fast version in CI and publish the
full results as a "Methods validation" page in the app, so a user can see how often each method is wrong.

## You own (edit only these)
- new `backend/app/validation/**` (package: simulators, runners, CLI `python -m app.validation.run`)
- new `backend/tests/test_validation_*.py`
- new `docs/validation/**` (generated full-run results `results.json` + a short `README.md` on how to regenerate)
- new `frontend/src/components/methods/**`, new `frontend/src/methods/**` (a committed copy of `results.json`)
- additive: one `Methods` nav item + view mount in `frontend/src/App.tsx`; one validation step in `.github/workflows/ci.yml`
- new `frontend/e2e/methods.spec.ts`; `docs/img/w7-l-validate-*.png`

## Inputs (read, don't edit)
- `docs/stats-audit.md` §7 (target bands) and §3–§6 (what each module claims) · `docs/contracts/API.md` ·
  `backend/app/services/**` (call them, don't change them) · `docs/methodology.md`

## Deliverables
1. **Simulators** (seeded, one replicate seed derived from `20261203` + replicate index) and **checks**, each run
   through the production service function:
   - Hypothesis studio: two-proportion (incl. clustered), Welch/BCa, Mann–Whitney → false-positive rate under the null
     at α = 0.05 (**target 4–6%**), 95% CI coverage (**target 93–97%**), power at 2–3 effect sizes (power curve).
   - Clustering: ignoring clusters inflates FPR; the clustered variant holds the band.
   - Heavy tails (lognormal / Pareto money metrics): CI coverage of the mean/median methods used for AOV.
   - Three-state verdict: under a true zero effect with a threshold, `no_meaningful_change` rate; under an effect
     beyond the threshold, `clear_change` rate.
   - Simpson detector (`insights_root_cause` / blindspots): detection rate when planted, false-alarm rate when not.
   - Changepoint detector: false-alarm rate on trending/no-break series (target ≤ 6%), detection rate on planted breaks.
   - Explore scan BH-FDR: realized FDR ≤ q under a mixed null/alternative scan.
   - Regression driver: confounding recovery (adjusted coefficient covers the truth; naive one is biased).
   - Event Impact DiD: FPR under no effect and parallel trends, CI coverage of a planted effect.
   - Forecast/expected-range band: empirical coverage of the band.
2. **Two run modes.** `--fast` (CI; few hundred replicates per check, whole suite < ~3 min) with tolerance bands
   widened by the Monte Carlo error (state the binomial MC SE in the output). `--full` (≥ 2,000 replicates where
   affordable) writes `docs/validation/results.json` and copies it to `frontend/src/methods/validation-results.json`.
   Pytest runs the fast mode and fails if any check leaves its band.
3. **`results.json` schema** (yours to define, documented in `docs/validation/README.md`): per check: module, method,
   scenario, metric (`fpr` / `coverage` / `power` / `fdr` / `detection`), estimate, MC SE, target band, pass, n_reps,
   seed, git SHA, run date.
4. **Methods page** (`Methods` nav item): a table per module with estimate ± MC SE vs. target band and a pass/fail
   pill (use `theme.ts` semantic tokens), power curves as a small Plotly chart, a short plain-language intro
   ("we simulate data where we know the answer…"), and when/how the results were generated. Reads the committed JSON;
   no new API endpoint.
5. `methods.spec.ts`: the page renders and shows every module.

## Definition of done
- [ ] Everything in W7-COMMON's DoD
- [ ] Every check above present in `results.json` and passing its band in the full run; if a real method fails its
      band, **do not fix the method** (other lanes own those files): report it in the handoff with the numbers, mark it
      failing on the page, and mark the pytest case `xfail(strict=True)` with the reason, so the orchestrator can route it
- [ ] Fast suite runtime stated in the handoff; CI step added
- [ ] `stats-verifier` reviewed the simulators (correct truth, correct MC SE)

## Out of scope
- Changing any `services/*.py` method (route failures to the orchestrator). New API endpoints. Experimentation/Bayesian studios.

## Hints
- Call the service-layer functions directly on DataFrames/arrays (they are pure); build tiny in-memory DuckDB tables
  only where a function needs SQL.
- Keep replicate loops vectorised where you can; use `concurrent.futures` only if it stays deterministic.
- `L-STATS-FIX` is changing `did.py` (wild cluster bootstrap for few clusters), `hypothesis.py`, `blindspots.py`,
  `insights_explore.py` in parallel. Write against the current public functions; the orchestrator re-runs your full
  harness after both merge.
