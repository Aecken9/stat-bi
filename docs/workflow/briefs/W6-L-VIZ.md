# Brief: L-VIZ — core charts, cross-filtering, expected-range band & channel economics (DRAFT)
**Wave:** W6b · **Provider/model:** TBD · **Role card:** `docs/workflow/roles/frontend-engineer.md` (+ `backend-engineer.md`) · **Branch:** `lane/L-VIZ-charts`

**Read `docs/workflow/briefs/W6-COMMON.md` first.** Its rules, definition of done, and environment notes apply in full.

## Goal
Upgrade the Executive BI Canvas from four fixed views into a fluid, cross-filtered analytical canvas (`docs/stats-audit.md`
§7, D3, D14): a trend metric picker with trailing-month expected-range bands and device/region small multiples, KPI
sparklines, a global comparison mode, click/brush cross-filtering with an undo chip, and a Channel Economics card
answering whether Paid Social's growth paid off.

## You own (edit only these, plus shared-file additive rules in W6-COMMON)
- **Backend:** `backend/app/routers/channel_economics.py`, new `backend/app/services/viz_*.py`, additive trend
  (`metric`, `split_by`, `expected_range`) edits inside `trend()` in `backend/app/routers/charts.py`, additive
  `sparkline` / `comparison_mode` edits inside `backend/app/routers/kpis.py`, additive helpers in
  `backend/app/services/bi_queries.py`, new `backend/tests/test_viz_*.py` and `backend/tests/test_api_channel_economics.py`.
- **Frontend:** `frontend/src/components/ChannelEconomics*.tsx`, `frontend/src/components/{DashboardGrid,KpiStrip}.tsx`,
  additive filter-bar / comparison-mode / undo-chip controls in `frontend/src/components/HeaderBar.tsx`,
  `frontend/src/charts/**`, `frontend/src/state/**` (cross-filter undo stack), `frontend/src/mocks/dashboard-channel-economics.json`
  (and `dashboard-chart-trend.json` / `w5/dashboard-chart-trend.json` once `expected_range` is live), `docs/img/w6-viz-*.png`.

## Pins you fill (`docs/contracts/API.md` Wave 6 pins)
- **§1a** Cross-filtering onto global `Filters` (trend brush → `date_from`/`date_to`; channel/small-multiple/campaign
  click → `channels`/`devices`/`regions`; client-side undo stack & Undo filter chip).
- **§1b** Global comparison mode (`comparison_mode: "mom" | "qoq" | "custom"` + `comparison_window`).
- **§1c** KPI sparklines (`KpisRequest.include_sparklines`, `Kpi.sparkline`).
- **§1d** Trend metric picker (`conversion_pct`, `revenue`, `orders`, `aov`, `sessions`, `net_margin`),
  `lens_overlay.expected_range` (closes W5b L-LENS-CARDS carry-over), and `small_multiples` (`split_by: "device" | "region"`).
- **§1e** `POST /api/dashboard/channel-economics` (`ChannelEconomicsRequest` → `ChannelEconomicsResponse`) at both
  `channel` and `campaign` levels, with bootstrap CIs and Wave 2 spend-scope nulling when region/device/tier filters apply.

## Deliverables
1. **Expected-range band on Trend:** trailing 6-month (min 3 prior months) t-prediction interval `mean ± t × s × sqrt(1 + 1/k)`
   on the selected metric (per-day normalized for flow metrics, floored at 0 for non-negative metrics). Remove
   `expected_range` from `w5/dashboard-chart-trend.json` once live and apply to main fixture.
2. **Trend metric picker & small multiples:** allow switching between Conversion, Revenue, Orders, AOV, Sessions, and
   Net profit, plus a `None / By device / By region` small-multiples toggle.
3. **KPI sparklines & global comparison mode:** monthly sparkline inside each KPI tile (`include_sparklines: true`);
   global `MoM / QoQ / Custom` comparison control in the sticky filter bar echoed onto card `comparison_window` labels.
4. **Cross-filtering with undo:** Plotly brush on trend and click on channel / small-multiple / economics bars update
   global `Filters`, pushing the prior snapshot onto an undo stack surfaced as an **Undo filter** chip in the sticky bar.
5. **Channel economics card & endpoint:** live `POST /api/dashboard/channel-economics` computing CPO, ROAS, margin per
   session, and net contribution per session for channels and campaigns, with seeded 95% bootstrap CIs (`SEED = 20261203`),
   small-cell flagging (`sessions < 30` or `orders < 5`), and spend-scope enforcement (`spend_note` when region/device/tier
   filter hides spend).
6. **Layout polish (audit §7):** fluid full-width dashboard grid, 13 px minimum readable text, sticky filter bar, plus
   W5b carry-over cleanup on AOV card duplicate window/evidence badge if touched in `DashboardGrid.tsx`.

## Definition of done (in addition to W6-COMMON)
- [ ] Backend tests assert exact NovaCart full-year channel economics: Paid Social CPO ≈ `$22.28`, ROAS ≈ `5.59×`,
      margin/session ≈ `$4.95`, net contribution/session ≈ `$3.31`; Email ROAS ≈ `35.75×`, CPO ≈ `$3.60`; Organic
      Search and Direct have `spend == 0`, `cost_per_order is None`, `roas is None`.
- [ ] Backend test asserts spend-scope guard: filtering `devices=["mobile"]` nulls `spend`, `cost_per_order`, `roas`,
      and `net_contribution_per_session` and populates `spend_note`.
- [ ] Backend test asserts `expected_range` on Nov 2026 conversion and revenue (per-day calendar normalization tested on
      30- vs 31-day synthetic months).
- [ ] Backend test asserts `comparison_mode="custom"` with inverted dates returns `400 bad_filter`, and `qoq` switches
      KPI window to `2026-Q3 vs 2026-Q2`.
- [ ] E2E or component test covers brushing/clicking to filter and clicking **Undo filter** to restore prior filters.

## Open questions for the orchestrator
1. **Channel economics placement:** should Channel Economics live as a new 6th card in `DashboardGrid` (beside Revenue
   Bridge / Channel card) or as a tab inside the existing Channel card?
2. **Global comparison mode scope:** should switching the global bar to `QoQ` or `Custom` also update the Revenue Bridge
   and Blindspots audit, or only KPIs, Channel, AOV, and Channel Economics?
3. **Campaign click cross-filtering:** since `Filters` has no `campaign_ids` key, API.md §1a pins clicking a campaign row
   to filter `filters.channels` to that campaign's channel. Confirm whether `campaign_ids` should stay out of `Filters`
   or be added via CCR.
4. **W5b carry-overs:** should `L-VIZ` also pick up the W5b carry-over KPI threshold UI controls in `HeaderBar` /
   `KpiStrip`, or keep those separate?
