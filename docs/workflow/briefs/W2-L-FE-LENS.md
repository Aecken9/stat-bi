# Brief: L-FE-LENS — Statistical Lens overlays on the dashboard
**Wave:** W2 · **Provider/model:** Gemini 4 Neon (Antigravity) · **Role card:** `roles/frontend-engineer.md` · **Branch:** `lane/L-FE-LENS-overlays`

## Goal
When the user flips to Statistical Lens, every chart upgrades in place to show what traditional BI misses
(DESIGN.md §4 Workflow A). This is the heart of the demo.

## You own (edit only these)
- `frontend/src/components/lens/**`, `frontend/src/charts/**`
- `frontend/src/components/DashboardGrid.tsx`, `frontend/src/components/KpiStrip.tsx` (L-FE-SHELL is done; you now own them)
- `docs/img/w2-lens-*.png`

## Inputs (read, don't edit)
`AGENTS.md` · `docs/DESIGN.md` §3–4 · `docs/contracts/API.md` ("Fixture shapes" and "Wave 2 pins") ·
`frontend/src/mocks/dashboard-*.json` · `frontend/src/api/{types,client}.ts` · `frontend/src/theme.ts` ·
`frontend/src/App.tsx`, `frontend/src/state/**` (owned by L-FE-LAB this wave; read only).

## Deliverables
In Statistical Lens, from `lens_overlay` (traditional mode stays exactly as it is):
1. **Trend:** 95% CI ribbon on conversion; changepoint marker(s) with a short label.
2. **Channel:** a **Simpson's Paradox Alert** when `simpson_detected`, with a rate-vs-mix breakdown (Kitagawa) and per-channel CIs.
3. **Campaigns:** error bars on conversion; an **Empirical Bayes Shrinkage / Funnel Plot** toggle (shrunk vs raw
   with rank change; funnel plot with 95% and 99.8% bounds); an FDR significance indicator (`n_significant`, `fdr_q`).
4. **AOV:** mean bars swap to violin/box distributions per quarter, with a live **"Exclude Top 1% Outliers"**
   toggle (client-side from the distribution values) showing the mean move; mark wholesale orders; show skew.
   For the promo view, the naive vs adjusted effect (`promo_adjusted`).
5. Blindspot badges stay readable and open a short explanation with **Investigate in Stat Lab →** (already
   wired through `onInvestigate`; keep it working).
6. Works from mocks **and** from the real API (`npm run dev` with the backend on :8000 once L-API lands;
   until then mocks only). Handle missing or null overlay fields without crashing.

## Definition of done
- [ ] `cd frontend && npm ci && npm run lint && npm run build` green; `VITE_USE_MOCKS=1 npm run build` green
- [ ] Screenshots with the Playwright MCP of each upgraded chart in Lens mode: `docs/img/w2-lens-*.png`
- [ ] Toggling lens back and forth leaves no stale overlay; no console errors
- [ ] Handoff written per `playbooks/lane-handoff.md`

## Out of scope
- Stat Lab, App.tsx, state, routing (L-FE-LAB). Backend. New npm dependencies (Plotly already does violin, box, error bars, shapes); if you truly need one, add a CCR row in BOARD.md first.
- `theme.ts` changes: CCR.

## Hints
- `ChartData` / `LensOverlay` are untyped; declare local view types from the fixture shapes and narrow defensively.
- Plotly is lazy-loaded (~4.7 MB chunk); don't import it eagerly.
- Percent values are already percent (12.0 = 12%).
