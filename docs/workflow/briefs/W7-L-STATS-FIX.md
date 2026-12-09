# Brief: L-STATS-FIX — statistical carry-overs from W5b/W6
**Wave:** W7a · **Provider/model:** Claude / Sonnet 5.5 · **Role card:** `docs/workflow/roles/stats-engineer.md` ·
**Branch:** `lane/L-STATS-FIX-carryovers` · **Ports:** API 8023, Vite 5193 · Read `briefs/W7-COMMON.md` first.

## Goal
Fix the statistical issues reviewers found in W5b/W6 and deferred. Each one is small; together they remove the known
ways a card can mislead.

## You own (edit only these)
- `backend/app/services/{hypothesis,blindspots,viz_economics,insights_explore,did}.py`
- `backend/app/services/inference.py` (only `hierarchical_shrinkage` and a new wild-cluster-bootstrap helper)
- `backend/app/services/bi_queries.py` (only the campaign-economics / campaign-performance queries named below)
- the hypothesis handler in `backend/app/routers/statlab.py`; `backend/app/routers/{channel_economics,event_impact}.py` if needed
- tests for these: `backend/tests/test_stats_*.py`, `test_insights_*.py`, `test_*did*.py`, `test_api_event_impact.py`,
  `test_lens_*.py`, `test_api_story.py`, `test_viz_*.py`, `test_channel_economics*.py`, `test_bi_queries.py`
- mocks for the endpoints whose numbers you change (`frontend/src/mocks/*.json`, values only, shapes fixed)

## Inputs (read, don't edit)
- BOARD.md Handoff Logs of L-LAB-TESTS, L-LENS-CARDS, L-DID, L-VIZ, L-INSIGHTS and the W6a/W6b gate notes ·
  `docs/stats-audit.md` · `docs/contracts/API.md` (CCR #18: `two_proportion_t_clustered`) · DATA_SPEC.md (traps)

## Deliverables (one commit each, each with a test asserting the number)
1. **Clustered hypothesis label:** when the hypothesis studio clusters a two-proportion test, `result.test` is
   `"two_proportion_t_clustered"` (CCR #18), not the unclustered identifier.
2. **Campaign hierarchy τ = 0:** REML returns τ = 0, so every campaign pools fully to its channel. Add a weakly
   informative prior / boundary-avoiding estimate for τ (e.g. a half-normal or Chung-style penalized likelihood) so
   campaigns keep some individual signal; document the choice in the docstring (`docs/methodology.md` is **not**
   yours; note the change in the handoff for W7b). Show before/after campaign estimates in the handoff.
3. **Campaign spend lost in narrow windows:** the `INNER JOIN vw_campaign_performance` paths in `bi_queries.py`
   (≈ lines 915 and 2053) drop a campaign's spend when it has no orders/sessions in the window. Make spend survive
   (LEFT/FULL join + explicit zero handling), with a test on a narrow window.
4. **Economics 5% threshold near break-even:** a 5%-of-previous no-change threshold explodes or vanishes when the
   previous value is near 0 (ROAS/margin near break-even). Add an absolute floor (decide the unit-appropriate
   floor; record it in the handoff as a design decision for the orchestrator to confirm).
5. **Campaign conversion scan not cluster-robust:** the Explore scan's campaign conversion tests treat sessions as
   independent; use the session-day/cluster-robust SE the rest of the app uses (`inference.py`), so FDR is computed on
   honest p-values.
6. **DiD with few clusters:** for G < 12 clusters add the wild cluster bootstrap (Rademacher, or Webb 6-point for
   G < 10; seeded) for the CI/p-value and drop the "not yet available" note (`did.py` ≈ line 501).

## Definition of done
- [ ] Everything in W7-COMMON's DoD
- [ ] `verify-traps` skill green: T1–T6 default-filter numbers unchanged (if any moves, stop and CCR)
- [ ] `stats-verifier` re-derives each fix
- [ ] Handoff lists each number that changed on a card (before → after) so W7b docs can be updated

## Out of scope
- Frontend changes (L-UI-A11Y owns `frontend/src/**`; result labels the UI needs go in your handoff). New endpoints or
  schema fields. The validation harness (L-VALIDATE).
