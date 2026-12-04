# Brief: L-FE-LAB — the Stat Lab (4 modules)
**Wave:** W2 · **Provider/model:** Gemini 4 Neon (Antigravity) · **Role card:** `roles/frontend-engineer.md` · **Branch:** `lane/L-FE-LAB-statlab`

## Goal
The Stat Lab (DESIGN.md §4 Workflow B): four workbenches that open pre-configured from any blindspot's
"Investigate in Stat Lab →" and explain each result to two audiences.

## You own (edit only these)
- `frontend/src/components/StatLab/**`
- `frontend/src/App.tsx` (mount the Stat Lab in the existing `data-slot="statlab-workbench"` and pass the preset; keep the dashboard wiring as is)
- `frontend/src/state/**` (only if the preset handoff needs it; keep URL sync behaviour)
- `docs/img/w2-lab-*.png`

## Inputs (read, don't edit)
`AGENTS.md` · `docs/DESIGN.md` §4 · `docs/contracts/API.md` ("Stat Lab vocabulary" and "Hypothesis result shapes" under Wave 2 pins) ·
`frontend/src/mocks/statlab-*.json`, `dashboard-blindspots.json` (the presets) · `frontend/src/api/{types,client}.ts` ·
`frontend/src/theme.ts` · `frontend/src/charts/**` (L-FE-LENS owns it this wave; use `PlotlyChart`, don't edit) ·
`frontend/src/components/SqlDrawer.tsx` (reuse it for the SQL).

## Deliverables
1. Tabbed Stat Lab with 4 modules, each with a small form whose choices come from API.md "Stat Lab vocabulary",
   current global filters applied, and a Run action:
   - **Hypothesis & A/B:** metric, group_by, two groups (or "all groups" for binary metrics); renders the binary
     shape, the continuous shape and the multi-group BH shape (pin 4): group CIs, difference with CI, test chosen and why, power/MDE, the bootstrap histogram; for multi-group a table with q-values and a funnel plot.
   - **Driver & Confounding:** outcome, predictors, controls, family; naive vs adjusted forest plot, R²/AUC, VIF warnings (≥ 5), residual plot.
   - **Time series:** metric, freq, horizon, device filter; STL panels (observed, trend, seasonal, residual), changepoint markers, forecast with 80/95% bands.
   - **Distribution:** metric and a 0–5% trim slider; histogram + KDE, Q-Q plot, mean/median/trimmed-mean table, the sensitivity curve; the slider updates live (debounced request).
2. **Interpretation card** on every result: *Executive Summary* tab (headline, takeaway, action) and
   *Statistical Details* tab (test, statistics, assumption checks with pass/fail, notes, and **View SQL**).
3. **Preset handoff:** arriving from a blindspot opens the right module with its params and filters and runs
   it once. Browser back/forward keeps working (the store already syncs `?preset=`).
4. Errors (`insufficient_data`, `bad_filter`) show inline with the API message, not as a crash.
5. Works from mocks; with mocks, any request returns the one fixture per module, which is fine.

## Definition of done
- [ ] `cd frontend && npm ci && npm run lint && npm run build` green; `VITE_USE_MOCKS=1 npm run build` green
- [ ] Each of the 7 fixture blindspot presets opens the right module, pre-filled, and renders (Playwright MCP); screenshots of all 4 modules: `docs/img/w2-lab-*.png`
- [ ] No console errors; handoff per `playbooks/lane-handoff.md`

## Out of scope
- Dashboard charts and lens overlays (L-FE-LENS). Backend. New npm dependencies without a CCR row in BOARD.md.

## Hints
- `HypothesisResult` and `charts` are untyped; declare local types from the fixture and pin 4, and narrow on `result.test`.
- Many fields can be `null` (pin 4). Show "n/a", don't crash.
- Keep the module forms usable by the guided tour later (stable `data-testid`s on module tabs, inputs and the Run button).
