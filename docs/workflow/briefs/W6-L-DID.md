# Brief: L-DID — Event Impact studio (difference-in-differences, 5th Stat Lab module) (DRAFT)
**Wave:** W6b · **Provider/model:** TBD · **Role card:** `docs/workflow/roles/stats-engineer.md` (+ `frontend-engineer.md`) · **Branch:** `lane/L-DID-event-impact`

**Read `docs/workflow/briefs/W6-COMMON.md` first.** Its rules, definition of done, and environment notes apply in full.

## Goal
Build the 5th Stat Lab module — the **Event Impact** studio (`docs/stats-audit.md` §6) — for quasi-experimental
difference-in-differences (DiD) evaluation of a dated intervention with a treated and a control segment, an event-study
pre-trend check, week-clustered standard errors, and monthly revenue at stake. Flagship NovaCart case: the **Aug 12,
2026** mobile checkout latency step against desktop.

## You own (edit only these, plus shared-file additive rules in W6-COMMON)
- **Backend:** `backend/app/routers/event_impact.py`, new `backend/app/services/did.py`, additive `event_impact` options
  in `backend/app/services/profiler.py` and `backend/app/routers/datasets.py`, additive query helper in
  `backend/app/services/bi_queries.py` / `upload_queries.py`, new `backend/tests/test_stats_did.py` and
  `backend/tests/test_api_event_impact.py`.
- **Frontend:** `frontend/src/components/StatLab/EventImpactModule.tsx`, additive 5th tab entry in
  `frontend/src/components/StatLab/StatLabWorkbench.tsx`, additive `"event_impact"` in
  `frontend/src/state/urlSync.ts` (`VALID_STATLAB_MODULES`), additive labels in
  `frontend/src/components/StatLab/{vocabulary,types}.ts`, additive 4 DiD glossary entries in
  `frontend/src/explain/glossary.ts` (`difference_in_differences`, `parallel_trends`, `event_study`,
  `cluster_robust_se`), `frontend/src/mocks/statlab-event-impact.json` (and `statlab-options-*.json` once live),
  `docs/img/w6-did-*.png`.

## Pins you fill (`docs/contracts/API.md` Wave 6 pins)
- **§3** `POST /api/statlab/event-impact` (`EventImpactRequest` → `EventImpactResponse`) and
  `StatLabOptionsResponse.event_impact` (`EventImpactOptions`).

## Deliverables
1. **Pure DiD engine (`backend/app/services/did.py`, no FastAPI imports) — weekly treated−control gap inference:**
   - **Relative-week bins (also the clusters):** assign `rel_period = floor((date - event_date) / 7)` for
     `rel_period in [-pre_weeks, post_weeks - 1]`. These `G = pre_weeks + post_weeks` relative-week bins are the
     clusters (`cluster_unit = "week"`, `n_clusters = G`, `df = G - 1`) — not Monday-aligned calendar weeks.
   - **Static ATT:** compute weekly arm means/rates and `gap_w = y_bar(treated, w) - y_bar(control, w)`; `att =
     mean(post gaps) - mean(pre gaps)` with Welch / cluster-robust SE across the `G` relative-week bins and `t(G - 1)`
     inference. Never round analytic `p_value` to `0.0` (display `"< 0.001"` when `< 0.001`).
   - **Event-study leads & lags (non-degenerate):** do **not** run saturated arm×week dummies with week-clustered SEs
     (which produces SE = 0 and a degenerate Wald F). Instead, compute `estimate_w = gap_w - gap_{-1}` (`rel_period == -1`
     omitted as reference: `estimate = 0.0`, `is_reference = True`), with SE from the pooled within-pre / within-post
     residual SD `s_gap` of `gap_w`: `se_w = s_gap * sqrt(2)`, `t(G - 2)` CIs.
   - **Pre-trend check (`PreTrendCheck`):** linear slope t-test on the pre-period weekly gaps (`gap_w ~ rel_period` for
     `w < 0`, `df = pre_weeks - 2`, reporting `slope`, `slope_se`, `joint_p_value`, `test = "slope_t"`) and/or equal-gap
     F-test against `s_gap^2`. Failed pre-trends fail the `"Parallel pre-trends"` assumption and add an explicit caution
     to `interpretation.executive.takeaway`.
   - **Assumptions checklist:** always include (a) Parallel pre-trends, (b) Enough clusters (`G >= 12`; when `G < 12`,
     use `t(G - 1)` and fail this assumption — wild cluster bootstrap deferred to W7), (c) **No serial correlation
     across relative weeks** (report lag-1 autocorrelation of gap residuals, flagging `|r_1| > 0.40`), and (d) No
     concurrent control shock.
   - **Verdict & TOST:** delegates to `services/inference.py` using `att`, `se`, `df`, and metric threshold (`converted`:
     `0.5 pp`, `checkout_latency_ms`: `25 ms`, `gross_revenue`/`net_margin`: `$5`, uploads: `null` unless user-supplied).
   - **Revenue at stake (`dollar_impact`):** monthly USD impact + CI for `converted`, `gross_revenue`, and `net_margin`;
     `null` for `checkout_latency_ms` and uploads (no fabricated latency-to-revenue elasticity).
   - **Evidence level:** always `"quasi_experimental"` on `interpretation.evidence_level`.
2. **Router & options (`routers/event_impact.py`, `services/profiler.py`):** works on both NovaCart (`vw_sessions` /
   `vw_mobile_latency_daily`) and uploaded CSVs with a date column + categorical segment column. Automatically drops any
   global filter on `segment_by` when fetching the control arm and records it in `sql` + `assumptions`. Rejects
   `treated == control` (`400 bad_filter`), unknown metrics/dimensions (`400 bad_filter`), and `< 2` pre or post bins
   (`422 insufficient_data`).
3. **Frontend studio (`EventImpactModule.tsx`):**
   - Controls: metric, event date, segment dimension, treated arm, control arm, pre/post week window, weekly/daily
     display granularity, action threshold, α; pre-filled on NovaCart with the Aug 12 mobile-vs-desktop default preset.
   - Visuals (Plotly, `theme.ts` semantic tokens): (a) **Event-study plot** (leads & lags with 95% CI error bars, vertical
     event line between `-1` and `0`, shaded pre-trend region, pre-trend badge); (b) **Parallel-trends chart** (treated vs
     control raw series across the event boundary).
   - Dual-audience Interpretation Card with `<VerdictPill>`, `<EvidenceBadge level="quasi_experimental">`, monthly
     revenue-at-stake callout (when non-null), 2×2 group-means table, assumptions checklist, and **View SQL**.
   - Add 4 glossary entries (`difference_in_differences`, `parallel_trends`, `event_study`, `cluster_robust_se`) in
     `frontend/src/explain/glossary.ts` and wrap terms with `<Term>`.

## Definition of done (in addition to W6-COMMON)
- [ ] NovaCart flagship test (`2026-08-12`, `device`, `mobile` vs `desktop`, `checkout_latency_ms`, `pre_weeks=8`,
      `post_weeks=8`): asserts `att ≈ 171.63 ms`, 95% CI `[165.17, 178.09]` (within tolerance), `p_value > 0` (never
      `0.0`), `verdict.state == "clear_change"`, `pre_trend.passed is True`, `cluster_unit == "week"`,
      `n_clusters == 16`, and `interpretation.evidence_level == "quasi_experimental"`.
- [ ] Synthetic known-truth tests (`SEED = 20261203`): (a) planted step `+50` with parallel trends recovers `att` within
      2 SE and passes `pre_trend`; (b) planted diverging pre-trend (`+5/week` on treated before event) **fails**
      `pre_trend.passed is False` and fails the `"Parallel pre-trends"` assumption; (c) **within-week shared shocks**
      null DGP (independent relative weeks, common arm-week shock shared across observations within each week) confirms
      relative-week gap SEs are wider than naive observation-level OLS SEs and maintain nominal ~5% false-positive rate.
- [ ] Global filter drop test: passing `filters.devices = ["mobile"]` with `segment_by = "device", treated = "mobile",
      control = "desktop"` still fetches desktop, drops the device filter, and documents it in `sql` + `assumptions`.
- [ ] Conversion metric test on NovaCart verifies `dollar_impact` is non-null and matches
      `(att / 100) × treated_post_sessions_per_month × AOV` (within tolerance).
- [ ] Upload CSV test runs end-to-end on a synthetic uploaded table with a date column and group column.

## Decisions (orchestrator, 2026-12-08)
1. **Interaction with global filters:** the backend automatically drops the global filter on `segment_by` and records
   that drop explicitly in `sql: SqlTrace` and `interpretation.details.assumptions`.
2. **Conversion impact copy:** no NovaCart-specific special-case wording — let the pre-trend check and verdict speak for
   themselves on every metric and dataset.
3. **Few clusters (`G < 12`):** use `t(G - 1)` inference and fail the `"Enough clusters"` assumption; wild cluster
   bootstrap is deferred to W7.
4. **Glossary entries:** `L-DID` owns adding its 4 additive glossary entries (`difference_in_differences`,
   `parallel_trends`, `event_study`, `cluster_robust_se`) in `frontend/src/explain/glossary.ts`.
