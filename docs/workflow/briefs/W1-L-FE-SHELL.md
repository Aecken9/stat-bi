# Brief: L-FE-SHELL — executive dashboard on mocks
**Wave:** W1 · **Provider/model:** Gemini 4 Neon (Antigravity) · **Role card:** `roles/frontend-engineer.md` · **Branch:** `lane/L-FE-SHELL-dashboard`

## Goal
The Traditional-BI dashboard (Workflow A, the default mode), fully interactive against mocks, with the Lens toggle wired to global state.

## You own
`frontend/src/components/{HeaderBar,KpiStrip,DashboardGrid,SqlDrawer}*`, `frontend/src/App.tsx`, `frontend/src/state/**`,
`frontend/package.json` and `package-lock.json` (new dependencies only), `docs/img/w1-*.png`

## Inputs
`docs/contracts/API.md`, `frontend/src/mocks/*.json`, `frontend/src/api/types.ts` (generated at the W0 gate; read only),
`frontend/src/api/client.ts`, `frontend/src/theme.ts`, `frontend/src/charts/**` (read only).
- You start from the W0 shell in `App.tsx`, which has placeholder cards and hard-coded numbers: replace them with
  mock data through `client.ts`.
- Take API types from `types.ts` (`components["schemas"][...]`) and drop the hand-written `LensMode` and
  `HealthResponse` in `App.tsx`.
- Chart `data` and `lens_overlay` are untyped in v1; their shapes are in API.md "Fixture shapes for the open types".
  Declare local view types in your components. Percent values are already in percent (12.0 = 12%).
- If you need a change in `theme.ts`, `charts/**` or another file you don't own, file a Contract Change Request.

## Deliverables
1. `HeaderBar`: dataset switcher, filters (Date Range, Channel, Region, Device, Customer Tier), the `Traditional BI ↔ Statistical Lens` toggle.
2. `KpiStrip`: 5 KPI cards with delta arrows; in Lens mode, CI range, median callout, and Signal/Noise badge (from `kpi.lens`).
3. `DashboardGrid`: 4 chart cards (trend, channel, campaigns, AOV) as plain Plotly charts, with a **View SQL** button and a badge slot for blindspots.
4. `SqlDrawer`: a slide-over showing the `SqlTrace` with syntax highlighting and copy.
5. `state/`: filters + lens in a small store (zustand), mirrored to URL query params (the tour and deep links rely on this).

## Definition of done
- [ ] `VITE_USE_MOCKS=1 npm run dev` renders everything; the toggle visibly changes the KPIs
- [ ] `npm run build && npm run lint` green
- [ ] Screenshots of both modes as `docs/img/w1-*.png` (Playwright MCP) · handoff written

## Verification commands
```bash
cd frontend && npm ci && npm run lint && npm run build
cd frontend && VITE_USE_MOCKS=1 npm run dev
```

## Out of scope
Lens overlays on the charts (L-FE-LENS) and the Stat Lab (L-FE-LAB). Leave clearly named slots for them.
