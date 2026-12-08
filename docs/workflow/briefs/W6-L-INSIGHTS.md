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
1. **Explore mode engine & UI (top-level nav tab):** scans both NovaCart and uploaded CSVs across all 4 families using
   fast analytic tests (disclosed in `verdict.method`, target ~3 s budget on NovaCart; full bootstrap/HAC stays in the
   Stat Lab studio), applies one BH-FDR pass (`services/hypothesis.bh_fdr`) across every tested hypothesis, ranks
   FDR-significant findings first then `|dollar_impact.per_month|` (or `|standardized effect|` when no dollar impact),
   offers a client-side sort toggle, flags slices with `n < min_n` (`small_cell: true` + hierarchical/EB
   `adjusted_estimate`), attaches exact `sql: SqlTrace` to every finding, and provides one-click **Open in studio →**
   handoffs (**disable or show a tooltip on `event_impact` handoffs until `L-DID` merges**, or detect whether the
   Event Impact tab is mounted).
2. **What-changed brief:** collapsible top-of-dashboard card surfacing the top 3 findings **strictly about the active
   `comparison_window`** (resolved via `services/comparison.py`, never mixing findings from another window!) with
   `<VerdictPill>`, `<EvidenceBadge>`, monthly dollar impact, View SQL, and Open in studio.
3. **Automated root cause:** generalizes Kitagawa decomposition across all dimensions (using `services/comparison.py`),
   flagging Simpson reversals, reporting bootstrap CIs (`services/inference.rate_mix_breakdown`), sign test, CMH test
   (binary), and per-segment drivers with small-cell dimming.
4. **Session multiplicity budget:** advisory client-held `sessionStorage` ledger (with an explicit logged **"Reset
   session"** action) recording every Stat Lab, Explore (carrying `family_size = n_tests` + `scan_id` / `scan_p_values`
   so a scan counts as all its hypotheses), Root Cause, and KPI test, de-duplicating re-runs by `(source, normalized_sql,
   params)`, calling `POST /api/insights/session-budget`, showing a header pill (`"7 tests this session · FDR-adjusted"`),
   and opening a drawer listing raw `p`, FDR `q`, flipped findings, and a one-click **Inspect full SQL audit trail**
   button opening `SqlDrawer`.

## Definition of done (in addition to W6-COMMON)
- [ ] On default NovaCart, Explore mode surfaces the planted high-evidence signals (`SAVE20` adjusted margin drag,
      Aug 12 mobile latency step `+168.85 ms`, Q3 Paid Social mix shift `−0.98 pp`) with `significant_after_fdr == True`
      (`n_significant == 3` in the 18-test mock, where Q3 wholesale AOV `p = 0.016` → `q = 0.072` does not clear BH-FDR
      at `α = 0.05` and Alumni Pilot `n = 18 < 30` is flagged `small_cell == True` with `adjusted_estimate ≈ 14.75%` and
      `significant_after_fdr == False`).
- [ ] Null simulation test (seeded, `SEED = 20261203`): on a pure-noise synthetic table with 5 dimensions × 4 groups,
      Explore BH-FDR keeps family-wise false discoveries controlled (empirical FDR ≤ 0.10 across seeded null runs).
- [ ] What-changed test asserts all returned findings strictly match the requested `comparison_window` (`Nov 2026 vs Oct
      2026` under default `mom`; `2026-Q3 vs 2026-Q2` under `qoq`).
- [ ] Root cause tests assert `rate_effect + mix_effect == total_change` on every dimension, `channel` sets
      `simpson_detected == True` on NovaCart Q2→Q3 (`rate_effect ≈ +0.59 pp`, `mix_effect ≈ −0.98 pp`), and works on
      an uploaded CSV.
- [ ] Session budget tests assert exact `q_value` parity with `scipy.stats.false_discovery_control(..., method="bh")`,
      `family_size` expansion for Explore scans, de-duplication of identical `(source, sql, params)` re-runs,
      `flipped_by_fdr` detection, and complete SQL audit concatenation.
- [ ] Every finding's `investigate` preset validates against its Stat Lab request model and runs without error.

## Decisions (orchestrator, 2026-12-08)
1. **Explore ranking:** rank `significant_after_fdr` first, then `|$/month|` descending when available else
   `|standardized effect|` descending; provide a client-side sort toggle.
2. **Explore runtime budget:** use fast analytic tests in the scan (disclosed in `verdict.method`; full bootstrap/HAC
   stays in the Stat Lab studio), targeting ~3 s on NovaCart.
3. **Navigation placement:** Explore is a **top-level nav tab** (`Dashboard · Explore · Stat Lab · Data`).
4. **Session budget persistence:** store the advisory ledger in `sessionStorage` with an explicit logged **"Reset
   session"** action.
5. **Parallel handoff safety:** disable (or gracefully guard) Explore's "Open in studio" action for `module ==
   "event_impact"` until `L-DID` merges so clicking it never opens an empty tab.
