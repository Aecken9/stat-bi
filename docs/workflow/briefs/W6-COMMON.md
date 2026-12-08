# W6b: rules shared by all five Wave 6 feature lanes (read with your own brief)

W6b builds the insight engine, core chart upgrades, Event Impact studio, and SQL Workbench (`docs/stats-audit.md` §6–§7,
`docs/DESIGN.md` §6.1). Five lanes run in parallel: `L-VIZ`, `L-INSIGHTS`, `L-DID`, `L-SQL-API`, and `L-SQL-UI`.
The contract is pinned in `docs/contracts/API.md` ("Wave 6 pins"), `backend/app/schemas.py`, `backend/app/services/sql_guard.py`,
`frontend/src/mocks/*.json`, and `frontend/src/api/types.ts` (merged in W6a `L-CONTRACT-W6`).

## Hard rules
- **Never edit `backend/app/schemas.py` or `docs/contracts/**`.** Any change to a typed contract field needs a
  Contract Change Request row in `docs/workflow/BOARD.md` (then stop or stub around it). Open-dict additions inside
  existing v1 chart payloads (`TrendDataAdditions`, `TrendLensAdditions`) may be built with `model_dump()`.
- **Use the shared toolkit:** call `backend/app/services/inference.py` for verdicts, TOST, Newcombe score CIs, clustered
  SEs, BCa bootstrap, power, Kitagawa CIs, and hierarchical shrinkage, and `backend/app/services/hypothesis.py::bh_fdr`
  for Benjamini–Hochberg FDR. Reuse `Verdict`, `EvidenceLevel`, `Interpretation`, `DollarImpact`, and `StatLabPreset`
  everywhere — never invent parallel verdict/badge models.
- **Deterministic data:** every random draw (bootstrap, permutation, Monte Carlo) uses `np.random.default_rng(20261203)`.
- **Parameterized SQL & SqlTrace everywhere:** every BI, Insights, Stat Lab, and SQL Workbench response returns
  `sql: SqlTrace` (`{label, sql, params}[]`). Every finding in Explore, What-changed, and Root Cause carries its own
  `sql: SqlTrace`, and every test logged in the session multiplicity budget carries its `sql` into the audit trail.
  All NovaCart queries read from `vw_*` semantic views (`sql/02_semantic_views.sql`), never base tables directly
  (except SQL Workbench user queries where users may inspect base tables read-only).
- **Shared helpers:** use `backend/app/services/comparison.py::resolve_comparison_window` for every period comparison
  (`mom` / `qoq` / `custom`) so all endpoints share identical bounds, labels, and 400/422 errors.
- **Shared files take additive edits only, inside your own functions/slots:**
  - Backend: `backend/app/routers/charts.py` (`L-VIZ` trend builder only), `backend/app/routers/kpis.py` (`L-VIZ`
    sparklines/comparison mode only), `backend/app/services/profiler.py` & `backend/app/routers/datasets.py` (`L-DID`
    `event_impact` options only), `backend/app/services/bi_queries.py` (`L-VIZ`, `L-INSIGHTS`, `L-DID`: additive
    parameterized helpers only), `backend/app/services/upload_queries.py` (`L-INSIGHTS`, `L-DID`: additive helpers),
    `backend/app/main.py` (`L-SQL-API`: `SqlTimeoutError` handler only; all W6 routers are already registered).
  - Frontend: `frontend/src/App.tsx` (`L-INSIGHTS`: Explore nav + What-changed brief slot; `L-SQL-UI`: workbench modal
    mount), `frontend/src/components/HeaderBar.tsx` (`L-VIZ`: sticky filter bar / comparison mode / undo chip;
    `L-INSIGHTS`: session budget pill; `L-SQL-UI`: SQL Workbench trigger button), `frontend/src/components/SqlDrawer.tsx`
    (`L-SQL-UI`: "Open in SQL Workbench" button only), `frontend/src/state/**` (`L-VIZ`: cross-filter undo stack;
    `L-INSIGHTS`: session-budget `sessionStorage` ledger; `L-DID`: `"event_impact"` in `urlSync.ts`),
    `frontend/src/components/StatLab/{StatLabWorkbench.tsx,vocabulary.ts,types.ts}` (`L-DID`: 5th tab).
  - The orchestrator resolves rebase conflicts on shared files.
- **Mock fixtures & `test_schemas.py` (pre-authorized):** when your lane replaces a W6 stub route with live computation,
  update your own endpoint's main fixture in `frontend/src/mocks/` if needed and **remove your own endpoint name(s) from
  `W6_STUB_ENDPOINTS` in `backend/tests/test_schemas.py`** (pre-authorized; no CCR needed). Do not edit any other lane's
  cases or break `test_mock_files_match_the_names_in_api_md`.
- **Trap numbers stay** (`docs/stats-audit.md` §9.3): default-filter story numbers in `docs/contracts/DATA_SPEC.md`
  (T1–T6) must not move. No edits to `sql/01_schema.sql` or `backend/app/db/seed_novacart.py`.
- **Plain language & semantic visuals** (`frontend/src/explain/LANGUAGE.md`, `frontend/src/theme.ts`): associational
  verbs below `randomized`, `<VerdictPill>` + `<EvidenceBadge>` + `<Term>` wrapping, 3 significant figures on cards,
  full precision in Statistical Details, colourblind-safe tokens from `theme.ts`, 13 px minimum text.
- **Traditional stays the default view.** Traditional BI must keep working cleanly alongside all W6 features.
- **No new dependencies** without noting them in your handoff (`L-SQL-UI` is pre-approved for CodeMirror 6 +
  `@codemirror/lang-sql`).

## Definition of done (every W6b lane)
- [ ] `cd backend && uv run python -m pytest -q` and `uv run ruff check .` green (0 failed, 0 skipped)
- [ ] `cd frontend && npm ci && npm run lint && npm run build && VITE_USE_MOCKS=1 npm run build` green
- [ ] `npm run test:e2e` green (on lane-specific ports)
- [ ] Statistical tests assert exact numbers against seeded NovaCart and/or synthetic known truths
- [ ] `stats-verifier` (all statistical lanes: `L-VIZ`, `L-INSIGHTS`, `L-DID`), `cross-reviewer`, `ui-qa` at 1440 and
      1024 px (all UI lanes), and **security review** (`L-SQL-API`) before merge
- [ ] Before/after screenshots in `docs/img/w6-<lane>-*.png` (all UI lanes)
- [ ] Handoff per `docs/workflow/playbooks/lane-handoff.md`

## Environment (Windows)
- Start FastAPI with `uv run python -m uvicorn app.main:app --port <lane API port>`, never `uvicorn.exe`. Retry once if
  Smart App Control blocks a newly loaded `.pyd`/DLL.
- Ports 8000 and 5173 belong to the user. Use the dedicated lane ports assigned at dispatch (e.g. API 8021–8025, Vite
  5191–5195) via an **uncommitted** `frontend/vite.lane.config.ts` and uncommitted Playwright override.
- Only one Playwright browser user at a time on this machine. Check `Get-CimInstance Win32_Process` before running
  Playwright.
- Kill every uvicorn, vite, or esbuild process you started (matching your port/worktree) before finishing, and delete
  any `.playwright-mcp` folder. Preserve CRLF line endings.
