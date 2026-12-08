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
   on the selected metric (per-day normalized for flow metrics, floored at 0 for non-negative metrics). Note the small-k
   `t_2` caveat: at `k = 3` prior months (`df = 2`, `t_{2, 0.975} = 4.303`), early-window bands are notably wide — label
   the trailing window count (`k`) in tooltips / Statistical Details so users understand why the first points are wider.
   Remove `expected_range` from `w5/dashboard-chart-trend.json` once live and apply to main fixture.
2. **Trend metric picker & small multiples:** allow switching between Conversion, Revenue, Orders, AOV, Sessions, and
   Net profit, plus a `None / By device / By region` small-multiples toggle.
3. **KPI sparklines & global comparison mode:** monthly sparkline inside each KPI tile (`include_sparklines: true`);
   global `MoM / QoQ / Custom` comparison control in the sticky filter bar using `services/comparison.py`, propagated
   to every period-comparing endpoint (KPIs, Channel, AOV, Revenue Bridge, Channel Economics, What-changed, Root cause —
   not Blindspots).
4. **Cross-filtering with undo:** Plotly brush on trend and click on channel / small-multiple / economics bars update
   global `Filters`, pushing the prior snapshot onto an undo stack surfaced as an **Undo filter** chip in the sticky bar.
5. **Channel economics card & endpoint:** standalone card next to Channel backed by live
   `POST /api/dashboard/channel-economics` computing CPO, ROAS, margin per session, and net contribution per session for
   channels and campaigns, with seeded 95% bootstrap CIs (`SEED = 20261203`), small-cell flagging (`sessions < 30` or
   `orders < 5`), paid-channels-only overall CPO/ROAS (`paid_only_ratios: true`), `verdict` judging change in
   `net_contribution_per_session` when comparing two periods, and spend-scope enforcement (`spend_note` when
   region/device/tier filter hides spend).
6. **Layout polish (audit §7):** fluid full-width dashboard grid, 13 px minimum readable text, sticky filter bar, plus
   W5b carry-over cleanup on AOV card duplicate window/evidence badge if touched in `DashboardGrid.tsx`.
7. **Stretch:** KPI action-threshold UI controls in `HeaderBar` / `KpiStrip` (backend already honours `KpisRequest.thresholds`).

## Definition of done (in addition to W6-COMMON)
- [ ] Backend tests assert exact NovaCart full-year channel economics: Paid Social CPO ≈ `$22.28`, ROAS ≈ `5.59×`,
      margin/session ≈ `$4.95`, net contribution/session ≈ `$3.31`; Email ROAS ≈ `35.75×`, CPO ≈ `$3.60`; Organic
      Search and Direct have `spend == 0`, `cost_per_order is None`, `roas is None`; paid-only overall CPO ≈ `$12.23`
      and ROAS ≈ `10.71×`.
- [ ] Backend test asserts spend-scope guard: filtering `devices=["mobile"]` nulls `spend`, `cost_per_order`, `roas`,
      and `net_contribution_per_session` and populates `spend_note`.
- [ ] Backend test asserts `expected_range` on Nov 2026 conversion and revenue (per-day calendar normalization tested on
      30- vs 31-day synthetic months).
- [ ] Backend test asserts `comparison_mode="custom"` with inverted dates returns `400 bad_filter`, and `qoq` switches
      KPI window to `2026-Q3 vs 2026-Q2` (via `services/comparison.py`).
- [ ] E2E or component test covers brushing/clicking to filter and clicking **Undo filter** to restore prior filters.

## Decisions (orchestrator, 2026-12-08)
1. **Channel economics placement:** standalone card next to the Channel card in `DashboardGrid`.
2. **Global comparison mode scope:** applies to every endpoint that compares periods (KPIs, Channel, AOV, Revenue
   Bridge, Channel Economics, Explore, What-changed, Root cause), via `backend/app/services/comparison.py`; **not**
   Blindspots.
3. **Campaign click cross-filtering:** no `campaign_ids` in `Filters` for W6; clicking a campaign row filters
   `filters.channels` to that campaign's channel.
4. **KPI threshold UI controls:** stay a separate item — assigned to `L-VIZ` as a **stretch** deliverable.
