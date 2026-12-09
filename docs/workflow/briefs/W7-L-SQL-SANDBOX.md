# Brief: L-SQL-SANDBOX — run Workbench queries in a memory-capped worker process
**Wave:** W7a · **Provider/model:** Claude / Sonnet 5.5 · **Role card:** `docs/workflow/roles/backend-engineer.md` ·
**Branch:** `lane/L-SQL-SANDBOX-worker` · **Ports:** API 8022, Vite 5192 · Read `briefs/W7-COMMON.md` first.

## Goal
Close the residual risk recorded in CCR #20 / `docs/contracts/API.md` §4b: a short user query (nested `replace()` or
`||` chains) can build multi-GB values that DuckDB's `memory_limit` does not fully track and `conn.interrupt()` cannot
stop. Run each SQL Workbench query (run and CSV export) in a **separate worker process with an OS-level memory cap**,
killed on timeout or when it exceeds the cap, so the API process and the dashboards are never at risk.

## You own (edit only these)
- `backend/app/services/sql_workbench.py`, new `backend/app/services/sql_worker.py`, `backend/app/routers/sql_workbench.py`
- `backend/tests/test_sql_*.py`
- additive in `backend/app/main.py`: the handler for your new error
- **pre-authorized contract edits (additive only):** one new `ErrorCode` literal `"sql_resource_limit"` in
  `backend/app/schemas.py`; `docs/contracts/API.md` §4b (replace the "accepted residual risk" paragraph with the new
  execution model, keep the old text's history in one line) and the error-code table; regenerate
  `frontend/src/api/types.ts` (`npm run gen:types` against your lane API on 8022); one mock
  `frontend/src/mocks/sql-error-resource-limit.json` if API.md's mock list requires it

## Inputs (read, don't edit)
- `docs/contracts/API.md` Wave 6 pin 4b · `backend/app/services/sql_guard.py` (keep it as the first line of defence) ·
  `backend/app/db/database.py` (`READ_ONLY_CONFIG`) · BOARD.md CCR #20 and the L-SQL-API Handoff Log

## Deliverables
1. A worker pool (start with 1–2 warm workers; spawn, not fork) that opens the NovaCart DB **read-only** with
   `READ_ONLY_CONFIG`, plus access to uploaded CSV datasets the way the current workbench reaches them (check how
   uploads are stored and keep the same visibility rules).
2. **OS memory cap per worker:** Windows → Job Object with `JOB_OBJECT_LIMIT_PROCESS_MEMORY` (+ kill-on-job-close)
   via `ctypes` (no new dependency); POSIX → `resource.setrlimit(RLIMIT_AS)` in the child. Cap default 1.5 GB
   (configurable via env), above DuckDB's 1 GB `memory_limit`.
3. **Timeout = kill:** the parent enforces the existing timeout; on expiry it kills the worker and replaces it.
   Existing `sql_timeout` behaviour and messages stay.
4. A worker that dies from the cap or a MemoryError/DuckDB OOM returns **`sql_resource_limit`** (HTTP 422 or the
   status API.md assigns to similar errors — pick per the existing table and document it) with a plain message
   ("the query needed more memory than the workbench allows"). Replaces the generic error for real OOMs too.
5. CSV export streams from the worker with the same export cap and headers as today.
6. Tests: the 279-char nested-`replace` reproducer from CCR #20 now fails fast with `sql_resource_limit` while a
   concurrent dashboard request still succeeds; timeout kills and recovers; normal queries, params and export are
   unchanged; worker crash → pool recovers; all 198 guard tests still pass. Mark the heavy memory test so it is
   reliable on CI's Linux runner and on Windows.

## Definition of done
- [ ] Everything in W7-COMMON's DoD
- [ ] Latency overhead of a trivial query through the worker measured and reported (target < 50 ms warm)
- [ ] **Security review** by `cross-reviewer` focused on escape paths (worker inherits no write handles, no network,
      cap really enforced on both OSes, zombie/orphan workers on API shutdown)
- [ ] API.md §4b and CCR #20 note updated; Handoff names the residual risks that remain

## Out of scope
- Changing guard rules in `sql_guard.py` unless a test proves the worker change needs it (then note it). Frontend
  changes beyond the regenerated `types.ts` (L-UI-A11Y shows the new error via the existing error path).

## Hints
- `multiprocessing.get_context("spawn")`; assign the child to the Job Object right after start (there is a tiny
  window, acceptable; or create suspended via `subprocess` + `CREATE_SUSPENDED` if simple).
- Arrow/CSV between processes: send results in chunks over a pipe; respect the row cap before sending.
- Shut the pool down in the FastAPI lifespan so no orphan workers outlive the API (and tests).
