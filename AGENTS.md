# AGENTS.md — rules for every agent on StatLens BI

Claude Code reads this through `CLAUDE.md`; the Google agent (Antigravity) reads it directly and through `GEMINI.md`.
Keep it short: it is loaded into every turn of every agent and costs tokens each time.

## What we're building
StatLens BI: a statistical BI platform (DuckDB + FastAPI + React/Plotly) whose dashboards expose
statistical traps that traditional BI misses. Spec: `docs/DESIGN.md`. Do not read `Design Plan.pdf`;
the markdown is the canonical copy.

## Where state lives (read these first, in this order)
1. Your **brief** (the task the orchestrator sent you, usually `docs/workflow/briefs/<lane>.md`).
2. `docs/workflow/BOARD.md`: task ledger, file ownership, and status. **The repo is the memory;
   chat threads are disposable.**
3. `docs/contracts/API.md` and `docs/contracts/DATA_SPEC.md`: interfaces between lanes.
4. Your role card in `docs/workflow/roles/`.

## Hard rules
- **Stay in your lane.** Edit only the paths your lane owns in BOARD.md. If you need a change
  elsewhere (above all in `docs/contracts/**` or `backend/app/schemas.py`), add a *Contract Change
  Request* row to BOARD.md and stop or stub around it. Never change a contract silently.
- **One lane = one branch = one worktree.** Branch name `lane/<LANE-ID>-<slug>`. Never commit to `master`.
- **Tests are the definition of done.** Backend: `pytest -q` in `backend/`. Frontend: `npm run build`
  and `npm run lint` in `frontend/`. Statistical claims need a test that asserts the number.
- **Deterministic data.** Every random draw goes through a seeded `numpy.random.Generator`
  (`SEED = 20261203`). No unseeded randomness anywhere.
- **Every BI/Stat Lab response carries the SQL that produced it** (`sql: SqlTrace`, see API.md). It powers the SQL Inspector.
- **No new dependencies** without noting them in your handoff. Python: `uv add`. JS: `npm i`.
- When finished, run the **lane-handoff** playbook (`docs/workflow/playbooks/lane-handoff.md`).

## Conventions
- Python 3.12, `ruff` formatting, type hints on public functions, pure functions in `services/`
  (DataFrame/arrays in, dataclass/dict out; no FastAPI imports there).
- SQL lives in `sql/*.sql` or `services/bi_queries.py`, always parameterized (`?` placeholders), never f-strings with user input.
- TypeScript strict mode. API types come only from `frontend/src/api/types.ts` (generated from OpenAPI; don't hand-edit it).
- Plotly via `react-plotly.js`. Colors and spacing come from `frontend/src/theme.ts`.
- Commit style: `<lane-id>: <imperative summary>` (e.g. `L-STATS: add Welch t-test with bootstrap CI`).

## Commands
```bash
cd backend && uv sync && uv run pytest -q          # backend tests
cd backend && uv run python -m app.db.seed_novacart # build data/novacart.duckdb
cd backend && uv run uvicorn app.main:app --reload  # API on :8000
cd frontend && npm ci && npm run dev               # UI on :5173
cd frontend && npm run gen:types                   # regenerate API types from :8000/openapi.json
```
