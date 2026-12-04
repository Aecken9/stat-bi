# Brief: L-API — live FastAPI endpoints and the blindspot audit
**Wave:** W2 · **Provider/model:** Claude Sonnet · **Role card:** `roles/backend-engineer.md` · **Branch:** `lane/L-API-endpoints`

## Goal
Replace every fixture response in `backend/app/main.py` with real answers from NovaCart, so the frontend
can drop its mocks. Every response must still match its fixture's shape, and carry the SQL that produced it.

## You own (edit only these)
- `backend/app/main.py`, `backend/app/routers/**`
- `backend/app/services/blindspots.py`
- `backend/tests/test_api_*.py`; you may **add** fixtures to `backend/tests/conftest.py` (don't change existing ones)

## Inputs (read, don't edit)
`AGENTS.md` · `docs/contracts/API.md` (all of it, especially "Wave 2 pins") · `backend/app/schemas.py` ·
`frontend/src/mocks/*.json` (binding shapes) · `backend/app/services/bi_queries.py` (merged by L-BIQ: the only
place SQL lives) · `backend/app/services/{hypothesis,modeling,timeseries,distributions,interpret}.py` ·
`backend/app/db/database.py` · `docs/contracts/DATA_SPEC.md` (trap definitions).

## Deliverables
1. Routers (thin: validate, call services, return models) for every endpoint in API.md. One read-only
   connection per request via a dependency built on `db_session`. Every BI and Stat Lab response carries
   `sql: SqlTrace` from the `QueryResult.trace`s used.
2. Statistics come from the existing services: `compare_two_groups`, `wilson_ci`, `bh_fdr`,
   `eb_beta_binomial_shrink`, `kitagawa_decomposition`, `naive_vs_adjusted`, `analyze_timeseries`,
   `distributions.*`, `interpret.build_interpretation`. Don't reimplement them.
3. `services/blindspots.py`: pure rules (frames in, `Blindspot` dicts out) for all 7 kinds, each with
   `evidence` numbers and an `investigate` preset whose params follow API.md "Stat Lab vocabulary" (the
   fixture presets are the model). Each rule fires only when its condition holds on the filtered data.
4. Errors: `InsufficientDataError` ⇒ 422 `insufficient_data`; unknown vocabulary or other `ValueError` from
   services ⇒ 400 `bad_filter`; unknown dataset ⇒ 404 `dataset_not_found`; unknown routes and wrong methods
   keep FastAPI's `{detail}`. Never put stack traces or server paths in `message`.
5. `GET /api/health` returns a real `dataset_version` (e.g. derived from the seed and the DB build).
6. Tests (`test_api_*.py`) against a seeded DB: every endpoint with default filters; **key-by-key shape check
   of every response against its fixture** (API.md pin 1); traditional vs statistical lens; filters change
   numbers; every error code; every `sql` entry re-executes; and the NovaCart story with numbers: KPI
   conversion 2026-11 vs 2026-10 is `noise`; the channel overlay flags Simpson with rate effect > 0 and mix
   effect < 0; the top raw campaign is n ≈ 18 and 0 campaigns are significant after BH; Q3 mean AOV up and
   median down; promo naive effect > 0 and adjusted < 0; timeseries on mobile `checkout_latency_ms` finds
   a changepoint in 2026-08; all 7 blindspot kinds with default filters, and fewer with a filter that
   removes a trap's condition (show one).

## Definition of done
- [ ] `cd backend && uv run pytest -q` green, none skipped; `uv run ruff check .` and `uv run ruff format --check .` clean
- [ ] With `uv run uvicorn app.main:app` and `cd frontend && npm run dev` (no mocks), the dashboard and all 4 Stat Lab endpoints answer without errors (state what you checked)
- [ ] `/openapi.json` still generates; if it changed, say so in the handoff (the orchestrator regenerates `frontend/src/api/types.ts`)
- [ ] Handoff lists, for default filters, every KPI value + p-value, and every blindspot with its evidence

## Out of scope
- SQL outside `bi_queries.py` (ask L-BIQ's code; if it lacks something, add a CCR row in BOARD.md and stub around it with a clear TODO).
- Editing `schemas.py` or contracts: CCR. Uploads/profiling (`POST /api/datasets/upload` stays the stub until L-CSV in Wave 3).
- Frontend files.

## Hints
- The fixtures were built to match the real numbers' story, not the exact numbers. Don't tune the data.
- `ComparisonResult.as_api_result()` / `as_api_charts()` already produce the hypothesis shapes in pin 4.
- Blindspot thresholds: say in the handoff which ones you chose and why.
- Run the `stats-verifier` subagent over your blindspot rules before handoff.
