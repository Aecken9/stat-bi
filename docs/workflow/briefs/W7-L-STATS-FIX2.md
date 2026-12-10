# Brief: L-STATS-FIX2 — fix the five methods that failed validation
**Wave:** W7a · **Provider/model:** Claude Sonnet 5.5 via Antigravity · **Role card:** `docs/workflow/roles/stats-engineer.md` ·
**Branch:** `lane/L-STATS-FIX2-validation` · **Ports:** API 8025, Vite 5195 · Read `briefs/W7-COMMON.md` first.

## Goal
The L-VALIDATE simulation harness (`backend/app/validation/**`, PR #40) found five methods that miss their published
guarantees; an independent review confirmed all five are real method issues, not harness artefacts (user decision
2026-12-09: fix all). Make each one pass its band in the harness without moving the trap numbers.

## You own (edit only these)
- `backend/app/services/{inference,hypothesis,distributions,did,blindspots,timeseries}.py`, the matching handlers in
  `backend/app/routers/{statlab,event_impact,charts}.py`
- tests: `backend/tests/test_stats_*.py`, `test_*did*.py`, `test_api_event_impact.py`, `test_lens_*.py`, `test_api_story.py`
- `backend/app/validation/**` **only** to remove a fixed check from `KNOWN_FAILING` / its strict xfail, and to rerun `--full`
  (commit `docs/validation/results.json` + `frontend/src/methods/validation-results.json`)
- mock values (`frontend/src/mocks/*.json`, values only, shapes fixed)

## Inputs (read, don't edit)
- `docs/validation/README.md` and the failing rows in `docs/validation/results.json` · BOARD.md Handoff Logs of
  L-VALIDATE and L-STATS-FIX · `docs/contracts/API.md` (Wave 5 pins for verdicts/BCa, Wave 6 pin 3 DiD) · DATA_SPEC.md (traps)

## Deliverables (one commit each, with a test asserting the number)
1. **BCa mean difference over-rejects on skewed money data** (FPR 7.4% lognormal, 9.1% Pareto; still 6.5–7.2% at
   n = 2,000; Welch t on the same draws gives 4.2–5.0%). Take the p-value / verdict CI from a studentized method
   (Welch t, or bootstrap-t / studentized BCa) and keep BCa for display only if it stays consistent with the verdict.
   Target: FPR 4–6%, coverage 93–97% under the null.
2. **BCa interval under-covers on Pareto tails with a true difference** (90.4%). Bootstrap-t interval, or a documented
   heavy-tail flag in the prose when the sample's tail index says the mean is unstable. Reach 93–97% or flag it.
3. **Event Impact with autocorrelated weeks** (FPR 8.7%, coverage 91.3% at φ = 0.5; `did.py` ~307 treats weekly gaps
   as independent). Add a serial-correlation-robust SE (Newey–West/HAC with a small-sample lag rule, or an AR(1)
   effective-n adjustment) that keeps the small-G Welch–Satterthwaite behaviour from PR #39 in band. Target FPR ≤ 6%
   at φ = 0.5 and no worse than now at φ = 0. Any change to the pinned method text in API.md Wave 6 pin 3 → CCR row.
4. **STL + CUSUM level-shift detector** (Lens changepoints; 14.6% false alarms on a trend with no break; the CUSUM runs
   on the deseasonalized series that still holds the trend, and the step-vs-line comparison has no penalty). Run CUSUM
   on the detrended residual and/or require the step to beat the line by a BIC/F-test margin. Target ≤ 6% false alarms,
   detection on planted breaks no worse than now.
5. **`inference.cluster_ratio_difference` raises `OverflowError`** when a group mean is near zero. Return a clean
   insufficient-data / undefined result instead, with a test.

## Definition of done
- [ ] Everything in W7-COMMON's DoD
- [ ] `verify-traps` green: T1–T6 unchanged (if any moves, stop and add a CCR)
- [ ] `uv run python -m app.validation.run --full` rerun: the five rows pass their bands (or, if one truly can't,
      explain why in the handoff and keep it a strict xfail); every previously passing row still passes; both JSON files committed
- [ ] `stats-verifier` re-derives each fix; handoff lists every card number that changed (before → after)

## Out of scope
- Frontend components (labels the UI needs go in the handoff). New endpoints or schema fields without a CCR.
