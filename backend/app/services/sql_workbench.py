"""SQL Workbench execution in a memory-capped worker process (API.md Wave 6 pin 4 and 4b).

The caller validates the SQL with `services.sql_guard` against the catalog that `allowed_tables`
returns (read on the API's own read-only connection: `get_conn(..., read_only=True)` applies
`READ_ONLY_CONFIG`). This module then:

- introspects the dataset's `main` tables and views (`list_catalog`, `allowed_tables`);
- runs one query with a row cap (`run_query`) or streams it as CSV (`CsvExport`), each in a
  separate worker process (`services.sql_worker`) under an OS memory cap, never in the API process;
- bounds every request by a time budget enforced by the parent: when it runs out the worker is
  killed and replaced and the call raises `SqlTimeoutError`; a worker that dies (memory cap,
  DuckDB out-of-memory, crash) raises `SqlResourceError`;
- turns DuckDB errors into `SqlGuardError("sql_syntax_error", ...)` with a 1-based position and
  without any server filesystem path;
- serializes every cell to plain JSON (ISO-8601 dates, `Decimal` as float, non-finite floats as
  null, bytes as text); the worker does this, so no DuckDB object crosses the process boundary.

No FastAPI imports.
"""

from __future__ import annotations

import math
import os
import re
import threading
import time
import weakref
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import duckdb

from app.db.database import read_only_config
from app.services import sql_worker
from app.services.profiler import is_date_type, is_id_name, is_numeric_type
from app.services.sql_guard import SqlGuardError, error_position
from app.services.sql_worker import to_csv_value, to_json_value  # noqa: F401 - public re-exports

QUERY_TIMEOUT_S = 10.0  # DuckDB time per request (API.md Wave 6 pin 4b.5)
MAX_EXPORT_ROWS = 1_000_000
EXPORT_BATCH_ROWS = 5_000
# A result's cells are fetched in batches of at most this many, so a wide result never lands in
# Python memory all at once.
MAX_BATCH_CELLS = sql_worker.MAX_BATCH_CELLS
# The query endpoint stops adding rows once their JSON would pass this size (and reports
# `truncated`); Download CSV streams without it.
MAX_RESULT_BYTES = 32 * 1024 * 1024
# Workbench queries run one per worker process (`STATLENS_SQL_WORKERS`, default 4). A request waits
# at most `SLOT_WAIT_S` for a free worker, so waiting requests never pile up either.
SLOT_WAIT_S = 0.5
# Wall-clock cap on one streaming export, so a client that stops reading cannot hold a worker and
# a connection forever (the 10 s budget counts worker time only).
MAX_EXPORT_SECONDS = 600.0
# A streaming export whose client asks for no further batch for this long is closed, so stalled
# downloads cannot keep the workers (and so the whole workbench) busy until the wall-clock cap.
EXPORT_IDLE_SECONDS = 60.0
# Grace for a worker to acknowledge "close" before it is killed instead.
CLOSE_GRACE_S = 2.0
SMALL_WORKER_DUCKDB_MEMORY = "128MB"  # DuckDB's limit inside a small profile's 200 MB worker

ColumnRole = Literal["numeric", "date", "categorical", "boolean", "id"]
# A path inside quotes may hold spaces: redact up to the closing quote. Unquoted, a path runs to
# the end of the line or to a colon (Windows paths have none after the drive).
_QUOTED_PATH_RE = re.compile(r"([\"'])(?:[A-Za-z]:[\\/]|\\\\|/|file:)[^\"'\n]*\1")
_WINDOWS_PATH_RE = re.compile(r"(?:(?<![\w/])[A-Za-z]:|\\\\[^\\\s'\"]+)[\\/][^'\"\n:]*")
_POSIX_PATH_RE = re.compile(r"(?<![\w.:/])/[^\s/'\":]+(?:/[^'\"\n:/]*)+")
_FILE_URL_RE = re.compile(r"file:/+[^'\"\n]*", re.IGNORECASE)


class SqlTimeoutError(Exception):
    """A workbench query used up its time budget (API error code `sql_timeout`, HTTP 408)."""


class SqlResourceError(Exception):
    """A workbench query needed more memory than a worker may use (API error code
    `sql_resource_limit`, HTTP 422). The worker died or DuckDB ran out of memory; the API
    process and the dashboards were never at risk."""

    MESSAGE = (
        "The query needed more memory than the SQL Workbench allows. Aggregate, filter or add "
        "a LIMIT before sorting, joining or building large values."
    )

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.MESSAGE)


# --- Catalog ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class CatalogColumn:
    name: str
    dtype: str
    nullable: bool


@dataclass(frozen=True)
class CatalogObject:
    name: str
    kind: Literal["view", "table"]
    row_count: int
    columns: list[CatalogColumn]


_CATALOG_SQL = """
SELECT t.table_name, t.table_type, c.column_name, c.data_type, c.is_nullable
FROM information_schema.tables AS t
JOIN information_schema.columns AS c
  ON c.table_catalog = t.table_catalog
 AND c.table_schema = t.table_schema
 AND c.table_name = t.table_name
WHERE t.table_catalog = current_database() AND t.table_schema = 'main'
ORDER BY t.table_name, c.ordinal_position
"""


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def list_catalog(conn: duckdb.DuckDBPyConnection) -> list[CatalogObject]:
    """The dataset's `main` views (alphabetical), then its base tables, with exact row counts."""
    found: dict[str, tuple[str, list[CatalogColumn]]] = {}
    for table, table_type, column, dtype, nullable in conn.execute(_CATALOG_SQL).fetchall():
        kind = "view" if str(table_type).upper() == "VIEW" else "table"
        entry = found.setdefault(str(table), (kind, []))
        entry[1].append(CatalogColumn(str(column), str(dtype), str(nullable).upper() == "YES"))
    objects = []
    for name, (kind, columns) in found.items():
        row = conn.execute(f"SELECT COUNT(*) FROM main.{quote_ident(name)}").fetchone()
        objects.append(CatalogObject(name, kind, int(row[0]) if row else 0, columns))  # type: ignore[arg-type]
    return sorted(objects, key=lambda o: (o.kind != "view", o.name.lower()))


def allowed_tables(conn: duckdb.DuckDBPyConnection) -> frozenset[str]:
    """Lower-case names of the tables and views a workbench query on `conn` may read."""
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND table_schema = 'main'"
    ).fetchall()
    return frozenset(str(name).lower() for (name,) in rows)


def column_role(name: str, dtype: str) -> ColumnRole:
    """Schema-panel role from the column's name and DuckDB type (no data is read)."""
    upper = dtype.upper()
    if upper == "BOOLEAN":
        return "boolean"
    if is_date_type(upper):
        return "date"
    if is_id_name(name) and (is_numeric_type(upper) or upper in ("VARCHAR", "UUID")):
        return "id"
    if is_numeric_type(upper):
        return "numeric"
    return "categorical"


# --- Errors ------------------------------------------------------------------------------------


def sanitize_message(text: str) -> str:
    """Drop server filesystem paths from a DuckDB message."""
    text = _QUOTED_PATH_RE.sub(r"\1<path>\1", text)
    text = _FILE_URL_RE.sub("<path>", text)
    text = _WINDOWS_PATH_RE.sub("<path>", text)
    return _POSIX_PATH_RE.sub("<path>", text)


def query_error(exc: Exception, original_sql: str) -> SqlGuardError:
    """A DuckDB parser, binder, catalog or runtime error as `sql_syntax_error`."""
    kind = "io" if isinstance(exc, duckdb.IOException | duckdb.PermissionException) else "error"
    return _error_from(kind, str(exc), original_sql)


def _error_from(kind: str, text: str, original_sql: str) -> SqlGuardError:
    line, column = error_position(text, original_sql)
    if kind == "io":
        # These name server files and directories; the workbench has no file access to report.
        message = "The query needed file or disk access, which the SQL Workbench does not allow."
    else:
        message = text.split("\n\nLINE ")[0].split("\nLINE ")[0].strip() or "Query failed."
        message = sanitize_message(message)[:2000]
    return SqlGuardError("sql_syntax_error", message, line=line, column=column)


# --- Worker pool ----------------------------------------------------------------------------------


def get_pool() -> sql_worker.WorkerPool:
    """The process-wide worker pool (created on first use)."""
    config = read_only_config()
    if sql_worker.small_profile():
        # Below the worker's own cap, so DuckDB refuses cleanly before the kernel has to.
        config["memory_limit"] = SMALL_WORKER_DUCKDB_MEMORY
    return sql_worker.configured_pool(config)


def warm_pool() -> None:
    """Allow a pool and start the warm worker(s) in the background (FastAPI startup)."""
    sql_worker.reopen_pool()
    get_pool().warm()


def shutdown_pool() -> None:
    """Kill every worker (FastAPI shutdown, interpreter exit)."""
    sql_worker.shutdown_pool()


def query_timeout_s() -> float:
    """The time budget per request: `STATLENS_SQL_TIMEOUT_S` if it is a positive number, else
    `QUERY_TIMEOUT_S`."""
    try:
        seconds = float(os.environ.get("STATLENS_SQL_TIMEOUT_S", ""))
    except ValueError:
        return QUERY_TIMEOUT_S
    return seconds if math.isfinite(seconds) and seconds > 0 else QUERY_TIMEOUT_S


class _Budget:
    """Worker time left for one request; each round trip draws from it."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.remaining = seconds

    def timeout(self) -> SqlTimeoutError:
        return SqlTimeoutError(
            f"The query ran for more than {self.seconds:g} seconds and was stopped. "
            "Filter or aggregate earlier, or add a LIMIT."
        )


def _lease(wait_s: float) -> sql_worker.Lease:
    try:
        return get_pool().lease(wait_s)
    except sql_worker.PoolBusy:
        raise SqlTimeoutError(
            "Too many SQL Workbench queries are running; try again in a few seconds."
        ) from None
    except sql_worker.SpawnTimeout:
        raise SqlTimeoutError(
            "The SQL Workbench is busy starting a worker; try again in a few seconds."
        ) from None
    except sql_worker.SandboxUnavailable as exc:
        raise RuntimeError(f"The SQL Workbench sandbox is unavailable: {exc}") from exc


def _round_trip(
    lease: sql_worker.Lease, budget: _Budget, message: Mapping[str, Any], original_sql: str
) -> dict[str, Any]:
    """One request to the leased worker, charged to `budget`; worker failures become API errors."""
    if budget.remaining <= 0:
        lease.worker.kill()
        raise budget.timeout()
    started = time.perf_counter()
    try:
        reply = lease.worker.request(message, budget.remaining)
    except sql_worker.WorkerTimeout:
        raise budget.timeout() from None
    except sql_worker.WorkerKilled:
        raise SqlTimeoutError("The query was stopped.") from None
    except sql_worker.WorkerDied:
        raise SqlResourceError() from None  # the OS memory cap (or a crash) ended the worker
    except sql_worker.WorkerProtocolError as exc:
        raise RuntimeError("The SQL Workbench worker sent an invalid reply.") from exc
    finally:
        budget.remaining -= time.perf_counter() - started
    error = reply.get("err")
    if error is None:
        return reply
    if error in ("memory", "memory_fatal"):
        # Even a cleanly refused allocation leaves much of the cap mapped: start a fresh worker.
        lease.worker.kill()
        raise SqlResourceError()
    if error == "duckdb":
        raise _error_from(str(reply.get("kind")), str(reply.get("message", "")), original_sql)
    if error == "value":  # a value Python cannot hold, e.g. year 10000
        raise SqlGuardError(
            "sql_syntax_error",
            "A result value could not be converted: "
            f"{sanitize_message(str(reply.get('message')))[:500]}. "
            "Cast it to VARCHAR in the query.",
        )
    lease.worker.kill()
    raise RuntimeError("The SQL Workbench worker failed unexpectedly.")


# --- Execution ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class ResultColumn:
    name: str
    dtype: str
    role: ColumnRole


@dataclass(frozen=True)
class QueryResult:
    columns: list[ResultColumn]
    rows: list[list[Any]]
    truncated: bool
    elapsed_ms: float


def _result_columns(raw: Sequence[Sequence[str]]) -> list[ResultColumn]:
    return [ResultColumn(str(n), str(t), column_role(str(n), str(t))) for n, t in raw]


def run_query(
    db_path: str,
    sql: str,
    params: Sequence[Any],
    limit: int,
    *,
    original_sql: str | None = None,
    timeout_s: float | None = None,
) -> QueryResult:
    """Run a validated query in a worker; at most `limit` rows come back (`limit + 1` fetched)."""
    seconds = query_timeout_s() if timeout_s is None else timeout_s
    original = sql if original_sql is None else original_sql
    started = time.perf_counter()
    lease = _lease(SLOT_WAIT_S)
    try:
        reply = _round_trip(
            lease,
            _Budget(seconds),
            {
                "op": "query",
                "db": db_path,
                "sql": sql,
                "params": list(params),
                "limit": limit,
                "max_result_bytes": MAX_RESULT_BYTES,
            },
            original,
        )
    except Exception:
        lease.release()  # a clean error leaves the worker healthy; a dead one is replaced
        raise
    except BaseException:
        lease.release(discard=True)  # interrupted mid-conversation: never reuse
        raise
    rows, columns = reply.get("rows"), reply.get("columns")
    if not (isinstance(rows, list) and isinstance(columns, list) and len(rows) <= limit):
        lease.release(discard=True)  # a worker that sends nonsense is not trusted again
        raise RuntimeError("The SQL Workbench worker sent an invalid result.")
    lease.release()
    return QueryResult(
        _result_columns(columns),
        rows,
        bool(reply.get("truncated")),
        (time.perf_counter() - started) * 1000,
    )


def _finish_export(
    lease: sql_worker.Lease, watchdog: threading.Timer, idle: list[threading.Timer]
) -> None:
    """Give the worker back (after closing its export) or kill it; runs exactly once."""
    watchdog.cancel()
    for timer in list(idle):
        timer.cancel()
    clean = lease.io_lock.acquire(timeout=0.05)  # a fetch still running holds the lock
    try:
        if clean and lease.worker.alive:
            try:
                lease.worker.request({"op": "export_close"}, CLOSE_GRACE_S)
            except sql_worker.WorkerError:
                clean = False
        lease.release(discard=not clean)
    finally:
        if clean:
            lease.io_lock.release()


def _expire(ref: weakref.ReferenceType[CsvExport]) -> None:
    """Watchdog: close an export that outlived `MAX_EXPORT_SECONDS` or sat idle longer than
    `EXPORT_IDLE_SECONDS` (a client that stopped reading fetches no batch, so `_next_batch`
    never sees a deadline)."""
    export = ref()
    if export is not None:
        export.close()


class CsvExport:
    """A query streamed as UTF-8 CSV from a worker, at most `max_rows` rows.

    The constructor runs the query and fetches the first batch, so syntax errors and early
    timeouts surface before any byte is sent. `done` is then True when the whole export is
    already in memory (the buffered fast path). Iterate to get the CSV text in chunks. Only one
    batch is held at a time: the worker sends a batch when asked, never ahead of the client.

    The export owns a worker and gives it back exactly once: when iteration ends or fails, on
    `close()`, after `EXPORT_IDLE_SECONDS` with no batch requested or `MAX_EXPORT_SECONDS` in all
    (watchdog timers), or, for an export whose stream never started (a client that left during the
    prefetch), when the export is garbage-collected. A worker that still has a fetch running when
    the export is closed is killed and replaced.
    """

    def __init__(
        self,
        db_path: str,
        sql: str,
        params: Sequence[Any],
        *,
        max_rows: int | None = None,
        original_sql: str | None = None,
        timeout_s: float | None = None,
    ) -> None:
        self._sql = sql if original_sql is None else original_sql
        self.max_rows = MAX_EXPORT_ROWS if max_rows is None else max_rows
        seconds = query_timeout_s() if timeout_s is None else timeout_s
        self._started = time.monotonic()
        self._lease = _lease(SLOT_WAIT_S)
        self._budget = _Budget(seconds)
        watchdog = threading.Timer(MAX_EXPORT_SECONDS, _expire, args=(weakref.ref(self),))
        watchdog.daemon = True
        self._idle: list[threading.Timer] = []  # the armed idle timer, if any
        self._finalizer = weakref.finalize(self, _finish_export, self._lease, watchdog, self._idle)
        self.row_count = 0
        self.truncated = False
        self.done = False
        self.columns: list[ResultColumn] = []
        try:
            watchdog.start()  # only once the worker is held, so the finish covers it
            with self._lease.io_lock:
                self._check_deadline()
                opened = _round_trip(
                    self._lease,
                    self._budget,
                    {
                        "op": "export_open",
                        "db": db_path,
                        "sql": sql,
                        "params": list(params),
                        "max_rows": self.max_rows,
                        "batch_rows": EXPORT_BATCH_ROWS,
                    },
                    self._sql,
                )
            self.columns = _result_columns(opened["columns"])
            self._first = self._next_batch()
        except BaseException:
            self.close()
            raise

    def _check_deadline(self) -> None:
        if self.closed or time.monotonic() - self._started > MAX_EXPORT_SECONDS:
            raise SqlTimeoutError(
                f"The export ran for more than {MAX_EXPORT_SECONDS:g} seconds and was stopped."
            )

    def _disarm_idle(self) -> None:
        while self._idle:
            self._idle.pop().cancel()

    def _arm_idle(self) -> None:
        """Count down from the batch just handed over until the next one is asked for."""
        self._disarm_idle()
        if self.closed:
            return
        timer = threading.Timer(EXPORT_IDLE_SECONDS, _expire, args=(weakref.ref(self),))
        timer.daemon = True
        self._idle.append(timer)
        timer.start()

    def _next_batch(self) -> str:
        self._disarm_idle()  # fetching is bounded by the time budget, not the idle clock
        with self._lease.io_lock:
            self._check_deadline()
            reply = _round_trip(self._lease, self._budget, {"op": "export_next"}, self._sql)
        self.row_count += int(reply["rows"])
        self.truncated = bool(reply["truncated"])
        self.done = bool(reply["done"])
        self._arm_idle()
        return str(reply["text"])

    def __iter__(self) -> Iterator[str]:
        try:
            yield self._first
            self._first = ""
            while not self.done:
                text = self._next_batch()
                if text:
                    yield text
        finally:
            self.close()

    @property
    def closed(self) -> bool:
        return not self._finalizer.alive

    def close(self) -> None:
        """Give the worker back (idempotent, thread-safe).

        A fetch running in another thread (a stream whose client left) cannot be waited for, so
        its worker is killed; that fetch then raises `SqlTimeoutError`.
        """
        if self.closed:
            return
        self._lease.worker.kill() if self._fetching() else None
        self._finalizer()

    def _fetching(self) -> bool:
        if self._lease.io_lock.acquire(blocking=False):
            self._lease.io_lock.release()
            return False
        return True
