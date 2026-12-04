# Brief: L-TOUR — 5-step guided recruiter tour
**Wave:** W3 · **Provider/model:** Gemini 4 Hydrogen (Antigravity) · **Role card:** `roles/frontend-engineer.md` · **Branch:** `lane/L-TOUR-guided`

## Goal
A floating tour bar walks a recruiter through the NovaCart blindspots in about 2 minutes (DESIGN.md §4 Workflow C):
it sets filters, toggles the Statistical Lens and opens the Stat Lab, with a short callout at each step.

## You own (edit only these)
- `frontend/src/components/GuidedTour.tsx`, `frontend/src/tour/**` (new)
- `frontend/src/main.tsx` (mount the tour next to `<App />`; don't touch `App.tsx`)
- `docs/img/w3-tour-*.png`

## Inputs (read, don't edit)
`AGENTS.md` · `docs/DESIGN.md` §3–4 · `frontend/src/state/**` (drive the app through the store's public actions:
lens, filters, `openStatLabWithPreset`, active view) · `frontend/src/mocks/dashboard-blindspots.json` (the presets) ·
`frontend/src/theme.ts` · the dashboard and Stat Lab components (read only, for `data-testid`s and aria labels).

## Deliverables
1. A tour started by a visible "Take the 2-minute tour" launcher and by `?tour=1`; Next / Back / Exit; Esc exits;
   progress "Step n of 5"; the tour bar never covers the element it points at.
2. Five steps, each setting up the app state itself (so any step works if reached directly):
   1. **Phantom crisis:** KPI strip, toggle Lens, point at the conversion card's Noise badge and CI.
   2. **Simpson's paradox:** the channel card's alert (rate vs mix).
   3. **Small-sample mirage:** the campaigns card, switch to EB shrinkage / funnel view.
   4. **Whale skew:** the AOV card, "Exclude Top 1%".
   5. **Confounded promo:** open the Stat Lab regression via the blindspot preset; point at naive vs adjusted.
   Close with a short summary that also mentions the mobile latency changepoint and the CSV upload.
3. Highlight the target (spotlight or outline) and scroll it into view; handle a target that is still loading.
4. Exiting restores the URL without `tour=1`; Back/Forward during the tour doesn't break it.

## Definition of done
- [ ] `cd frontend && npm ci && npm run lint && npm run build` and `VITE_USE_MOCKS=1 npm run build` green
- [ ] Full tour run with mocks, every step screenshotted (`docs/img/w3-tour-*.png`), no console errors; also at 1024 px wide
- [ ] Handoff per `playbooks/lane-handoff.md`, listing every selector the tour depends on

## Out of scope
Any file you don't own. L-CSV-UI is editing `App.tsx`, `HeaderBar.tsx`, `state/**` and `StatLab/**` in parallel; if
you need a `data-testid` or store action that doesn't exist, use a stable aria label or role instead, and list the
gap in your handoff (don't edit their files). No new npm deps without a CCR.
