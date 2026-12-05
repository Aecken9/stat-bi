# Brief: L-POLISH — finish the dashboard
**Wave:** W4 · **Provider/model:** Claude Sonnet · **Role card:** `docs/workflow/roles/frontend-engineer.md` · **Branch:** `lane/L-POLISH-dashboard`

## Goal
The user wants a finished dashboard they can explore before the statistics audit (DESIGN.md §6.3). Close the polish
backlog in BOARD.md ("L-POLISH backlog (collected through W3)"), apply the three Wave 4 contract pins, and leave every
view (Traditional, Statistical Lens, Stat Lab, upload overview, guided tour) working, fast, consistent and
free of visual defects at 1440 and 1024 px.

## You own (edit only these)
- `frontend/src/**` (`api/types.ts` only by regenerating it with `npm run gen:types`; mocks updated to the new shapes)
- `backend/app/**`, including `backend/app/schemas.py` **only for API.md "Wave 4 pins" 1–3**, and `backend/tests/**`
- `frontend/e2e/**` (only to keep the suite green when a selector or label you change moves)
- `README.md`, `docs/architecture.md`, `docs/img/**`

## Inputs (read, don't edit)
`AGENTS.md` · `docs/contracts/API.md` (all pins, especially **Wave 4 pins**) · `docs/contracts/DATA_SPEC.md` ·
BOARD.md backlog and the W3 Handoff Log entries (L-CSV-UI, L-TOUR, L-CSV-API list follow-ups there).

## Deliverables
0. **Sweep first.** Run the app (API :8000, Vite :5173) and use the `ui-qa` subagent on `master` at 1440 and 1024 px:
   Traditional, Lens, every blindspot handoff, all four Stat Lab modules, an uploaded CSV overview in both lenses,
   and the tour. Add new defects to your working list (and to your handoff).
1. **Functional (first):**
   - Stat Lab presets with a short date range leave the channel and AOV cards on 422 `insufficient_data` when the user
     returns: show a friendly "needs two full quarters in the date range" state, and no failing background refetch.
   - Lens campaign and AOV callout pills take 5–8 s on a fresh load though the API answers in < 0.7 s: find the cause
     (request contention, render gating) and fix it; report before/after timings.
   - Investigate presets overwrite the global filters (blindspot count changes 7 → 2–6); restore the user's filters when
     they go back to the dashboard.
   - The wholesale callout stays while outliers are excluded; the Stat Lab blindspot banner stays on other module tabs.
2. **Contract (API.md Wave 4 pins 1–3):** nullable KPI `delta_pct` (CCR #6c), grouping `values` in the options
   (CCR #12, and the two-group form uses them), optional `investigate` with the button hidden (CCR #13). Backend tests
   assert each; `test_schemas.py` fixtures match.
3. **Labels and units:** promo LTV subtitle (per-customer LTV vs per-order margin); $ units in the Distribution
   interpretation; "−$40" not "$−40" on the promo axis; the "Observed" label off the bootstrap bars; the histogram legend
   height at 1024 px; AOV violin mean labels overlapping at small cohorts.
4. **Stat Lab:** a per-channel view for the Simpson preset (the aggregate test alone hides the paradox).
5. **Tour and tests:** `data-testid`s on the campaigns "Funnel Plot" and AOV "Quarterly AOV" buttons and the tour using
   them (CCR #11 rest); focus moves to the destination after a tour summary link.
6. **Docs:** README and `docs/architecture.md` describe the CSV upload, overview and tour as live (not "upcoming stubs");
   refresh the README screenshots, replace its tour and CSV placeholder section with real screenshots, and retake the
   `w3-tour-*.png` set with the current header (both widths).
7. **Sweep last:** `ui-qa` again on the same views; nothing above may be left open without a written reason.

## Definition of done
- [ ] `cd backend && uv run pytest -q` (none skipped) and `uv run ruff check .` green
- [ ] `cd frontend && npm run lint && npm run build && VITE_USE_MOCKS=1 npm run build` green; `npm run test:e2e` green
- [ ] the default-filter story numbers in DATA_SPEC unchanged (KPIs, 7 blindspots and their evidence)
- [ ] each backlog item closed or explained in the handoff; before/after screenshots of the visible fixes in the PR
- [ ] Handoff per `playbooks/lane-handoff.md`, with `cross-reviewer` and `ui-qa` run

## Out of scope
Changing any statistical method, test choice, threshold or interval (the W4 statistics audit decides those: CCR #14,
the KPI intervals on totals, logit quasi-separation, the split-changepoint question). The SQL Workbench and other new
features (W5). New dependencies without noting them.

## Hints
- Work in this order: sweep, functional, contract, labels, Stat Lab, tour/tests, docs, sweep. Commit per item.
- Only one Playwright browser exists: run `ui-qa` and `npm run test:e2e` one at a time, never together.
- On Windows run `uv run python -m uvicorn` (uvicorn.exe is blocked) and make sure vite/esbuild/uvicorn children are gone
  after each run. Delete any `.playwright-mcp` folder you create.
- `npm run gen:types` reads `http://localhost:8000/openapi.json`, so start your backend with the schema change first.
