# BOARD — task ledger & file ownership

The orchestrator owns this file. Lane agents may only (a) flip their own row's **Status**, and
(b) append to *Contract Change Requests* and *Handoff Log*. Status values: `todo` · `ready` (deps met)
· `doing` · `review` (PR open) · `done` (merged) · `blocked`.

Provider key: **C** = Claude Code (Pro) · **G** = Gemini via Antigravity (Google AI Pro). Model is a default;
the orchestrator may override it in the brief.
Gemini models: **Neon** (`gemini-4-neon`, the "Pro" tier) for heavy coding and all reviews; **Hydrogen**
(`gemini-4-hydrogen`, the "Flash" tier) for lighter tasks. When in doubt, use Neon.

## Waves
| Wave | Lanes running in parallel | Gate to the next wave |
|---|---|---|
| W0 Foundation | L-CONTRACT (C) · L-SCAFFOLD (G) | `schemas.py` + mocks + CI merged; `npm run build` and `pytest` green on master; orchestrator generates `frontend/src/api/types.ts` |
| W1 Core | L-TRAPTEST (C, short) → L-DATA (G) · L-STATS (C) · L-FE-SHELL (G) | `test_traps.py` green; stats unit tests green; dashboard renders from mocks |
| W2 Engine & Lens | L-API (C) · L-BIQ (G) · L-FE-LENS (G) · L-FE-LAB (G) | every endpoint live; UI switched from mocks to the real API |
| W3 Experience | L-CSV (C) · L-TOUR (G) · L-DOCS (G) · L-E2E (C) | Playwright E2E green on the guided tour + CSV flow |
| W4 Hardening | cross-review sweep (C⇄G) · L-POLISH (G) · release (orchestrator) | Phase 5 checklist in DESIGN.md §5 all ticked |

## Lanes
| ID | Wave | Prov / model | Owns (may edit) | Depends on | Brief | Status |
|---|---|---|---|---|---|---|
| L-CONTRACT | W0 | C / Sonnet (plan mode) | `backend/pyproject.toml`, `backend/uv.lock`, `backend/app/{__init__,schemas,main}.py`, `backend/tests/test_schemas.py`, `frontend/src/mocks/**`, `docs/contracts/**`, `.github/**` | — | `briefs/W0-L-CONTRACT.md` | done |
| L-SCAFFOLD | W0 | G / Gemini 4 Hydrogen | `frontend/**` except `src/mocks`, `src/api/types.ts`; `docs/img/w0-shell.png` | — | `briefs/W0-L-SCAFFOLD.md` | done |
| L-TRAPTEST | W1 | C / Sonnet | `backend/tests/test_traps.py`, `backend/tests/conftest.py` | L-CONTRACT | `briefs/W1-L-TRAPTEST.md` | doing |
| L-DATA | W1 | G / Neon | `sql/**`, `backend/app/db/**` | L-TRAPTEST | `briefs/W1-L-DATA.md` | todo |
| L-STATS | W1 | C / Sonnet | `backend/app/services/{__init__,hypothesis,modeling,timeseries,distributions,interpret}.py`, `backend/tests/test_stats_*.py` | L-CONTRACT | `briefs/W1-L-STATS.md` | doing |
| L-FE-SHELL | W1 | G / Neon | `frontend/src/components/{HeaderBar,KpiStrip,DashboardGrid,SqlDrawer}*`, `frontend/src/App.tsx`, `frontend/src/state/**`, `frontend/package.json`, `frontend/package-lock.json`, `docs/img/w1-*.png` | L-SCAFFOLD | `briefs/W1-L-FE-SHELL.md` | doing |
| L-API | W2 | C / Sonnet | `backend/app/main.py`, `backend/app/routers/**`, `backend/app/services/blindspots.py`, `backend/tests/test_api_*.py` | L-DATA, L-STATS | write at W1 gate | todo |
| L-BIQ | W2 | G / Neon | `backend/app/services/bi_queries.py`, `sql/03_audit_queries.sql`, `backend/tests/test_bi_queries.py` | L-DATA | write at W1 gate | todo |
| L-FE-LENS | W2 | G / Neon | `frontend/src/components/lens/**`, `frontend/src/charts/**` | L-FE-SHELL | write at W1 gate | todo |
| L-FE-LAB | W2 | G / Neon | `frontend/src/components/StatLab/**` | L-FE-SHELL | write at W1 gate | todo |
| L-CSV | W3 | C / Sonnet | `backend/app/services/profiler.py`, `backend/app/routers/datasets.py`, `frontend/src/components/CsvUploadModal.tsx` | L-API | write at W2 gate | todo |
| L-TOUR | W3 | G / Hydrogen | `frontend/src/components/GuidedTour.tsx`, `frontend/src/tour/**` | L-FE-LENS, L-FE-LAB | write at W2 gate | todo |
| L-DOCS | W3 | G / Neon | `README.md`, `docs/methodology.md`, `docs/architecture.md`, `docs/img/**` | W2 done | write at W2 gate | todo |
| L-E2E | W3 | C / Sonnet | `e2e/**`, `playwright.config.ts` | W2 done | write at W2 gate | todo |
| L-POLISH | W4 | G / Hydrogen | assigned per finding | W3 done | write at W3 gate | todo |

## Contract Change Requests
| # | Lane | File | Change | Why | Decision |
|---|---|---|---|---|---|
| 1 | L-CONTRACT | `AGENTS.md` | In "Hard rules", replace `sql: string[]` with `sql: SqlTrace` (`{label, sql, params}[]`) | AGENTS.md disagrees with `docs/contracts/API.md`; `schemas.py` follows API.md, and the SQL Inspector needs the labels and params | accepted 2026-12-03 (AGENTS.md updated) |

## Handoff Log
<!-- Append one block per finished lane, via docs/workflow/playbooks/lane-handoff.md -->

### L-CONTRACT — 2026-12-03 — Claude / Sonnet 5.5
- Delivered:
  - `backend/` uv project (Python 3.12): `pyproject.toml` (pytest `traps` marker, ruff rules), `uv.lock`
  - `backend/app/schemas.py`: models for every type and request/response in API.md
  - `backend/app/main.py`: stub app, CORS for :5173, 11 path operations (the chart route serves 4 charts), contract error shape for bad requests
  - `frontend/src/mocks/*.json`: 14 fixtures; the stub serves these files directly
  - `backend/tests/test_schemas.py`: fixtures, routes, OpenAPI, errors, cross-fixture totals, T1–T6
  - `.github/workflows/ci.yml`: a `detect` job replaces the job-level `hashFiles()`; lane guard kept
  - `docs/contracts/API.md`: "v1 conventions" and informative fixture shapes (percent values are in percent: 12.0 = 12%)
- Verified: `uv sync --locked` ok · `uv run ruff check .`: "All checks passed!" · `uv run pytest -q`: 70 passed, 1 warning (Starlette deprecates httpx in TestClient) · live uvicorn served `/api/health` and `/openapi.json` with 11 paths · openapi-typescript 7.13.0 on that spec gives one `Filters`, `alpha?`, `horizon?` · CI result: see the PR checks
- Measured (mock fixtures, not the real DB):
  - T1: Oct 565/4620, Nov 517/4480, drop 5.6%, p = 0.31
  - T2: overall 13.39% → 13.06%, all 6 channels up, Paid Social share +11.0 pp, rate +0.40 pp, mix −0.73 pp, campaign spend up
  - T3: Alumni Pilot n = 18, raw 27.8% → shrunk 13.3% (rank 7), 0/18 pass BH (min q = 0.40)
  - T4: mean AOV +18.0%, median −4.0%, 6 wholesale orders, Q3 skew 18.5
  - T5: naive promo +5.55 USD (p = 0.002), adjusted −29.87 USD (p ≈ 1e-51), max VIF 2.0, promo share VIP 60.8% vs Standard 6.8%
  - T6: step on 2026-08-12, +170 ms (+20.8%), p = 0.001
- Deviations from brief / new deps: new Python deps fastapi, uvicorn[standard], duckdb, pandas, numpy, scipy, statsmodels, scikit-learn, pydantic, python-multipart; dev pytest, ruff, httpx. The fixture generator was a throwaway seeded script (`SEED = 20261203`) and is not committed. Pre-PR review was the Claude `cross-reviewer` (no blockers; findings fixed); the Gemini cross-provider review is still due.
- Open questions / follow-ups:
  - CCR #1 (AGENTS.md `sql` shape).
  - L-DATA / orchestrator: if every Paid Social session carried a `campaign_id`, T2's low Paid Social rate would likely make those campaigns significant and break T3's "0 of 18". The mock campaign rows are a smaller sample that doesn't add up to the channel totals.
  - L-TRAPTEST / L-STATS: on the mock latency series, robust STL bends the trend around the step, and CUSUM on its residuals misses 2026-08-12 by more than 7 days. Non-robust STL, or CUSUM on observed − seasonal, finds it.
  - L-API: unknown routes and wrong methods still return FastAPI's `{detail}` body; API.md has no error code for them.
  - L-TRAPTEST's PR will be red until L-DATA lands. Later API tests may need a seed step in CI.

### L-SCAFFOLD — 2026-12-03 — Gemini 4 Hydrogen (Antigravity)
- Delivered: Vite + React 18 + TypeScript (strict) + Tailwind + ESLint + Plotly scaffold (`frontend/package.json`, `frontend/package-lock.json`, `frontend/vite.config.ts`, `frontend/tsconfig*.json`, `frontend/tailwind.config.ts`, `frontend/eslint.config.js`), single-source theme tokens emitting RGB channels (`frontend/src/theme.ts`), generic typed API client wired to `frontend/src/mocks/*.json` via `VITE_USE_MOCKS=1` (`frontend/src/api/client.ts`; temporary `mocks-tmp/` and fallback removed after L-CONTRACT merged), shared Plotly layout/lazy wrapper (`frontend/src/charts/layout.ts`, `frontend/src/charts/PlotlyChart.tsx`, `frontend/src/charts/PlotlyChartInner.tsx`), executive SaaS app frame (`frontend/src/App.tsx`, `frontend/src/main.tsx`, `frontend/src/index.css`, `frontend/index.html`, `frontend/src/vite-env.d.ts`), and shell screenshot (`docs/img/w0-shell.png`).
- Verified: `cd frontend && npm ci && npm run lint && npm run build` green (0 lint errors/warnings; `tsc -b && vite build` 57 modules, main chunk 161.56 kB + lazy `PlotlyChartInner` chunk 4,691.71 kB); `VITE_USE_MOCKS=1 npm run build` green (all 14 real mock fixtures emitted as lazy chunks only in mock build); live dev server verified against real `src/mocks/health.json` with 0 console/network errors and `docs/img/w0-shell.png` recaptured via T3 `preview_snapshot`.
- Measured: Sticky header computed `backgroundColor` = `rgba(255, 255, 255, 0.95)`, sidebar computed `width` = `232px`, `/api/health` resolved `OK · novacart-mock-20261203`, 5 KPI placeholders and 4 Plotly chart cards rendered at 1440×960 with `displayModeBar: false`.
- Deviations from brief / new deps: Added devDependencies `vite@^7`, `@types/node@^22`, `openapi-typescript`, `@types/plotly.js`, and `@types/react-plotly.js`. Captured `docs/img/w0-shell.png` via T3 `preview_snapshot` after `npx -y playwright screenshot` reported missing local Playwright browser executable.
- Open questions / follow-ups: Generate `frontend/src/api/types.ts` via `npm run gen:types` at the W0 gate and switch `Lens`/`Badge` in `src/App.tsx` to generated types.

### W0 gate — 2026-12-03 — orchestrator: PASSED
- Merged: PR #5 (L-CONTRACT), PR #4 (L-SCAFFOLD); `master` at 70ff14c, CI run 47213960705 green
- Verified on `master`: `ruff check` clean · `pytest -q`: 70 passed · `npm ci`, `npm run lint`, `npm run build` ok
- Generated `frontend/src/api/types.ts` (openapi-typescript 7.13.0, from the stub API); lint and build still ok
- Dispatched: L-TRAPTEST, L-STATS, L-FE-SHELL. L-DATA follows the L-TRAPTEST merge
