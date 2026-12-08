# Brief: L-INSIGHTS — Explore mode, What-changed brief, Root Cause & Session multiplicity budget (DRAFT)
**Wave:** W6b · **Provider/model:** TBD · **Role card:** `docs/workflow/roles/stats-engineer.md` (+ `frontend-engineer.md`) · **Branch:** `lane/L-INSIGHTS-engine`

**Read `docs/workflow/briefs/W6-COMMON.md` first.** Its rules, definition of done, and environment notes apply in full.

## Goal
Make the Stat Lab proactive instead of requiring users to already know where to look (`docs/stats-audit.md` §2, §6):
build **Explore mode** (dataset-wide BH-FDR scan with one-click studio handoffs), the collapsible **What changed** brief
at the top of the dashboard, **Automated root cause** (multi-dimension rate-and-mix decomposition), and the **Session
multiplicity budget** with an FDR-adjusted counter and SQL audit trail.

## You own (edit only these, plus shared-file additive rules in W6-COMMON)
- **Backend:** `backend/app/routers/insights.py`, new `backend/app/services/insights*.py`, additive parameterized helpers
  in `backend/app/services/bi_queries.py` / `upload_queries.py`, new `backend/tests/test_insights_*.py`.
- **Frontend:** `frontend/src/components/insights/**` (`ExploreView.tsx`, `WhatChangedBrief.tsx`, `RootCausePanel.tsx`,
  `SessionBudgetDrawer.tsx`, `SessionBudgetPill.tsx`), additive session-budget ledger in `frontend/src/state/**`,
  additive nav entry & dashboard brief slot in `frontend/src/App.tsx`, additive budget pill slot in
  `frontend/src/components/HeaderBar.tsx`, `frontend/src/mocks/insights-*.json`, `docs/img/w6-insights-*.png`.

## Pins you fill (`docs/contracts/API.md` Wave 6 pins)
- **§2a** `POST /api/insights/explore` (`ExploreRequest` → `ExploreResponse`): 4 families (`rate_mix`, `segment_diff`,
  `changepoint`, `association`), global BH-FDR across `n_tests`, small-cell protection (`min_n`, default 30, greyed out
  with `adjusted_estimate`), per-finding `sql: SqlTrace` and runnable `investigate: StatLabPreset`.
- **§2b** `POST /api/insights/what-changed` (`WhatChangedRequest` → `WhatChangedResponse`): top `limit` (default 3)
  findings ranked by dollar impact and evidence level.
- **§2c** `POST /api/insights/root-cause` (`RootCauseRequest` → `RootCauseResponse`): Kitagawa rate-and-mix across every
  eligible dimension (`channel`, `device`, `region`, `tier` on NovaCart; categorical columns with 2–50 values on uploads).
- **§2d** `POST /api/insights/session-budget` (`SessionBudgetRequest` → `SessionBudgetResponse`): stateless BH-FDR across
  every test run this session plus concatenated SQL audit trail.

## Deliverables
1. **Explore mode engine & UI:** scans both NovaCart and uploaded CSVs across all 4 families, applies one BH-FDR pass
   (`services/hypothesis.bh_fdr`) across every tested hypothesis, ranks findings by `effect_rank_score` (dollar impact /
   standardized size + FDR evidence), flags slices with `n < min_n` (`small_cell: true` + hierarchical/EB
   `adjusted_estimate`), attaches exact `sql: SqlTrace` to every finding, and provides one-click **Open in studio →**
   handoffs (including `event_impact` for mobile latency!).
2. **What-changed brief:** collapsible top-of-dashboard card surfacing the top 3 findings for the active comparison
   window with `<VerdictPill>`, `<EvidenceBadge>`, monthly dollar impact, View SQL, and Open in studio.
3. **Automated root cause:** generalizes Kitagawa decomposition across all dimensions, flagging Simpson reversals,
   reporting bootstrap CIs (`services/inference.rate_mix_breakdown`), sign test, CMH test (binary), and per-segment
   drivers with small-cell dimming.
4. **Session multiplicity budget:** client-side session ledger recording every Stat Lab, Explore, Root Cause, and KPI
   test (`p_value`, `verdict_state`, `sql`), calling `POST /api/insights/session-budget`, showing a header pill
   (`"7 tests this session · FDR-adjusted"`), and opening a drawer listing raw `p`, FDR `q`, flipped findings, and a
   one-click **Inspect full SQL audit trail** button opening `SqlDrawer`.

## Definition of done (in addition to W6-COMMON)
- [ ] On default NovaCart, Explore mode surfaces the planted high-evidence signals (`SAVE20` adjusted margin drag,
      Aug 12 mobile latency step `+168.85 ms`, Q3 Paid Social mix shift `−0.98 pp`, Q3 wholesale AOV shift) with
      `significant_after_fdr == True`, while Alumni Pilot (`n = 18 < 30`) is flagged `small_cell == True` with
      `adjusted_estimate` ≈ `14.75%` and `significant_after_fdr == False`.
- [ ] Null simulation test (seeded, `SEED = 20261203`): on a pure-noise synthetic table with 5 dimensions × 4 groups,
      Explore BH-FDR keeps family-wise false discoveries controlled (empirical FDR ≤ 0.10 across seeded null runs).
- [ ] Root cause tests assert `rate_effect + mix_effect == total_change` on every dimension, `channel` sets
      `simpson_detected == True` on NovaCart Q2→Q3 (`rate_effect ≈ +0.59 pp`, `mix_effect ≈ −0.98 pp`), and works on
      an uploaded CSV.
- [ ] Session budget test asserts exact `q_value` parity with `scipy.stats.false_discovery_control(..., method="bh")`,
      `flipped_by_fdr` detection, and complete SQL audit concatenation.
- [ ] Every finding's `investigate` preset validates against its Stat Lab request model and runs without error.

## Open questions for the orchestrator
1. **Explore ranking formula:** `effect_rank_score` combines magnitude/dollar impact and FDR evidence. Should the exact
   scoring weights be standardized across NovaCart and uploads (e.g. `log1p(|dollar_impact|)` when available, else
   standardized effect size × `−log10(q)`), or split into separate sort controls ("Sort by impact" vs "Sort by evidence")?
2. **Explore runtime budget:** running full block-bootstrap CUSUM + clustered regressions across all dimensions on large
   uploads could take several seconds. Is a fast screening pass (analytic/Welch + deseasonalized CUSUM, with full
   bootstrap/HAC reserved for the studio handoff) acceptable if disclosed in `verdict.method`?
3. **Navigation placement:** should Explore mode be a top-level nav tab (`Dashboard · Explore · Stat Lab · Data`) or the
   landing tab inside Stat Lab?
4. **Session budget persistence:** should the session test ledger reset on full page reload (`zustand` in-memory) or
   persist in `sessionStorage` for the browser tab?
