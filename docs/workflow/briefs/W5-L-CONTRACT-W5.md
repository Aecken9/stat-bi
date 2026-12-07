# Brief: L-CONTRACT-W5 — pin the Wave 5 contract
**Wave:** W5a · **Provider/model:** Claude Sonnet · **Role card:** `docs/workflow/roles/backend-engineer.md` · **Branch:** `lane/L-CONTRACT-W5-pins`

## Goal
Wave 5 changes what the dashboard and Stat Lab claim (`docs/stats-audit.md`). Six feature lanes (W5b) will run in
parallel and must not touch `schemas.py`. Pin **every** API shape they need now. Add the fields as optional or nullable
and serve stub values, so master stays green until each feature lane fills them in.

## You own (edit only these)
`docs/contracts/API.md` (new section "Wave 5 pins") · `backend/app/schemas.py` · `backend/tests/test_schemas.py` ·
`frontend/src/mocks/**` · `frontend/src/api/types.ts` (by `npm run gen:types` only) · the smallest edits in
`backend/app/routers/**` and `frontend/src/**` needed to keep build, lint, tests and e2e green with the new shapes
(stubs: null or empty values; no new behaviour).

## Inputs (read, don't edit)
`docs/stats-audit.md` (the decisions: §3 D1–D16, §4, §5, §8) · `AGENTS.md` · `docs/contracts/API.md` (all earlier pins) ·
`docs/contracts/DATA_SPEC.md` · `backend/app/routers/**` and `backend/app/services/**` to see today's shapes.

## Deliverables: the shapes to pin (names are suggestions; keep them consistent)
1. **`Verdict`** (shared): `state: "clear_change" | "inconclusive" | "no_meaningful_change" | "insufficient_data"`,
   `estimate`, `ci_low`, `ci_high` (of the **change**), `unit` (`"pp" | "pct" | "usd" | "count" | …`), `threshold`
   (the smallest change worth acting on, same unit), `p_value`, `tost_p` (nullable), `method` (short text), `basis`
   (`"per_day" | "total" | "rate" | "mean"`).
2. **KPI** (D1–D3, D7, D8): the level CI goes; add `verdict: Verdict`, `basis`, `per_day_value`/`per_day_previous`
   (flows), `median`/`median_previous` (AOV), `segment_note` (for example "retail orders; 6 wholesale orders shown
   separately"), `comparison_window` (for example "Nov 2026 vs Oct 2026 · per day"). The `net_margin` label becomes
   "Net profit" (keep the id). The request takes optional `thresholds` per KPI id (defaults in API.md: conversion 0.5 pp,
   flows 5%, AOV $5). Keep the old `lens.badge` field until the UI moves, or map it. Say which in API.md.
3. **Revenue bridge** (D5): a new chart id `revenue_bridge` on the existing chart route, whose steps are calendar days,
   traffic per day, conversion and AOV (optionally margin %), each with an estimate and CI. Pin the shape.
4. **Evidence level** (D16) on every insight, callout and blindspot: `evidence: "randomized" | "quasi_experimental" |
   "adjusted_association" | "descriptive"`.
5. **`comparison_window`** on every dashboard card response (D14).
6. **Hypothesis** (§4.1): remove achieved or observed power; add `power_at_target {target, power, n_needed}`,
   `mde_text`, `design: "randomized" | "before_after" | "observational_groups"`, `verdict: Verdict`, `dollar_impact
   {per_month, ci_low, ci_high}` (nullable), `clustered_by` (nullable column name), `continuous_method` (Welch + BCa,
   quantile difference, explicit Mann-Whitney). The request takes optional `threshold`.
7. **Regression** (§4.2): `wording` (fixed "adjusted association"), `e_value`, `treatment_vif`, `rows_dropped`,
   `standardized` coefficients, `influence {top_rows, max_cooks_d}`, `sensitivity` rows (robust, without wholesale)
   each with the treatment estimate, `plausibility_warning`, `control_warnings` (post-treatment or mediator). The
   request takes optional `control_roles`, an outcome alternative, and an excluded segment.
8. **Distribution** (§4.4): request `segment: "all" | "retail" | "wholesale"` (NovaCart) and `qq: "normal" |
   "lognormal"`; response `fence_method`, `clipped_points`, `concentration {top_0_1_pct_share, top_1_pct_share}`,
   `lorenz` points, and a top-tail sensitivity curve. The Order value chart takes the same `segment`.
9. **Time series** (§4.3): `level_shift {date, size, ci_low, ci_high}`, `cusum_p {value, resamples, floor_hit}` (block
   bootstrap), `variance_change`, latency `statistic: "mean" | "p75" | "p95"`, `backtest {coverage_80, coverage_95,
   windows}`, `forecast_caveats: string[]`.
10. **Lens cards** (D9–D11): Simpson rate and mix with CIs, `sign_test_p`, `cmh_p`, per-channel change and CI; campaigns:
    `tau`, credible intervals, `rank_low`/`rank_high`, `revenue_per_session`; chart annotations get
    `kind: "related_event"`.

Then: update `test_schemas.py` (every new model validates its fixture), the mocks (`VITE_USE_MOCKS=1` must still build and
render), and regenerate `types.ts`.

## Definition of done
- [ ] API.md "Wave 5 pins" is complete enough that each W5b lane can work without touching `schemas.py`
- [ ] `cd backend && uv run pytest -q` and `uv run ruff check .` green; `cd frontend && npm run lint && npm run build &&
      VITE_USE_MOCKS=1 npm run build` green; `npm run test:e2e` green
- [ ] no visible behaviour change yet (stubs only); the DATA_SPEC story numbers unchanged
- [ ] Handoff per `playbooks/lane-handoff.md` with `cross-reviewer`

## Out of scope
Implementing any statistic (L-STATS-CORE and the W5b lanes do that). UI redesign. The SQL Workbench contract (W6).

## Hints
- Prefer one shared `Verdict` model over per-feature copies.
- Pin what each W5b lane reads in `docs/stats-audit.md` §8. If a field is ambiguous, write the decision into API.md.
- On Windows run `uv run python -m uvicorn` for `gen:types`. Make sure no uvicorn, vite or esbuild children are left
  afterwards. Only one Playwright browser user at a time.
