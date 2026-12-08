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
  `frontend/src/components/StatLab/{vocabulary,types}.ts`, `frontend/src/mocks/statlab-event-impact.json` (and
  `statlab-options-*.json` once live), `docs/img/w6-did-*.png`.

## Pins you fill (`docs/contracts/API.md` Wave 6 pins)
- **§3** `POST /api/statlab/event-impact` (`EventImpactRequest` → `EventImpactResponse`) and
  `StatLabOptionsResponse.event_impact` (`EventImpactOptions`).

## Deliverables
1. **Pure DiD engine (`backend/app/services/did.py`, no FastAPI imports):**
   - Two-way fixed-effects DiD (`y ~ treated + post + treated:post` / period + group fixed effects) with **CR1
     week-clustered standard errors** (`cluster_unit = "week"`, `t` inference with `df = n_clusters - 1`, warning in
     assumptions when `n_clusters < 12`).
   - Dynamic **event-study regression** over relative periods `-pre_weeks .. +post_weeks - 1` with `rel_period == -1`
     omitted as reference (`estimate = 0.0`, `is_reference = True`), returning week-clustered 95% CIs per lead/lag.
   - **Pre-trend joint Wald / F test** across all leads (`rel_period <= -2`): `PreTrendCheck` (`joint_p_value`, `passed`,
     `lead_periods`, `max_abs_lead`, `note`). Failed pre-trends fail the `"Parallel pre-trends"` assumption and add an
     explicit caution to `interpretation.executive.takeaway`.
   - **Verdict & TOST:** delegates to `services/inference.py` using the week-clustered `att`, `se`, `df`, and metric
     threshold (`converted`: `0.5 pp`, `checkout_latency_ms`: `25 ms`, `gross_revenue`/`net_margin`: `$5`, uploads:
     `null` unless user-supplied).
   - **Revenue at stake (`dollar_impact`):** monthly USD impact + CI for `converted`, `gross_revenue`, and `net_margin`;
     `null` for `checkout_latency_ms` and uploads (no fabricated latency-to-revenue elasticity).
   - **Evidence level:** always `"quasi_experimental"` on `interpretation.evidence_level`.
2. **Router & options (`routers/event_impact.py`, `services/profiler.py`):** works on both NovaCart (`vw_sessions` /
   `vw_mobile_latency_daily`) and uploaded CSVs with a date column + categorical segment column. Rejects
   `treated == control` (`400 bad_filter`), unknown metrics/dimensions (`400 bad_filter`), and `< 2` pre or post periods
   (`422 insufficient_data`).
3. **Frontend studio (`EventImpactModule.tsx`):**
   - Controls: metric, event date, segment dimension, treated arm, control arm, pre/post week window, weekly/daily
     display granularity, action threshold, α; pre-filled on NovaCart with the Aug 12 mobile-vs-desktop default preset.
   - Visuals (Plotly, `theme.ts` semantic tokens): (a) **Event-study plot** (leads & lags with 95% CI error bars, vertical
     event line between `-1` and `0`, shaded pre-trend region, pre-trend badge); (b) **Parallel-trends chart** (treated vs
     control raw series across the event boundary).
   - Dual-audience Interpretation Card with `<VerdictPill>`, `<EvidenceBadge level="quasi_experimental">`, monthly
     revenue-at-stake callout (when non-null), 2×2 group-means table, assumptions checklist, and **View SQL**.

## Definition of done (in addition to W6-COMMON)
- [ ] NovaCart flagship test (`2026-08-12`, `device`, `mobile` vs `desktop`, `checkout_latency_ms`, `pre_weeks=8`,
      `post_weeks=8`): asserts `att` in `[165, 178]` ms (consistent with T6 `+168.85 ms` full-year step and `+171.63 ms`
      16-week window), `verdict.state == "clear_change"`, `pre_trend.passed is True`, `cluster_unit == "week"`,
      `n_clusters == 16`, and `interpretation.evidence_level == "quasi_experimental"`.
- [ ] Synthetic known-truth tests (`SEED = 20261203`): (a) planted step `+50` with parallel trends recovers `att` within
      2 SE and passes `pre_trend`; (b) planted diverging pre-trend (`+5/week` on treated before event) **fails**
      `pre_trend.passed is False` and fails the `"Parallel pre-trends"` assumption; (c) weekly-correlated AR(1) null
      confirms week-clustered SEs are wider than naive OLS SEs and maintain nominal ~5% false-positive rate.
- [ ] Conversion metric test on NovaCart verifies `dollar_impact` is non-null and matches
      `(att / 100) × treated_post_sessions_per_month × AOV` (within tolerance).
- [ ] Upload CSV test runs end-to-end on a synthetic uploaded table with a date column and group column.

## Open questions for the orchestrator
1. **Interaction with global filters:** if a user has `filters.devices = ["mobile"]` active on the dashboard (e.g. from
   the Time Series preset) and clicks into Event Impact with `segment_by="device", treated="mobile", control="desktop"`,
   should the backend automatically drop `filters.devices` for the DiD query (and note it in the SQL trace) or require
   the frontend preset to strip it?
2. **Conversion impact of Aug 12 mobile latency:** in `seed_novacart.py`, mobile latency does not drive a negative
   conversion step (desktop conversion actually dips slightly in Q3 due to Paid Social mix shift). Should the Event
   Impact UI show a brief note if the user switches the Aug 12 mobile-vs-desktop case to `converted`, or let the
   pre-trend / verdict speak for itself?
3. **Small-cluster inference (`n_clusters < 12`):** CR1 with `df = n_clusters - 1` is pinned. Should we add a wild
   cluster bootstrap fallback when `n_clusters < 12`, or keep CR1 + failed `"Enough clusters"` assumption?
4. **Glossary entries (`L-EXPLAIN` follow-up):** `difference-in-differences`, `parallel trends`, `event study`, and
   `cluster-robust SE` — should `L-DID` add those 4 entries to `frontend/src/explain/glossary.ts` or leave them to W7?
