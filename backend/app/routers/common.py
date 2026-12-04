"""Request plumbing shared by the routers: the database dependency, SQL traces and date ranges."""

import datetime as dt
import threading
from collections.abc import Iterator
from contextlib import ExitStack
from typing import Annotated, Any

import duckdb
import pandas as pd
from fastapi import Depends

from app.db.database import NOVACART_DATASET, db_session
from app.schemas import Filters, Interpretation
from app.services import bi_queries

# statsmodels fits run under `warnings.catch_warnings`, which is not thread-safe.
MODEL_LOCK = threading.RLock()

LATENCY_METRIC = "checkout_latency_ms"


class DatasetNotFoundError(LookupError):
    """The requested dataset is not served (API error code `dataset_not_found`)."""


class RequestDb:
    """At most one read-only connection for a request, opened once the dataset id is known."""

    def __init__(self, stack: ExitStack) -> None:
        self._stack = stack
        self._conn: duckdb.DuckDBPyConnection | None = None

    def open(self, dataset: str) -> duckdb.DuckDBPyConnection:
        """Connect to `dataset`. Wave 2 serves only NovaCart; uploads arrive with L-CSV."""
        if dataset != NOVACART_DATASET:
            raise DatasetNotFoundError(f"Dataset {dataset[:64]!r} was not found.")
        if self._conn is None:
            try:
                self._conn = self._stack.enter_context(db_session(dataset))
            except FileNotFoundError as error:  # its message holds a server path
                raise DatasetNotFoundError(f"Dataset {dataset!r} has not been built.") from error
        return self._conn


def request_db() -> Iterator[RequestDb]:
    with ExitStack() as stack:
        yield RequestDb(stack)


Db = Annotated[RequestDb, Depends(request_db)]


class Queries:
    """A connection plus the SQL trace of every query run through it."""

    def __init__(self, conn: duckdb.DuckDBPyConnection) -> None:
        self.conn = conn
        self.sql: list[dict[str, Any]] = []

    def run(self, query: Any, *args: Any, **kwargs: Any) -> pd.DataFrame:
        """Call a `bi_queries` function, record its trace and return its frame."""
        result = query(self.conn, *args, **kwargs)
        self.sql += [entry for entry in result.trace if entry not in self.sql]
        return result.frame


def open_queries(db: RequestDb, filters: Filters) -> Queries:
    """Check the dataset and the filters, then connect. An inverted date range is a ValueError."""
    conn = db.open(filters.dataset)
    bi_queries.build_filter_clause(filters)
    return Queries(conn)


def date_range(queries: Queries, filters: Filters) -> tuple[dt.date, dt.date]:
    """The filtered date range, clipped to the dataset. Empty (start > end) if they miss."""
    bounds = queries.run(bi_queries.get_filter_options).iloc[0]
    start, end = as_date(bounds["date_min"]), as_date(bounds["date_max"])
    if filters.date_from is not None:
        start = max(start, filters.date_from)
    if filters.date_to is not None:
        end = min(end, filters.date_to)
    return start, end


def as_date(value: Any) -> dt.date:
    return pd.Timestamp(value).date()


def iso(value: Any) -> str:
    """DuckDB date columns arrive as pandas Timestamps."""
    return as_date(value).isoformat()


def daily_series(
    frame: pd.DataFrame, start: dt.date, end: dt.date, fill: float | None
) -> pd.Series:
    """A `get_daily_series` frame on every day of the range. `fill=None` leaves gaps missing."""
    series = pd.Series(
        frame["value"].to_numpy(dtype=float), index=pd.DatetimeIndex(frame["date"])
    ).reindex(pd.date_range(start, end))
    return series if fill is None else series.fillna(fill)


def with_statistics(interpretation: Interpretation, **extra: float | None) -> Interpretation:
    """A copy with extra `details.statistics` entries (the names the fixtures use)."""
    copy = interpretation.model_copy(deep=True)
    copy.details.statistics.update({k: float(v) for k, v in extra.items() if v is not None})
    return copy
