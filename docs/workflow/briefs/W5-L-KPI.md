# Brief: L-KPI — honest KPI tiles and the revenue bridge
**Wave:** W5b · **Provider/model:** Claude Sonnet · **Role card:** `docs/workflow/roles/backend-engineer.md` (+ frontend-engineer.md) · **Branch:** `lane/L-KPI-tiles`

**Read `docs/workflow/briefs/W5b-COMMON.md` first.** Its rules, definition of done and environment notes apply in full.

## Goal
The KPI strip claims too much: "Noise" on non-significant changes, level intervals on census totals, a sessions delta and a
test on different bases, and five independent tests on metrics that multiply into revenue. Make every tile answer the
decision question honestly, and add the revenue bridge that explains why revenue moved.

## You own (edit only these, plus the shared-file rules in W5b-COMMON)
`backend/app/routers/kpis.py`, `backend/app/routers/bridge.py`, new `backend/app/services/kpi_*.py` if needed,
`backend/tests/test_api_kpis*.py` and new `backend/tests/test_kpi_*.py`, `frontend/src/components/KpiStrip.tsx`, a new
`frontend/src/components/RevenueBridge*.tsx`, and an additive slot for the bridge card in `DashboardGrid.tsx`. Mocks: the
KPI and bridge fixtures.

## Inputs (read, don't edit)
`docs/stats-audit.md` (§2 (the intervals answer), D1–D3, D5–D8, D14 (tiles)) · `docs/contracts/API.md` Wave 5 pins (pins 1, 2, 3, 5) ·
`backend/app/services/inference.py` · `frontend/src/explain/LANGUAGE.md` · `AGENTS.md`.

## Deliverables
1. **Verdicts:** every KPI gets a `Verdict` on the change (pin 1), with the user's thresholds (request `thresholds`,
   defaults 0.5 pp / 5% / $5). The Lens shows `<VerdictPill>`. Drop the "Noise" and "Signal" badges and the old
   `kpi.lens` once the strip has moved.
2. **Per-day basis for flows** (sessions, orders, revenue, net profit): the headline shows the change per day, with the
   total beside it ("−3.0% total · +0.2% per day"). The delta and the test use the same basis. Use the toolkit's per-day
   change. Day-of-week handling is the toolkit's choice; print it in the details.
3. **No level intervals** on any tile. One interval, on the change. A hover explains what an interval on census data means
   (it describes the underlying rate, not the booked number), using the glossary.
4. **Conversion:** Newcombe score CI and test, clustered by `customer_id` (anonymous sessions are singletons). **AOV:**
   retail mean (`is_wholesale` excluded, `segment_note` says so), the median beside it, and a BCa bootstrap CI on the
   change in the mean.
5. **Net margin → Net profit** (label; keep the id).
6. **`comparison_window`** on the strip ("Nov 2026 vs Oct 2026 · per day").
7. **D6:** prove that revenue runs its own test: a regression test that the revenue p differs from the conversion p
   under default filters. Report whether the old 0.31 = 0.31 was a coincidence.
8. **Revenue bridge** (pin 3, `routers/bridge.py`): log/LMDI decomposition into calendar days × traffic/day × conversion ×
   AOV (× margin % for net profit), with bootstrap CIs in the Lens. Waterfall card on the dashboard beside the KPIs, in
   both views (Traditional shows the bars without intervals). `segment_note` when its all-order AOV differs from the
   retail tile. Must reproduce audit 1's split for Nov vs Oct: calendar ~29.5%, conversion ~50.5%, AOV ~21.9%,
   traffic/day ~−1.8% of the log drop (assert within tolerance).

## Out of scope
Expected-range bands on trend charts (W6 L-VIZ). The trend, channel, campaign and AOV cards (other lanes).

## Orchestrator decisions (from L-STATS-CORE, 2026-12-07)
- **Per-day basis:** the headline and the verdict use pin 2's raw per-day ratio (total ÷ calendar days), so the numbers on
  screen match the test. The toolkit's weekday-adjusted estimate goes in Statistical Details. No CCR.
