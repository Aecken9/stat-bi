# Brief: L-FE-SHELL — executive dashboard on mocks
**Wave:** W1 · **Provider/model:** Gemini / Flash · **Role card:** `roles/frontend-engineer.md` · **Branch:** `lane/L-FE-SHELL-dashboard`

## Goal
The Traditional-BI dashboard (Workflow A, the default mode), fully interactive against mocks, with the Lens toggle wired to global state.

## You own
`frontend/src/components/{HeaderBar,KpiStrip,DashboardGrid,SqlDrawer}*`, `frontend/src/App.tsx`, `frontend/src/state/**`

## Deliverables
1. `HeaderBar`: dataset switcher, filters (Date Range, Channel, Region, Device, Customer Tier), the `Traditional BI ↔ Statistical Lens` toggle.
2. `KpiStrip`: 5 KPI cards with delta arrows; in Lens mode, CI range, median callout, and Signal/Noise badge (from `kpi.lens`).
3. `DashboardGrid`: 4 chart cards (trend, channel, campaigns, AOV) as plain Plotly charts, with a **View SQL** button and a badge slot for blindspots.
4. `SqlDrawer`: a slide-over showing the `SqlTrace` with syntax highlighting and copy.
5. `state/`: filters + lens in a small store (zustand), mirrored to URL query params (the tour and deep links rely on this).

## Definition of done
- [ ] `VITE_USE_MOCKS=1 npm run dev` renders everything; the toggle visibly changes the KPIs
- [ ] `npm run build && npm run lint` green
- [ ] Screenshots of both modes in `docs/img/` (Playwright MCP) · handoff written

## Out of scope
Lens overlays on the charts (L-FE-LENS) and the Stat Lab (L-FE-LAB). Leave clearly named slots for them.
