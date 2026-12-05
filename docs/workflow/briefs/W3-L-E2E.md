# Brief: L-E2E — Playwright end-to-end tests for the tour, CSV flow and dashboard
**Wave:** W3 (gate lane) · **Provider/model:** Claude Sonnet · **Role card:** `docs/workflow/roles/frontend-engineer.md` · **Branch:** `lane/L-E2E-playwright`

## Goal
The Wave 3 gate is "Playwright E2E green on the guided tour + CSV flow". Build a small, fast, non-flaky Playwright
suite that runs the real app (FastAPI + DuckDB + Vite, no mocks) and proves the three user journeys a visitor takes:
the dashboard with the Statistical Lens, the guided tour, and uploading their own CSV. It runs locally with one
command and in CI on every PR.

## You own (edit only these)
- `frontend/e2e/**` (new: specs, fixtures, helpers) · `frontend/playwright.config.ts` (new)
- `frontend/package.json` and `frontend/package-lock.json`: only to add `@playwright/test` as a devDependency and a
  `test:e2e` script (note the new dependency in your handoff)
- `frontend/tsconfig*.json` and `frontend/eslint.config.js`: only what's needed so `npm run lint` and `npm run build`
  stay green with the e2e files present
- `.github/workflows/ci.yml`: add one `e2e` job (don't change the existing jobs)
- `.gitignore`: Playwright output folders

## Inputs (read, don't edit)
`AGENTS.md` · `docs/DESIGN.md` §4 · `docs/contracts/API.md` (Wave 2 and Wave 3 pins) · `docs/contracts/DATA_SPEC.md`
(the trap numbers) · the merged tour (`frontend/src/tour/**`; its Handoff Log entry lists every selector it relies on),
CSV UI (`CsvUploadModal.tsx`, `DatasetOverview/**`) and Stat Lab (`StatLab/**`) for their `data-testid`s.

## Deliverables
1. **Config:** Chromium only. `webServer` starts (a) the API: build NovaCart (`uv run python -m app.db.seed_novacart`)
   then `uv run python -m uvicorn app.main:app --port 8000` from `backend/`, with `STATLENS_DATA_DIR` pointing at a fresh
   temp folder holding the seeded `novacart.duckdb`, so uploads never land in `backend/data/uploads/`; and (b) Vite on
   5173. `reuseExistingServer` off in CI. Traces and screenshots on failure; `retries: 0` locally, `1` in CI.
2. **`dashboard.spec.ts`:** default load shows the KPI strip; toggling the Lens shows the conversion card's "noise"
   verdict for Nov vs Oct (−5.47%, p 0.308); the blindspot list has all 7; one "Investigate" handoff lands in the Stat
   Lab with a result; the SQL Inspector shows a `vw_` query.
3. **`tour.spec.ts`:** start with `?tour=1`, walk all 5 steps and the summary, asserting at each step that the target
   is visible and highlighted, plus one real number per step from DATA_SPEC (for example Paid Social share 11.8% → 25.6%,
   Alumni Pilot shrunk to 14.2%, promo naive +$6.47 vs adjusted −$41.41). Then check Back, Esc and that exiting removes `tour=1`.
4. **`csv.spec.ts`:** upload a small committed fixture CSV (`frontend/e2e/fixtures/*.csv`, deterministic: generate it once
   with a seeded script kept next to it, `SEED = 20261203`), with skew, a small group, missing values and a date column. Check:
   the overview cards in Traditional, the Lens checks (`skew`, `small_n`, `missing`), an "Investigate" handoff that runs in
   the Stat Lab on the upload, and all four Stat Lab modules give a result on it. Error path: a non-CSV file shows a clear
   `upload_invalid` message and the modal stays usable.
5. **CI:** an `e2e` job (ubuntu) that installs uv + Node, runs `npx playwright install --with-deps chromium`, and runs the
   suite. Upload the HTML report as an artifact on failure.

## Definition of done
- [ ] `cd frontend && npm run test:e2e` green locally 3 runs in a row (no retries used), whole suite under 3 minutes
- [ ] `npm run lint`, `npm run build` and `VITE_USE_MOCKS=1 npm run build` still green; `pytest -q` untouched and green
- [ ] the `e2e` CI job green on the PR
- [ ] Handoff per `playbooks/lane-handoff.md`, listing every selector the suite depends on and the suite's runtime

## Out of scope
Any app code. If a journey needs a `data-testid` that doesn't exist, prefer a role or aria label; if none is stable,
add a Contract Change Request row in BOARD.md and use the most stable locator meanwhile. Don't fix app bugs you find:
list them in the handoff (and mark a test `test.fixme` with the bug only if it blocks the gate, then tell the orchestrator).

## Hints
- Use web-first assertions (`await expect(locator).toHaveText(...)`) and never fixed sleeps; Plotly charts render
  async, so wait for the card's own ready state or test id, not the canvas.
- On Windows run uvicorn as `uv run python -m uvicorn` (`uvicorn.exe` is blocked). Make sure servers and their child
  processes are gone after local runs (stopping the shell doesn't kill vite/esbuild children).
- Look up current `@playwright/test` config options (`webServer` arrays, `env`) with context7 before writing the config.
