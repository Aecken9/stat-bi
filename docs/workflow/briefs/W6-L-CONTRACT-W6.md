# Brief: L-CONTRACT-W6 — pin the Wave 6 contract
**Wave:** W6a · **Provider/model:** Gemini / Neon (Antigravity) · **Role card:** `docs/workflow/roles/backend-engineer.md` · **Branch:** `lane/L-CONTRACT-W6-pins`

## Goal
Pin every Wave 6 API contract, Pydantic model, SQL Workbench security guard, stub route, mock fixture, generated
TypeScript type, and draft lane brief so the five W6b feature lanes (`L-VIZ`, `L-INSIGHTS`, `L-DID`, `L-SQL-API`,
`L-SQL-UI`) can run in parallel without editing `backend/app/schemas.py` or `docs/contracts/API.md`.

## Delivered
1. `docs/contracts/API.md`: added **"Wave 6 pins"** (§0–§5) covering cross-filtering onto global `Filters`, global
   comparison mode (`mom`/`qoq`/`custom`), KPI sparklines, trend metric picker / expected-range band / small multiples,
   channel economics (`POST /api/dashboard/channel-economics`), Explore scan (`POST /api/insights/explore`),
   What-changed brief (`POST /api/insights/what-changed`), automated root cause (`POST /api/insights/root-cause`),
   stateless session multiplicity budget (`POST /api/insights/session-budget`), Event Impact DiD studio
   (`POST /api/statlab/event-impact` + `StatLabOptionsResponse.event_impact`), and the SQL Workbench API + six-layer
   security model (`GET /api/sql/schema/{dataset}`, `POST /api/sql/query`, `POST /api/sql/export`). Updated the mock
   fixture list with all 9 new main fixtures.
2. `backend/app/schemas.py`: additive Wave 6 Pydantic models and optional fields only; kept all Wave 1–5 models intact.
   Widened `StatLabModule` (`+ "event_impact"`), `VerdictBasis` (`+ "rank"`, closing the W5b L-LAB-TESTS carry-over),
   `ErrorCode` (`+ "sql_forbidden"`, `"sql_syntax_error"`, `"sql_timeout"`), and added optional `line`/`column` on
   `ErrorDetail`.
3. `backend/app/services/sql_guard.py`: pure-function SQL security validator using DuckDB's `extract_statements` parser
   plus a comment-/literal-aware tokenizer enforcing single-statement read-only allow-list (`SELECT`, `WITH`, `DESCRIBE`,
   `SHOW`, `EXPLAIN <SELECT>`, `PRAGMA table_info(...)` only), forbidden functions/extensions, and replacement-scan
   blocking.
4. Stub routers registered in `backend/app/main.py`: `routers/channel_economics.py`, `routers/insights.py`,
   `routers/event_impact.py`, `routers/sql_workbench.py` (with `SqlGuardError` handler in `main.py`).
5. 9 main mock fixtures in `frontend/src/mocks/` grounded in seeded NovaCart numbers (`SEED = 20261203`), plus
   `frontend/src/api/types.ts` regenerated via `openapi-typescript` against the live API on port 8017.
6. `backend/tests/test_schemas.py`: round-trip, stub-route, OpenAPI, optional-default, numerical invariant, and
   comprehensive SQL guard allow/reject tests.
7. Draft W6 briefs (`W6-COMMON.md`, `W6-L-VIZ.md`, `W6-L-INSIGHTS.md`, `W6-L-DID.md`, `W6-L-SQL-API.md`,
   `W6-L-SQL-UI.md`, `W6-L-CONTRACT-W6.md`) and W6a/W6b updates in `docs/workflow/BOARD.md`.

## Out of scope
Implementing live W6 statistical engines, live SQL execution/streaming, or frontend W6 components; installing CodeMirror
(deferred to `L-SQL-UI`).
