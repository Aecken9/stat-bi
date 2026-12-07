# Brief: L-LAB-TESTS — the Hypothesis & A/B studio, corrected
**Wave:** W5b · **Provider/model:** Gemini (Antigravity, Neon) · **Role card:** `docs/workflow/roles/stats-engineer.md` (+ frontend-engineer.md) · **Branch:** `lane/L-LAB-TESTS-hypothesis`

**Read `docs/workflow/briefs/W5b-COMMON.md` first.** Its rules, definition of done and environment notes apply in full.

## Goal
Both audits found that the Hypothesis studio answers different questions than it claims: observed power, "A/B" labels on
before/after periods, pretest-driven test selection, p and CI from mismatched methods, and psychology benchmarks for
effect sizes. Make every number it shows correct and decision-ready.

## You own (edit only these, plus the shared-file rules in W5b-COMMON)
`backend/app/services/hypothesis.py`, the hypothesis handler and options in `backend/app/routers/statlab.py` (additive),
`backend/tests/test_stats_hypothesis*.py`, `backend/tests/test_api_statlab*.py` (hypothesis cases),
`frontend/src/components/StatLab/HypothesisModule.tsx` and `ChannelBreakdown.tsx`. Mocks: hypothesis fixtures. The KPI
router calls `compare_two_groups`: keep its signature and behaviour for existing callers, or coordinate via a handoff note.

## Inputs (read, don't edit)
`docs/stats-audit.md` (§4.1 and D1, D4) · `docs/contracts/API.md` Wave 5 pins (pins 1 and 6) ·
`backend/app/services/inference.py` · `frontend/src/explain/LANGUAGE.md` · `AGENTS.md`.

## Deliverables
1. **Remove observed power everywhere** (result, UI, interpretation text). Show the MDE as a plain sentence
   (`mde_text`), and `power_at_target` (power at the user's threshold and the n needed for 80%).
2. **Design label:** when `group_by` is a date part, `design = "before_after"`. The UI says "Before/after (not
   randomized)", the rationale no longer says "two independent groups", and the evidence level is descriptive. Keep the
   A/B wording only for a real assignment column.
3. **Continuous selection without pretests:** Welch on the mean with a BCa bootstrap CI as the default; a quantile (median)
   difference when the user asks about the typical value; Mann-Whitney only when chosen explicitly, described as "tends to
   be larger" (not medians). `continuous_method` echoes it. Delete the skew and Shapiro auto-switch.
4. **p and CI agree:** Newcombe score CI with its score test for proportions; a matched pair for means.
5. **Verdict and TOST** with the user's threshold (a request field; UI input with defaults per metric type). `<VerdictPill>`
   in the executive summary.
6. **Dollar impact** per month with its CI, replacing Cohen's h/d benchmarks on the summary (h/d stay in Statistical
   Details without the small/medium/large labels).
7. **Clustering:** NovaCart by `customer_id`; uploads by the `cluster_by` column (`cluster_columns` in the options lists
   the id-role columns). Show "clustered by …" in the details.
8. Keep the assumptions checklist (the user loves it) and make it honest: independence or clustering, sample size, the
   design caveat.

## Out of scope
SRM, CUPED and sequential tests (later). Session multiplicity budget (W6).

## Orchestrator decisions (from L-STATS-CORE, 2026-12-07)
- **MDE:** show the **two-sided** MDE at 80% power, matching the two-sided test (2.04 pp, about 15.7%, for Oct vs Nov). The
  audits' 1.91 pp is the one-direction figure: don't show it.
- Don't use statsmodels 0.15 `score_test_proportions_2indep` with a non-zero null, or `medcouple` with ties, as test
  references (known bugs). Use the toolkit.
