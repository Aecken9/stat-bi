# W7a: rules shared by the four Wave 7 lanes (read with your own brief)

W7 is **proof and hardening** (`docs/DESIGN.md` §6.3, `docs/stats-audit.md` §7). Nothing new is added to the product
surface except the Methods validation page. Four lanes run in parallel: `L-VALIDATE`, `L-SQL-SANDBOX`, `L-STATS-FIX`,
`L-UI-A11Y`. W7b (README/methodology refresh with screenshots, release) follows once these merge.

## Hard rules
- **Contracts:** never edit `backend/app/schemas.py`, `docs/contracts/**` or `frontend/src/api/types.ts` unless your
  brief pre-authorizes a named, additive change. Anything else needs a Contract Change Request row in
  `docs/workflow/BOARD.md`; stop or stub around it.
- **Trap numbers stay** (`docs/contracts/DATA_SPEC.md` T1–T6). No edits to `sql/01_schema.sql` or
  `backend/app/db/seed_novacart.py`. If a fix moves a default-filter story number, stop and add a CCR.
- **Shared toolkit:** verdicts, TOST, Newcombe, clustered SEs, BCa, power and shrinkage come from
  `backend/app/services/inference.py`; BH-FDR from `services/hypothesis.py::bh_fdr`. Do not fork them.
- **Deterministic:** every random draw uses a seeded `numpy.random.Generator` (`SEED = 20261203`, or a documented
  derived seed for each simulation replicate).
- **SqlTrace on every BI/Stat Lab/Insights/Workbench response**, parameterized SQL only.
- **Shared files take additive edits only, inside your own slot:**
  - `frontend/src/App.tsx`: `L-VALIDATE` adds one `Methods` nav item + its view mount; `L-UI-A11Y` may make
    accessibility-only edits (landmarks, focus, labels) elsewhere in the file.
  - `.github/workflows/ci.yml`: `L-VALIDATE` adds a validation step/job only.
  - `frontend/e2e/**`: `L-VALIDATE` owns `methods.spec.ts`; `L-UI-A11Y` owns everything else there.
  - `backend/app/main.py`: `L-SQL-SANDBOX` only (its new exception handler).
  - The orchestrator resolves rebase conflicts on shared files.
- **Plain language & semantic visuals** (`frontend/src/explain/LANGUAGE.md`, `frontend/src/theme.ts`): 13 px minimum
  text, colourblind-safe tokens, `<Term>` wrapping for jargon.
- **Traditional stays the default view.**
- **No new dependencies** without noting them in your handoff (pre-approvals are listed in each brief).

## Definition of done (every W7a lane)
- [ ] `cd backend && uv run python -m pytest -q` (0 failed, 0 skipped), `uv run ruff check .`, `uv run ruff format --check .`
- [ ] `cd frontend && npm ci && npm run lint && npm run build && VITE_USE_MOCKS=1 npm run build`
- [ ] `npm run test:e2e` green on your lane ports
- [ ] Statistical claims asserted by a test with the number; `stats-verifier` run on any statistical change
- [ ] `cross-reviewer` before opening the PR; `ui-qa` at 1440 and 1024 px for UI changes, with
      `docs/img/w7-<lane>-*.png` screenshots
- [ ] Handoff per `docs/workflow/playbooks/lane-handoff.md` (PR against `master`, Handoff Log entry in BOARD.md)

## Environment (Windows)
- Start FastAPI with `uv run python -m uvicorn app.main:app --port <lane API port>`, never `uvicorn.exe`. Run pytest via
  `uv run python -m pytest`. Retry once if Smart App Control blocks a newly loaded `.pyd`/DLL (error 0xC0000142 or
  "An Application Control policy has blocked this file").
- Ports 8000 and 5173 belong to the user. Use your lane ports (in your brief) via an **uncommitted**
  `frontend/vite.lane.config.ts` and an uncommitted Playwright override.
- Only one Playwright browser user at a time on this machine; check `Get-CimInstance Win32_Process` before running it.
- Kill every uvicorn, vite or esbuild process you started (match your port/worktree path) before finishing, and delete
  any `.playwright-mcp` folder. Preserve existing line endings (the repo uses CRLF in the working tree).
