# W5b: rules shared by all six lanes (read with your own brief)

W5b applies `docs/stats-audit.md` to the dashboard and the Stat Lab. Six lanes run in parallel: L-KPI, L-LAB-TESTS,
L-LAB-DRIVER, L-LAB-DIST, L-LAB-TS and L-LENS-CARDS. The contract is pinned (API.md "Wave 5 pins", merged in #22), the
inference toolkit lives in `backend/app/services/inference.py` (L-STATS-CORE), and the explanation layer is in
`frontend/src/components/explain/**` and `frontend/src/explain/**` (L-EXPLAIN, merged in #21).

## Hard rules
- **Never edit `backend/app/schemas.py` or `docs/contracts/**`.** Anything the pins leave open is your decision, made inside an
  open dict or an `*Additions` model's extra keys and written into your handoff. A change to a typed field needs a Contract
  Change Request row in BOARD.md (then stop or stub around it).
- **Use the toolkit**, don't re-implement it: `services/inference.py` for verdicts, TOST, Newcombe, clustered SEs, BCa,
  power, the bridge, E-values, medcouple, block bootstrap, Kitagawa CIs and hierarchical shrinkage. If something you need is
  missing or wrong there, add it in your own service module and flag it in the handoff. Don't edit `inference.py`.
- **Shared files take additive edits only, inside your own functions:** `backend/app/routers/statlab.py` (your module's
  handler), `backend/app/routers/charts.py` (your builders, per API.md §11), `backend/app/services/interpret.py` (your
  functions), `frontend/src/charts/lensBuilders.ts` (your builders), `frontend/src/components/StatLab/{vocabulary,format,types}.ts`,
  and `frontend/src/components/DashboardGrid.tsx`. The orchestrator resolves rebase conflicts.
- **Fixtures:** you may edit your own endpoints' main mock fixture and its `frontend/src/mocks/w5/` patch when you fill a
  field in. Keep `backend/tests/test_schemas.py` green; ask via CCR if a schema test must change.
- **Trap numbers stay** (user decision, stats-audit §9.3). The default-filter story numbers in DATA_SPEC must not change. No
  edits to `sql/01_schema.sql` or `backend/app/db/**`.
- **Plain language** (`frontend/src/explain/LANGUAGE.md`): use associational verbs unless the evidence supports more,
  show pp and % together, use 3 significant figures on cards and full precision in Statistical Details, wrap every technical
  term in `<Term>`, show verdicts with `<VerdictPill>` and evidence with `<EvidenceBadge>`, and use the semantic colours in
  `theme.ts`.
- **Verdict rule** (API.md pin 1): no meaningful change when the CI lies inside ±threshold (this wins even if the CI
  excludes 0), otherwise clear change when the CI excludes 0, otherwise inconclusive. Default thresholds (approved by the
  user): conversion 0.5 pp, per-day flows 5%, AOV $5.
- **Traditional stays the default view** (user decision). The Traditional view must keep working, untouched in spirit.
- Statistical changes need tests that assert numbers, and a `stats-verifier` run before handoff.

## Definition of done (every lane)
- [ ] `cd backend && uv run python -m pytest -q` and `uv run ruff check .` green (none skipped)
- [ ] `cd frontend && npm run lint && npm run build && VITE_USE_MOCKS=1 npm run build` green; `npm run test:e2e` green
- [ ] each stats-audit item your brief lists is done, or explained in the handoff
- [ ] `stats-verifier` (if you changed statistics), `cross-reviewer`, and `ui-qa` at 1440 and 1024 px (if you changed UI)
- [ ] before/after screenshots in the PR (`docs/img/w5-<lane>-*.png`)
- [ ] Handoff per `playbooks/lane-handoff.md`

## Environment (Windows)
- Start the API with `uv run python -m uvicorn app.main:app --port <your API port>`, never `uvicorn.exe`. If it fails with
  "An Application Control policy has blocked this file", retry: Smart App Control blocks compiled modules on first load.
- Each lane uses its own ports, set in its dispatch message. Ports 8000 and 5173 belong to the user. Run Vite with an
  **uncommitted** `frontend/vite.lane.config.ts` that extends `vite.config.ts` and proxies `/api` to your API port. For
  e2e, use an uncommitted playwright config override on your ports.
- Only one Playwright browser user at a time on this machine. Before `ui-qa` or `npm run test:e2e`, check that no other
  playwright or chromium run is active (`Get-CimInstance Win32_Process`). If one is, wait and retry.
- Afterwards, kill every uvicorn, vite or esbuild child you started (match your worktree path), and delete any
  `.playwright-mcp` folder. Files are CRLF: preserve line endings.
