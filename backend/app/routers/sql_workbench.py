"""Stub router for the SQL Workbench API (API.md Wave 6 pin 4; filled in by L-SQL-API)."""

import csv
import io
import json
from typing import Any

from fastapi import APIRouter
from fastapi.responses import Response

from app.routers.common import DatasetNotFoundError
from app.routers.datasets import MOCKS_DIR
from app.schemas import (
    SqlExportRequest,
    SqlQueryRequest,
    SqlQueryResponse,
    SqlSchemaResponse,
)
from app.services.sql_guard import count_placeholders, validate_sql

router = APIRouter()

_STUB_SCHEMAS = {"novacart", "upload_7f3a9c"}


def _load_mock(name: str) -> Any:
    return json.loads((MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _check_params(sql: str, params: list[Any] | None) -> None:
    if params is None:
        return
    expected = count_placeholders(sql)
    if len(params) != expected:
        raise ValueError(
            f"Parameter count mismatch: query has {expected} '?' placeholders, got {len(params)}."
        )


@router.get(
    "/api/sql/schema/{dataset}",
    response_model=SqlSchemaResponse,
    response_model_exclude_unset=True,
)
def sql_schema(dataset: str) -> Any:
    # Stub until L-SQL-API introspects DuckDB views and base tables live.
    if dataset not in _STUB_SCHEMAS:
        raise DatasetNotFoundError(f"Dataset {dataset!r} not found.")
    return _load_mock(f"sql-schema-{dataset}")


@router.post(
    "/api/sql/query",
    response_model=SqlQueryResponse,
    response_model_exclude_unset=True,
)
def sql_query(body: SqlQueryRequest) -> Any:
    validated = validate_sql(body.sql)
    _check_params(validated, body.params)
    # Stub until L-SQL-API executes read-only DuckDB queries with row cap and 10s timeout.
    return _load_mock("sql-query")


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
    validated = validate_sql(body.sql)
    _check_params(validated, body.params)
    # Stub until L-SQL-API streams the full query result up to 1,000,000 rows.
    mock = _load_mock("sql-query")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([col["name"] for col in mock["columns"]])
    for row in mock["rows"]:
        writer.writerow(["" if v is None else v for v in row])
    safe_dataset = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in body.dataset)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_dataset}_20261208-0000.csv"',
            "X-StatLens-Row-Count": str(len(mock["rows"])),
            "X-StatLens-Truncated": "false",
        },
    )
