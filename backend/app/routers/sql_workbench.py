"""SQL Workbench API (API.md Wave 6 pin 4; DESIGN.md §6.1): schema, read-only query, CSV export.

Security, in order of strength (pin 4b):
1. Every query runs on `get_conn(dataset, read_only=True)`, which applies `READ_ONLY_CONFIG`
   (no external access, no extension loading, 1 GB memory, 2 threads, 128 MB temp, locked
   configuration): the primary control.
2. `sql_guard.precheck` refuses forbidden or malformed SQL before any database is opened, and
   `sql_guard.check_catalog` then checks the tables it reads against the active dataset's own
   tables and views, so an upload only ever sees its own table.
3. `services.sql_workbench` runs each query in a separate worker process under an OS memory cap
   (`services.sql_worker`), bounds each request's time (10 s, then the worker is killed), the rows
   returned (`limit`, 1,000,000 for exports) and the size of a displayed result.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import duckdb
from fastapi import APIRouter
from fastapi.responses import Response, StreamingResponse
from starlette.background import BackgroundTask

from app.db.database import NOVACART_DATASET, dataset_path, get_conn
from app.routers import registry
from app.routers.common import DatasetNotFoundError, check_input
from app.routers.datasets import NOVACART_NAME
from app.schemas import (
    SqlExportRequest,
    SqlQueryRequest,
    SqlQueryResponse,
    SqlSchemaResponse,
)
from app.services import sql_workbench as wb
from app.services.sql_guard import Prechecked, check_catalog, count_placeholders, precheck

router = APIRouter()

TRACE_LABEL = "SQL Workbench query"
MAX_PARAM_CHARS = 10_000  # a bound value is data for a filter, never a payload
MAX_PARAMS_TOTAL_CHARS = 100_000  # all strings (and keys) of all values, nested ones included


def _param_chars(value: Any) -> int:
    """Characters of every string in a bound value, at any depth; refuses one over the cap."""
    if isinstance(value, str):
        if len(value) > MAX_PARAM_CHARS:
            raise ValueError(f"A bound parameter may hold at most {MAX_PARAM_CHARS:,} characters.")
        return len(value)
    if isinstance(value, dict):
        return sum(_param_chars(k) + _param_chars(v) for k, v in value.items())
    if isinstance(value, list | tuple):
        return sum(_param_chars(item) for item in value)
    return 0


@contextmanager
def _open(dataset: str) -> Iterator[tuple[duckdb.DuckDBPyConnection, registry.Upload | None]]:
    """The dataset's hardened read-only connection (closed on exit) and its upload record."""
    conn, upload = _connect(dataset)
    try:
        yield conn, upload
    finally:
        conn.close()


def _connect(dataset: str) -> tuple[duckdb.DuckDBPyConnection, registry.Upload | None]:
    upload = None
    if dataset != NOVACART_DATASET:
        upload = registry.find(dataset)
        if upload is None:
            raise DatasetNotFoundError(f"Dataset {dataset[:64]!r} was not found.")
    try:
        return get_conn(dataset, read_only=True), upload
    except (FileNotFoundError, ValueError) as error:  # its message holds a server path
        raise DatasetNotFoundError(f"Dataset {dataset[:64]!r} has not been built.") from error


def _check_params(sql: str, params: list[Any] | None) -> list[Any]:
    values = list(params or [])
    check_input(values)
    if _param_chars(values) > MAX_PARAMS_TOTAL_CHARS:
        raise ValueError(
            f"The bound parameters may hold at most {MAX_PARAMS_TOTAL_CHARS:,} characters in all."
        )
    expected = count_placeholders(sql)
    if len(values) != expected:
        raise ValueError(
            f"Parameter count mismatch: query has {expected} '?' placeholders, got {len(values)}."
        )
    return values


def _validated(conn: duckdb.DuckDBPyConnection, checked: Prechecked) -> str:
    return check_catalog(checked, wb.allowed_tables(conn))


@router.get(
    "/api/sql/schema/{dataset}",
    response_model=SqlSchemaResponse,
    response_model_exclude_unset=True,
)
def sql_schema(dataset: str) -> Any:
    with _open(dataset) as (conn, upload):
        objects = wb.list_catalog(conn)
    profile = {c.name: c for c in upload.profile.columns} if upload else {}
    payload_objects = []
    for obj in objects:
        columns = []
        for col in obj.columns:
            known = profile.get(col.name) if upload and obj.name == upload.profile.table else None
            role = wb.column_role(col.name, col.dtype)
            nullable = col.nullable
            if known is not None:
                role = "boolean" if col.dtype.upper() == "BOOLEAN" else known.role
                nullable = known.n_missing > 0
            columns.append(
                {"name": col.name, "dtype": col.dtype, "role": role, "nullable": nullable}
            )
        payload_objects.append(
            {"name": obj.name, "kind": obj.kind, "row_count": obj.row_count, "columns": columns}
        )
    return {
        "dataset": dataset,
        "dataset_name": upload.name if upload else NOVACART_NAME,
        "source": "upload" if upload else "builtin",
        "total_rows": sum(o.row_count for o in objects if o.kind == "table"),
        "objects": payload_objects,
    }


@router.post(
    "/api/sql/query",
    response_model=SqlQueryResponse,
    response_model_exclude_unset=True,
)
def sql_query(body: SqlQueryRequest) -> Any:
    checked = precheck(body.sql)
    params = _check_params(checked.sql, body.params)
    with _open(body.dataset) as (conn, _):
        validated = _validated(conn, checked)
    # The worker opens the dataset itself (read-only); this connection only read the catalog.
    result = wb.run_query(
        str(dataset_path(body.dataset)), validated, params, body.limit, original_sql=body.sql
    )
    return {
        "dataset": body.dataset,
        "columns": [{"name": c.name, "dtype": c.dtype, "role": c.role} for c in result.columns],
        "rows": result.rows,
        "row_count": len(result.rows),
        "truncated": result.truncated,
        "limit": body.limit,
        "elapsed_ms": round(result.elapsed_ms, 2),
        "sql": [{"label": TRACE_LABEL, "sql": validated, "params": params}],
    }


def _export_filename(dataset: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in dataset)[:64]
    return f"{safe}_{dt.datetime.now().strftime('%Y%m%d-%H%M')}.csv"


@router.post(
    "/api/sql/export",
    responses={
        200: {
            "description": "Streaming UTF-8 CSV export (capped at 1,000,000 rows)",
            "content": {"text/csv": {"schema": {"type": "string"}}},
        }
    },
)
def sql_export(body: SqlExportRequest) -> Response:
    checked = precheck(body.sql)
    params = _check_params(checked.sql, body.params)
    with _open(body.dataset) as (conn, _):
        validated = _validated(conn, checked)
    # The export owns a worker from here and gives it back when the stream ends.
    export = wb.CsvExport(str(dataset_path(body.dataset)), validated, params, original_sql=body.sql)
    headers = {"Content-Disposition": f'attachment; filename="{_export_filename(body.dataset)}"'}
    media_type = "text/csv; charset=utf-8"
    if export.done:  # small result: already in memory, so the row count can be sent up front
        content = "".join(export)
        headers["X-StatLens-Row-Count"] = str(export.row_count)
        headers["X-StatLens-Truncated"] = "true" if export.truncated else "false"
        return Response(content=content, media_type=media_type, headers=headers)
    # The background task frees the worker even when the client leaves before the
    # first chunk (then the generator never starts, so its own cleanup never runs).
    return StreamingResponse(
        iter(export),
        media_type=media_type,
        headers=headers,
        background=BackgroundTask(export.close),
    )
