"""SQL Workbench execution on a hardened read-only DuckDB connection (API.md Wave 6 pin 4).

Pure service: the caller opens the connection (`app.db.database.get_conn(..., read_only=True)`,
which applies `READ_ONLY_CONFIG`, the primary control) and validates the SQL with
`services.sql_guard` against the catalog that `allowed_tables` returns. This module then:

- introspects the dataset's `main` tables and views (`list_catalog`, `allowed_tables`);
- runs one query with a row cap (`run_query`) or streams it as CSV (`CsvExport`);
- bounds every DuckDB call by a shared time budget: a watchdog `threading.Timer` calls
  `conn.interrupt()` when the budget runs out, and the call raises `SqlTimeoutError`;
- turns DuckDB errors into `SqlGuardError("sql_syntax_error", ...)` with a 1-based position and
  without any server filesystem path;
- serializes every cell to plain JSON (ISO-8601 dates, `Decimal` as float, non-finite floats as
  null, bytes as text).

No FastAPI imports.
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import math
import re
import threading
import time
import uuid
import weakref
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from decimal import Decimal
from typing import Any, Literal, TypeVar

import duckdb

from app.services.profiler import is_date_type, is_id_name, is_numeric_type
from app.services.sql_guard import SqlGuardError, error_position

QUERY_TIMEOUT_S = 10.0  # DuckDB time per request (API.md Wave 6 pin 4b.5)
MAX_EXPORT_ROWS = 1_000_000
EXPORT_BATCH_ROWS = 5_000
# A result's cells are fetched in batches of at most this many, so a wide result never lands in
# Python memory all at once.
MAX_BATCH_CELLS = 20_000
# The query endpoint stops adding rows once their JSON would pass this size (and reports
# `truncated`); Download CSV streams without it.
MAX_RESULT_BYTES = 32 * 1024 * 1024
# Workbench queries running at once; DuckDB runs them on the shared 2-thread instance, so a
# burst of slow queries cannot also take every server worker thread from the dashboards. A
# request waits at most `SLOT_WAIT_S` for a slot, so waiting requests never pile up either.
MAX_CONCURRENT_QUERIES = 4
SLOT_WAIT_S = 0.5
# Wall-clock cap on one streaming export, so a client that stops reading cannot hold a slot and
# a connection forever (the 10 s budget counts DuckDB time only).
MAX_EXPORT_SECONDS = 600.0

ColumnRole = Literal["numeric", "date", "categorical", "boolean", "id"]
T = TypeVar("T")

_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_QUERIES)
# A path inside quotes may hold spaces: redact up to the closing quote. Unquoted, a path runs to
# the end of the line or to a colon (Windows paths have none after the drive).
_QUOTED_PATH_RE = re.compile(r"([\"'])(?:[A-Za-z]:[\\/]|\\\\|/|file:)[^\"'\n]*\1")
_WINDOWS_PATH_RE = re.compile(r"(?:(?<![\w/])[A-Za-z]:|\\\\[^\\\s'\"]+)[\\/][^'\"\n:]*")
_POSIX_PATH_RE = re.compile(r"(?<![\w.:/])/[^\s/'\":]+(?:/[^'\"\n:/]*)+")
_FILE_URL_RE = re.compile(r"file:/+[^'\"\n]*", re.IGNORECASE)


class SqlTimeoutError(Exception):
    """A workbench query used up its time budget (API error code `sql_timeout`, HTTP 408)."""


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


# --- Values ------------------------------------------------------------------------------------


def to_json_value(value: Any) -> Any:
    """A DuckDB cell as plain JSON (API.md Wave 6 pin 4a)."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Decimal):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, datetime | date | dt_time):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, bytes | bytearray | memoryview):
        raw = bytes(value)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return "\\x" + raw.hex()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, list | tuple):
        return [to_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): to_json_value(item) for key, item in value.items()}
    return str(value)


def to_csv_value(value: Any) -> str:
    """A DuckDB cell as CSV text: NULL is empty, numbers keep full precision."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | Decimal | str):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return repr(value)
    if isinstance(value, list | tuple | dict):
        return json.dumps(to_json_value(value), ensure_ascii=False)
    return str(to_json_value(value))


def _approx_size(value: Any) -> int:
    if isinstance(value, str):
        return len(value) + 2
    if isinstance(value, list):
        return 2 + sum(_approx_size(item) + 1 for item in value)
    if isinstance(value, dict):
        return 2 + sum(len(key) + 4 + _approx_size(item) for key, item in value.items())
    return 8


# --- Errors ------------------------------------------------------------------------------------


def sanitize_message(text: str) -> str:
    """Drop server filesystem paths from a DuckDB message."""
    text = _QUOTED_PATH_RE.sub(r"\1<path>\1", text)
    text = _FILE_URL_RE.sub("<path>", text)
    text = _WINDOWS_PATH_RE.sub("<path>", text)
    return _POSIX_PATH_RE.sub("<path>", text)


def query_error(exc: Exception, original_sql: str) -> SqlGuardError:
    """A DuckDB parser, binder, catalog or runtime error as `sql_syntax_error`."""
    text = str(exc)
    line, column = error_position(text, original_sql)
    if isinstance(exc, duckdb.OutOfMemoryException):
        message = (
            "The query needed more than the SQL Workbench's memory limit (1 GB). Aggregate, "
            "filter or add a LIMIT before sorting or joining large tables."
        )
    elif isinstance(exc, duckdb.IOException | duckdb.PermissionException):
        # These name server files and directories; the workbench has no file access to report.
        message = "The query needed file or disk access, which the SQL Workbench does not allow."
    else:
        message = text.split("\n\nLINE ")[0].split("\nLINE ")[0].strip() or "Query failed."
        message = sanitize_message(message)[:2000]
    return SqlGuardError("sql_syntax_error", message, line=line, column=column)


# --- Time budget -------------------------------------------------------------------------------


class QueryBudget:
    """DuckDB time left for one request; every call on the connection draws from it.

    Each call runs under a watchdog timer that calls `conn.interrupt()` when the budget is
    spent; the timer is cancelled and joined before the call returns, so no timer thread
    outlives it and an interrupt never reaches a later call. Time the caller spends between
    calls (formatting CSV, a slow client) is not charged.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, seconds: float) -> None:
        self._conn = conn
        self.seconds = seconds
        self.remaining = seconds
        self.timed_out = False

    def timeout(self) -> SqlTimeoutError:
        self.timed_out = True
        return SqlTimeoutError(
            f"The query ran for more than {self.seconds:g} seconds and was stopped. "
            "Filter or aggregate earlier, or add a LIMIT."
        )

    def call(self, fn: Callable[..., T], *args: Any) -> T:
        if self.remaining <= 0:
            raise self.timeout()
        lock = threading.Lock()
        state = {"active": True, "fired": False}

        def fire() -> None:
            with lock:
                if state["active"]:
                    state["fired"] = True
                    self._conn.interrupt()

        timer = threading.Timer(self.remaining, fire)
        timer.daemon = True
        started = time.perf_counter()
        timer.start()
        try:
            return fn(*args)
        except duckdb.InterruptException as exc:
            raise self.timeout() from exc
        except duckdb.Error as exc:
            if state["fired"]:
                raise self.timeout() from exc
            raise
        finally:
            with lock:
                state["active"] = False
            timer.cancel()
            timer.join()
            self.remaining -= time.perf_counter() - started


def acquire_slot(timeout_s: float = SLOT_WAIT_S) -> None:
    """Wait for a free workbench slot, at most `timeout_s`; else `SqlTimeoutError`."""
    if not _SLOTS.acquire(timeout=max(timeout_s, 0.0)):
        raise SqlTimeoutError(
            "Too many SQL Workbench queries are running; try again in a few seconds."
        )


def release_slot() -> None:
    _SLOTS.release()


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


def _columns(conn: duckdb.DuckDBPyConnection) -> list[ResultColumn]:
    description = conn.description or []
    return [
        ResultColumn(str(d[0]), str(d[1]), column_role(str(d[0]), str(d[1]))) for d in description
    ]


def _batch_rows(n_columns: int, cap: int) -> int:
    return max(1, min(cap, MAX_BATCH_CELLS // max(n_columns, 1)))


def _fetch(budget: QueryBudget, conn: duckdb.DuckDBPyConnection, n: int, sql: str) -> list[Any]:
    try:
        return budget.call(conn.fetchmany, n)
    except duckdb.Error as exc:
        raise query_error(exc, sql) from exc
    except (ValueError, OverflowError) as exc:  # a value Python cannot hold, e.g. year 10000
        raise SqlGuardError(
            "sql_syntax_error",
            f"A result value could not be converted: {sanitize_message(str(exc))[:500]}. "
            "Cast it to VARCHAR in the query.",
        ) from exc


def _execute(
    budget: QueryBudget,
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    params: Sequence[Any],
    original_sql: str,
) -> None:
    try:
        budget.call(conn.execute, sql, list(params))
    except duckdb.Error as exc:
        raise query_error(exc, original_sql) from exc


def run_query(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    params: Sequence[Any],
    limit: int,
    *,
    original_sql: str | None = None,
    timeout_s: float | None = None,
) -> QueryResult:
    """Run a validated query and return at most `limit` rows (fetching `limit + 1`)."""
    seconds = QUERY_TIMEOUT_S if timeout_s is None else timeout_s
    original = sql if original_sql is None else original_sql
    started = time.perf_counter()
    acquire_slot(SLOT_WAIT_S)
    try:
        budget = QueryBudget(conn, seconds)
        _execute(budget, conn, sql, params, original)
        columns = _columns(conn)
        rows: list[list[Any]] = []
        size = 0
        truncated = False
        batch = _batch_rows(len(columns), limit + 1)
        while len(rows) <= limit:
            fetched = _fetch(budget, conn, min(batch, limit + 1 - len(rows)), original)
            for raw in fetched:
                row = [to_json_value(v) for v in raw]
                size += _approx_size(row)
                if size > MAX_RESULT_BYTES and rows:
                    truncated = True
                    break
                rows.append(row)
            if truncated or len(fetched) < batch:
                break
        if len(rows) > limit:
            rows = rows[:limit]
            truncated = True
    finally:
        release_slot()
    return QueryResult(columns, rows, truncated, (time.perf_counter() - started) * 1000)


def _release(conn: duckdb.DuckDBPyConnection, slot: list[bool], watchdog: threading.Timer) -> None:
    watchdog.cancel()
    if watchdog is not threading.current_thread() and watchdog.is_alive():
        watchdog.join()
    if slot[0]:
        slot[0] = False
        release_slot()
    conn.close()


def _expire(ref: weakref.ReferenceType[CsvExport]) -> None:
    """Watchdog: close an export that outlived `MAX_EXPORT_SECONDS`, even one whose client
    stopped reading (then no batch is fetched, so `_next_batch` never sees the deadline)."""
    export = ref()
    if export is not None:
        export.close()


class CsvExport:
    """A query streamed as UTF-8 CSV, at most `max_rows` rows.

    The constructor runs the query and fetches the first batch, so syntax errors and early
    timeouts surface before any byte is sent. `done` is then True when the whole export is
    already in memory (the buffered fast path). Iterate to get the CSV text in chunks.

    The export owns the connection and a workbench slot and gives both back exactly once: when
    iteration ends or fails, on `close()`, after `MAX_EXPORT_SECONDS` (a watchdog timer), or,
    for an export whose stream never started (a client that left during the prefetch), when
    the export is garbage-collected.
    """

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        sql: str,
        params: Sequence[Any],
        *,
        max_rows: int | None = None,
        original_sql: str | None = None,
        timeout_s: float | None = None,
    ) -> None:
        self._conn = conn
        self._sql = sql if original_sql is None else original_sql
        self.max_rows = MAX_EXPORT_ROWS if max_rows is None else max_rows
        seconds = QUERY_TIMEOUT_S if timeout_s is None else timeout_s
        self._slot = [False]
        # A fetch and a close never overlap: closing a connection inside `fetchmany` is unsafe.
        self._lock = threading.RLock()
        watchdog = threading.Timer(MAX_EXPORT_SECONDS, _expire, args=(weakref.ref(self),))
        watchdog.daemon = True
        self._finalizer = weakref.finalize(self, _release, conn, self._slot, watchdog)
        self._started = time.monotonic()
        try:
            acquire_slot(SLOT_WAIT_S)
            self._slot[0] = True
            watchdog.start()  # only once the slot is held, so the release covers it
            self._budget = QueryBudget(conn, seconds)
            with self._lock:
                self._check_deadline()
                _execute(self._budget, conn, sql, params, self._sql)
                self.columns = _columns(conn)
            self._batch = _batch_rows(len(self.columns), EXPORT_BATCH_ROWS)
            self.row_count = 0
            self.truncated = False
            self.done = False
            self._first = self._next_batch()
        except BaseException:
            self.close()
            raise

    def _next_batch(self) -> list[Any]:
        with self._lock:
            return self._next_batch_locked()

    def _check_deadline(self) -> None:
        if self.closed or time.monotonic() - self._started > MAX_EXPORT_SECONDS:
            raise SqlTimeoutError(
                f"The export ran for more than {MAX_EXPORT_SECONDS:g} seconds and was stopped."
            )

    def _next_batch_locked(self) -> list[Any]:
        self._check_deadline()
        want = min(self._batch, self.max_rows + 1 - self.row_count)
        rows = _fetch(self._budget, self._conn, want, self._sql) if want > 0 else []
        if self.row_count + len(rows) > self.max_rows:
            rows = rows[: self.max_rows - self.row_count]
            self.truncated = True
            self.done = True
        elif len(rows) < want:
            self.done = True
        self.row_count += len(rows)
        return rows

    @staticmethod
    def _format(rows: list[Any], header: list[str] | None = None) -> str:
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")
        if header is not None:
            writer.writerow(header)
        writer.writerows([to_csv_value(v) for v in row] for row in rows)
        return buffer.getvalue()

    def __iter__(self) -> Iterator[str]:
        try:
            yield self._format(self._first, [c.name for c in self.columns])
            self._first = []
            while not self.done:
                rows = self._next_batch()
                if rows:
                    yield self._format(rows)
        finally:
            self.close()

    @property
    def closed(self) -> bool:
        return not self._finalizer.alive

    def close(self) -> None:
        """Release the slot and close the connection (idempotent, thread-safe).

        A fetch running in another thread (a stream whose client left) is interrupted first,
        and the connection is closed only once it has let go of the export's lock.
        """
        if self.closed:
            return
        with contextlib.suppress(duckdb.Error):
            self._conn.interrupt()
        # Wait for the lock, unless another closer gets there first: a closer holding it joins
        # the watchdog thread, which may itself be waiting here.
        while not self._lock.acquire(timeout=0.05):
            if self.closed:
                return
        try:
            self._finalizer()
        finally:
            self._lock.release()
