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
from app.routers import registry
from app.schemas import Filters, Interpretation
from app.services import bi_queries
from app.services.profiler import TableProfile

# The logit and ETS fits run under `warnings.catch_warnings`, which is not thread-safe.
MODEL_LOCK = threading.RLock()

LATENCY_METRIC = "checkout_latency_ms"
MAX_LIST_ITEMS = 1000  # far above any real filter list


class DatasetNotFoundError(LookupError):
    """The requested dataset is not served (API error code `dataset_not_found`)."""


def _not_found(dataset: str) -> DatasetNotFoundError:
    return DatasetNotFoundError(f"Dataset {dataset[:64]!r} was not found.")


class RequestDb:
    """At most one read-only connection for a request, opened once the dataset id is known."""

    def __init__(self, stack: ExitStack) -> None:
        self._stack = stack
        self._conn: duckdb.DuckDBPyConnection | None = None

    def _connect(self, dataset: str) -> duckdb.DuckDBPyConnection:
        if self._conn is None:
            try:
                self._conn = self._stack.enter_context(db_session(dataset))
            except FileNotFoundError as error:  # its message holds a server path
                raise DatasetNotFoundError(f"Dataset {dataset!r} has not been built.") from error
        return self._conn

    def open(self, dataset: str) -> duckdb.DuckDBPyConnection:
        """Connect to NovaCart, for the routes that only it can answer (the dashboard)."""
        if dataset != NOVACART_DATASET:
            if registry.find(dataset) is None:
                raise _not_found(dataset)
            raise ValueError(
                "The dashboard covers only the NovaCart demo; for an uploaded dataset use its "
                "overview and the Stat Lab."
            )
        return self._connect(dataset)

    def open_upload(self, dataset: str) -> tuple[duckdb.DuckDBPyConnection, TableProfile]:
        """Connect to an uploaded dataset."""
        upload = registry.find(dataset)
        if upload is None:
            raise _not_found(dataset)
        return self._connect(dataset), upload.profile


def request_db() -> Iterator[RequestDb]:
    with ExitStack() as stack:
        yield RequestDb(stack)


Db = Annotated[RequestDb, Depends(request_db)]


class Queries:
    """A connection plus the SQL trace of every query run through it.

    `upload` is the table's profile when the connection is to an uploaded dataset.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, upload: TableProfile | None = None) -> None:
        self.conn = conn
        self.upload = upload
        self.sql: list[dict[str, Any]] = []
        self._bounds: tuple[dt.date, dt.date] | None = None

    def bounds(self) -> tuple[dt.date, dt.date]:
        """First and last day of the dataset, queried once per request."""
        if self._bounds is None:
            row = self.run(bi_queries.get_filter_options).iloc[0]
            self._bounds = as_date(row["date_min"]), as_date(row["date_max"])
        return self._bounds

    def run(self, query: Any, *args: Any, **kwargs: Any) -> pd.DataFrame:
        """Call a query function, record its trace and return its frame."""
        result = query(self.conn, *args, **kwargs)
        self.sql += [entry for entry in result.trace if entry not in self.sql]
        return result.frame


def check_input(value: Any) -> None:
    """Reject request values the database cannot take: unpaired surrogates and oversized lists."""
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as error:
            raise ValueError("request text must be valid Unicode") from error
    elif isinstance(value, dict):
        check_input(list(value))
        for item in value.values():
            check_input(item)
    elif isinstance(value, list | tuple):  # `groups` is a pair
        if len(value) > MAX_LIST_ITEMS:
            raise ValueError(f"a list may hold at most {MAX_LIST_ITEMS} values")
        for item in value:
            check_input(item)


def open_queries(db: RequestDb, body: Any) -> Queries:
    """Check a request body (with `filters`) and its dataset, then connect to NovaCart.

    An inverted date range is a ValueError.
    """
    check_input(body.model_dump())
    filters: Filters = body.filters
    conn = db.open(filters.dataset)
    bi_queries.build_filter_clause(filters)
    return Queries(conn)


def open_lab(db: RequestDb, body: Any) -> Queries:
    """`open_queries` for the Stat Lab, which also serves uploads."""
    if body.filters.dataset == NOVACART_DATASET:
        return open_queries(db, body)
    check_input(body.model_dump())
    conn, profile = db.open_upload(body.filters.dataset)
    bi_queries.build_filter_clause(body.filters)
    return Queries(conn, profile)


def date_range(queries: Queries, filters: Filters) -> tuple[dt.date, dt.date]:
    """The filtered date range, clipped to the dataset. Empty (start > end) if they miss."""
    start, end = queries.bounds()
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


def latency_history(
    queries: Queries, filters: Filters
) -> tuple[pd.DataFrame, tuple[dt.date, dt.date], dt.date]:
    """Daily latency per device from the dataset's first day to the end of the filtered range,
    that span, and the first filtered day: a step soon after `date_from` can only be dated with
    what came before it.
    """
    history = filters.model_copy(update={"date_from": None})
    span = date_range(queries, history)
    since = date_range(queries, filters)[0]
    frame = queries.run(
        bi_queries.get_daily_series, history, metric=LATENCY_METRIC, split_by_device=True
    )
    return frame, span, since


def daily_series(
    frame: pd.DataFrame, start: dt.date, end: dt.date, fill: float | None
) -> pd.Series:
    """A `get_daily_series` frame on every day of the range. `fill=None` leaves gaps missing."""
    series = pd.Series(
        frame["value"].to_numpy(dtype=float), index=pd.DatetimeIndex(frame["date"])
    ).reindex(pd.date_range(start, end))
    return series if fill is None else series.fillna(fill)


def with_note(interpretation: Interpretation, note: str) -> Interpretation:
    """A copy with a sentence added to `details.notes`."""
    copy = interpretation.model_copy(deep=True)
    copy.details.notes = f"{copy.details.notes} {note}".strip()
    return copy


def with_statistics(interpretation: Interpretation, **extra: float | None) -> Interpretation:
    """A copy with extra `details.statistics` entries (the names the fixtures use)."""
    copy = interpretation.model_copy(deep=True)
    copy.details.statistics.update({k: float(v) for k, v in extra.items() if v is not None})
    return copy
