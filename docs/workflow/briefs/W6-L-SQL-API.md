# Brief: L-SQL-API — read-only SQL Workbench backend & security enforcement (DRAFT)
**Wave:** W6b · **Provider/model:** TBD · **Role card:** `docs/workflow/roles/backend-engineer.md` · **Branch:** `lane/L-SQL-API-workbench`

**Read `docs/workflow/briefs/W6-COMMON.md` first.** Its rules, definition of done, and environment notes apply in full.

## Goal
Implement the hardened, read-only SQL Workbench backend (`docs/DESIGN.md` §6.1, `docs/contracts/API.md` Wave 6 pin 4):
dataset schema introspection (`vw_*` views first, then base tables), read-only query execution with `limit` row caps
and a 10-second interrupt timeout, streaming CSV export up to 1,000,000 rows, and defense-in-depth SQL security
enforcement. **Requires a dedicated security review before merge.**

## You own (edit only these, plus shared-file additive rules in W6-COMMON)
- `backend/app/routers/sql_workbench.py`
- `backend/app/services/sql_guard.py` (may tighten/extend; keep all existing W6a tests green)
- new `backend/app/services/sql_workbench.py`
- new `backend/tests/test_sql_workbench.py` and `backend/tests/test_sql_security.py`
- `frontend/src/mocks/sql-*.json` (keep matching live shapes)
- additive `SqlTimeoutError` handler in `backend/app/main.py` (returning HTTP `408` with `code: "sql_timeout"`)

## Pins you fill (`docs/contracts/API.md` Wave 6 pins)
- **§4a** `GET /api/sql/schema/{dataset}`, `POST /api/sql/query`, `POST /api/sql/export` (plus existing `GET /api/datasets`
  for the Data picker).
- **§4b** Six-layer security model: read-only connection (`enable_external_access=False`, `allow_unsigned_extensions=False`,
  `lock_configuration=True`), single statement via `extract_statements`, allow-list (`SELECT`, `WITH`, `DESCRIBE`,
  `SHOW`, `EXPLAIN <SELECT>`, `PRAGMA table_info(...)` only), forbidden functions/extensions & replacement-scan rejection,
  row caps (`1,000` default / `10,000` max query; `1,000,000` max export) + `10 s` timeout, and `ErrorResponse` codes
  (`sql_forbidden` 400, `sql_syntax_error` 400 with `line`/`column`, `sql_timeout` 408).

## Deliverables
1. **Schema introspection (`GET /api/sql/schema/{dataset}`):**
   - Works for `novacart` and every registered CSV upload (`404 dataset_not_found` for unknown ids).
   - Lists governed `vw_*` views first (alphabetical), then base tables (alphabetical), each with exact `row_count` and
     columns `{ name, dtype, role, nullable }`. `total_rows` = sum of base table row counts.
2. **Hardened query execution (`POST /api/sql/query`):**
   - Validates `body.sql` via `services/sql_guard.validate_sql()` and checks `params` placeholder count (`400 bad_filter`
     on mismatch).
   - Opens an isolated read-only DuckDB connection via `database.get_conn(dataset, read_only=True)` with
     `allow_unsigned_extensions=False` and locks configuration (`SET lock_configuration=true` before running user SQL on
     a dedicated connection, or via DuckDB config dict — verify in DuckDB 2.0.1 that read-only + config works cleanly).
   - Enforces a **10-second timeout** using a `threading.Timer` calling `conn.interrupt()`; catches `duckdb.InterruptException`
     and raises `SqlTimeoutError` → HTTP `408 sql_timeout`.
   - Fetches `limit + 1` rows (`cursor.fetchmany(limit + 1)`): if `len > limit`, slices to `limit` and sets
     `truncated = True`.
   - Serializes every DuckDB cell cleanly to JSON (ISO-8601 dates/timestamps, `Decimal` → float, non-finite floats →
     `None`, `bytes` → UTF-8/hex string, `None` → `None`).
   - Maps DuckDB runtime/binder/parser errors to `400 sql_syntax_error` (with 1-based `line`/`column` parsed when
     available, sanitizing any server filesystem path!).
   - Returns `SqlQueryResponse` with `elapsed_ms` and `sql: [{ label: "SQL Workbench query", sql, params }]`.
3. **Streaming CSV export (`POST /api/sql/export`):**
   - Applies the exact same security guard, read-only connection, and 10-second timeout.
   - Streams UTF-8 CSV chunks (e.g. 5,000 rows per batch) up to **1,000,000** rows (`StreamingResponse`), setting
     `Content-Disposition: attachment; filename="<dataset>_<yyyymmdd-hhmm>.csv"`, `X-StatLens-Row-Count`, and
     `X-StatLens-Truncated` (`true`/`false`).
4. **Security test suite (`backend/tests/test_sql_security.py`):**
   - Tests every forbidden construct end-to-end against a live seeded DuckDB (not just `sql_guard`), including attempted
     filesystem exfiltration (`read_csv`, `read_parquet`, `read_text`, `FROM 'file.csv'`), HTTP/extension loads
     (`INSTALL`, `LOAD`, `httpfs`), secret/config probing (`duckdb_secrets`, `duckdb_databases`, `current_setting`,
     `PRAGMA database_list`), mutation (`INSERT`, `DROP`, `COPY`, `ATTACH`), multi-statement injection, parameter
     mismatch, and a real slow query (`range(10_000_000)` cross-join) hitting the timeout (`408 sql_timeout`, with a
     short configurable timeout fixture in tests so tests stay fast!).

## Definition of done (in addition to W6-COMMON)
- [ ] Live NovaCart schema test asserts all 9 `vw_*` views appear before the 5 base tables, `fact_sessions` has `59,000`
      rows, and `fact_orders` has `7,634` rows.
- [ ] Live query test asserts `SELECT * FROM vw_sessions` with `limit=50` returns exactly `50` rows and `truncated=True`,
      and parameterized query `WHERE channel = ?` with `params=["Paid Social"]` returns exact filtered rows.
- [ ] Live export test asserts valid CSV parseable by `csv.reader`, correct header row, and truncation cap behavior
      (tested with a small monkeypatched export cap, e.g. 25 rows).
- [ ] Live timeout test asserts HTTP `408` with `error.code == "sql_timeout"` (monkeypatching timeout to ~0.2 s).
- [ ] Security review passed with 0 blockers (verify no path leaks, no extension loads, no write side effects, no leaked
      DuckDB connections or timer threads).

## Open questions for the orchestrator
1. **Streaming headers (`X-StatLens-Row-Count`, `X-StatLens-Truncated`):** HTTP response headers must be sent before the
   first streamed body chunk. Should `/api/sql/export` buffer up to a memory cap (or compute rows before streaming) when
   result size is modest, or omit `X-StatLens-Row-Count` on true streaming responses and only guarantee
   `Content-Disposition`?
2. **`PRAGMA table_info` vs `DESIGN.md §6.1`:** `DESIGN.md §6.1` originally said "no PRAGMA", while the Wave 6 contract
   explicitly allows `PRAGMA table_info(<table>)` only (rejecting all other PRAGMAs). Confirm this allow-list is final
   for the security review.
3. **`EXPLAIN ANALYZE`:** `sql_guard.py` currently allows `EXPLAIN ANALYZE <read-only SELECT>` (and rejects `EXPLAIN`
   wrapping any non-SELECT). Confirm whether `EXPLAIN ANALYZE` should stay allowed (subject to the 10 s timeout) or be
   restricted to plain `EXPLAIN` only.
4. **DuckDB `memory_limit` & `threads`:** should `L-SQL-API` also set a conservative per-connection memory cap (e.g.
   `memory_limit: "512MB"`, `threads: 2`) on workbench connections to prevent OOM DoS from accidental cross-joins?
