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
- **§4b** Two-layer security model:
  - **Primary control (already hardened in `app.db.database.READ_ONLY_CONFIG`):** `read_only=True`,
    `enable_external_access=False`, `autoload_known_extensions=False`, `autoinstall_known_extensions=False`,
    `memory_limit="1GB"`, `threads=2`, `max_temp_directory_size="128MB"`, `lock_configuration=True`. Mandatory on both
    NovaCart and uploads.
  - **Second layer (`services/sql_guard.py`):** single statement via `extract_statements`, allow-list (`SELECT`, `WITH`,
    `DESCRIBE`/`DESC`, `SHOW TABLES` / `SHOW <table>`, `EXPLAIN` / `EXPLAIN ANALYZE` of an allowed read-only query;
    **no `PRAGMA` statements**), `json_serialize_sql()` AST walk enforcing `allowed_tables` catalog membership and
    table-function allow-list (`range`, `generate_series`, `unnest`, `pragma_table_info`), row caps (`1,000` default /
    `10,000` max query; `1,000,000` max export) + `10 s` timeout, and `ErrorResponse` codes (`sql_forbidden` 400,
    `sql_syntax_error` 400 with `line`/`column`, `sql_timeout` 408).

## Deliverables
1. **Schema introspection (`GET /api/sql/schema/{dataset}`):**
   - Works for `novacart` and every registered CSV upload (`404 dataset_not_found` for unknown ids).
   - Lists governed `vw_*` views first (alphabetical), then base tables (alphabetical), each with exact `row_count` and
     columns `{ name, dtype, role, nullable }`. `total_rows` = sum of base table row counts.
2. **Hardened query execution (`POST /api/sql/query`):**
   - Opens the hardened read-only connection via `database.get_conn(dataset, read_only=True)` (which already enforces
     `READ_ONLY_CONFIG`), builds `allowed_tables` from the active dataset's `main` tables & views, validates `body.sql`
     via `services/sql_guard.validate_sql(body.sql, allowed_tables=allowed_tables)`, and checks `params` length via
     `sql_guard.count_placeholders(validated)` (`400 bad_filter` on mismatch).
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
   - Applies the exact same `allowed_tables` validation, hardened read-only connection, and 10-second timeout.
   - Streams UTF-8 CSV chunks (e.g. 5,000 rows per batch) up to **1,000,000** rows (`StreamingResponse`), setting
     `Content-Disposition: attachment; filename="<dataset>_<yyyymmdd-hhmm>.csv"`. `X-StatLens-Row-Count` and
     `X-StatLens-Truncated` are **optional** (may be sent on a small buffered fast path and omitted on true streaming).
4. **Security test suite (`backend/tests/test_sql_security.py`):**
   - Runs the **full bypass table** (all B1/B2/S10/N1 cases: quoted-ident & string-literal scans, nested subquery comma
     joins, `read_csv*`, `read_parquet*`, `parquet_kv_metadata`, `parquet_bloom_probe`, `read_json_objects_auto`,
     `iceberg_metadata`, `postgres_query`, `mysql_query`, `sqlite_query`, `st_read`, `load_aws_credentials`,
     `sql_auto_complete`, `UPDATE EXTENSIONS`, `PRAGMA`, `SHOW DATABASES`, `SET`/`INSTALL`/`LOAD`, `COPY`/`ATTACH`,
     multi-statement injection, parameter mismatch) **both** through `POST /api/sql/{query,export}` **and directly
     against the real hardened DuckDB connection** (verifying primary control independently!).
   - Tests a real slow query (`range(10_000_000)` cross-join) hitting the timeout (`408 sql_timeout`, with a short
     configurable timeout fixture in tests so tests stay fast!).

## Definition of done (in addition to W6-COMMON)
- [ ] Live NovaCart schema test asserts all 9 `vw_*` views appear before the 5 base tables, `fact_sessions` has `59,000`
      rows, and `fact_orders` has `7,634` rows.
- [ ] Live query test asserts `SELECT * FROM vw_sessions` with `limit=50` returns exactly `50` rows and `truncated=True`,
      and parameterized query `WHERE channel = ?` with `params=["Paid Social"]` returns exact filtered rows.
- [ ] Live export test asserts valid CSV parseable by `csv.reader`, correct header row, and truncation cap behavior
      (tested with a small monkeypatched export cap, e.g. 25 rows).
- [ ] Live timeout test asserts HTTP `408` with `error.code == "sql_timeout"` (monkeypatching timeout to ~0.2 s).
- [ ] Full bypass table verified against **both** the endpoint and the real hardened read-only DuckDB connection.
- [ ] Security review passed with 0 blockers (verify no path leaks, no extension loads, no write side effects, no leaked
      DuckDB connections or timer threads).

## Decisions (orchestrator, 2026-12-08)
1. **Streaming export headers:** true streaming is required; `X-StatLens-Row-Count` and `X-StatLens-Truncated` are
   **optional** (only emitted on a small buffered fast path; `Content-Disposition` is always sent).
2. **No `PRAGMA` statements:** `PRAGMA` statements are **rejected** (matching `DESIGN.md §6.1`); `DESCRIBE <table>` and
   `SELECT * FROM pragma_table_info('<table>')` cover table metadata.
3. **`EXPLAIN ANALYZE`:** allowed on read-only queries under the same mandatory row, memory, and 10 s timeout caps.
4. **Resource caps:** mandatory on `get_conn(read_only=True)` (`READ_ONLY_CONFIG`: `memory_limit="1GB"`, `threads=2`,
   `max_temp_directory_size="128MB"`, `lock_configuration=True`, already applied in `backend/app/db/database.py`).
