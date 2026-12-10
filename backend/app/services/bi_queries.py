"""Governed, parameterized BI query layer over the NovaCart semantic views.

All SQL for dashboard cards, Stat Lab cohorts, and blindspot audits lives here (and in
``sql/03_audit_queries.sql``). Every query reads only governed ``vw_*`` semantic views,
never base tables directly, and every public query function returns a :class:`QueryResult`
carrying both the resulting :class:`pandas.DataFrame` and the exact ``SqlTrace`` entries
(``{"label", "sql", "params"}``) executed against DuckDB.

Conventions (``docs/contracts/API.md``):
- Percent columns (``*_pct``) are expressed in percent (``12.0`` means 12%).
- Monetary columns (``revenue``, ``net_margin``, ``aov``, ``spend``, ``gross_revenue``,
  ``mean_order_value``, ``median_order_value``, ``mean_ltv``, ``mean_net_margin``) are in USD.
- Latency columns (``checkout_latency_ms``, ``avg_checkout_latency_ms``) are in milliseconds.
- Every identifier (metric, column, group_by, audit query name) is validated against a
  module-level whitelist; every user-supplied value is bound via ``?`` parameters.
- No FastAPI imports live in this module.
"""

from __future__ import annotations

import datetime as dt
import functools
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[3]
SQL_DIR = REPO_ROOT / "sql"
AUDIT_QUERIES_PATH = SQL_DIR / "03_audit_queries.sql"

_ALIAS_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
_QUARTER_RE = re.compile(r"^\d{4}-Q[1-4]$")
_VALID_DATE_COLS = frozenset({"date", "month", "order_ts", "session_ts"})

# --- Public vocabularies (API.md Wave 2 pins §3) --------------------------------------------

BASE_TABLES: tuple[str, ...] = (
    "dim_customers",
    "dim_campaigns",
    "dim_products",
    "fact_sessions",
    "fact_orders",
)

TIMESERIES_METRICS: tuple[str, ...] = (
    "sessions",
    "orders",
    "conversion_pct",
    "revenue",
    "net_margin",
    "aov",
    "checkout_latency_ms",
)

_TIMESERIES_METRIC_SQL: dict[str, str] = {
    "sessions": "CAST(COUNT(session_id) AS DOUBLE)",
    "orders": "CAST(COUNT(order_id) AS DOUBLE)",
    "conversion_pct": "COALESCE(100.0 * COUNT(order_id) / NULLIF(COUNT(session_id), 0), 0.0)",
    "revenue": "COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0)",
    "net_margin": "COALESCE(SUM(CAST(net_margin AS DOUBLE)), 0.0)",
    "aov": "SUM(CAST(gross_revenue AS DOUBLE)) / NULLIF(COUNT(order_id), 0)",
    "checkout_latency_ms": "AVG(CAST(checkout_latency_ms AS DOUBLE))",
}

HYPOTHESIS_METRICS: dict[str, str] = {
    "converted": "session",
    "checkout_latency_ms": "session",
    "gross_revenue": "order",
    "net_margin": "order",
}

_HYPOTHESIS_METRIC_SQL: dict[str, str] = {
    "converted": "CAST(converted AS INTEGER)",
    "checkout_latency_ms": "CAST(checkout_latency_ms AS DOUBLE)",
    "gross_revenue": "CAST(gross_revenue AS DOUBLE)",
    "net_margin": "CAST(net_margin AS DOUBLE)",
}

HYPOTHESIS_GROUP_BY: tuple[str, ...] = (
    "month",
    "quarter",
    "channel",
    "region",
    "device",
    "tier",
    "promo",
    "campaign_name",
)

_GROUP_BY_SQL: dict[str, str] = {
    "month": "strftime(month, '%Y-%m')",
    "quarter": "quarter",
    "channel": "channel",
    "region": "region",
    "device": "device",
    "tier": "tier",
    "promo": "CASE WHEN promo_code = 'SAVE20' THEN 'SAVE20' ELSE 'none' END",
    "campaign_name": "campaign_name",
}

# outcome -> (grain, allowed_family)
REGRESSION_OUTCOMES: dict[str, tuple[str, str]] = {
    "net_margin": ("order", "ols"),
    "gross_revenue": ("order", "ols"),
    "converted": ("session", "logit"),
}

REGRESSION_ORDER_FEATURES: tuple[str, ...] = (
    "promo",
    "tenure_days",
    "tier",
    "channel",
    "device",
    "region",
    "is_wholesale",
)

REGRESSION_SESSION_FEATURES: tuple[str, ...] = (
    "tenure_days",
    "tier",
    "channel",
    "device",
    "region",
)

_REGRESSION_COL_SQL: dict[str, str] = {
    "net_margin": "CAST(net_margin AS DOUBLE) AS net_margin",
    "gross_revenue": "CAST(gross_revenue AS DOUBLE) AS gross_revenue",
    "converted": "CAST(converted AS INTEGER) AS converted",
    "promo": "COALESCE(promo_code = 'SAVE20', FALSE) AS promo",
    "tenure_days": "tenure_days",
    "tier": "tier",
    "channel": "channel",
    "device": "device",
    "region": "region",
    "is_wholesale": "is_wholesale",
}

DISTRIBUTION_METRICS: dict[str, str] = {
    "gross_revenue": "order",
    "net_margin": "order",
    "checkout_latency_ms": "session",
}

_DISTRIBUTION_COL_SQL: dict[str, str] = {
    "gross_revenue": "CAST(gross_revenue AS DOUBLE)",
    "net_margin": "CAST(net_margin AS DOUBLE)",
    "checkout_latency_ms": "CAST(checkout_latency_ms AS DOUBLE)",
}

_SESSION_COHORT_COL_SQL: dict[str, str] = {
    "session_id": "session_id",
    "date": "date",
    "month": "strftime(month, '%Y-%m') AS month",
    "quarter": "quarter",
    "channel": "channel",
    "region": "region",
    "device": "device",
    "tier": "tier",
    "tenure_days": "tenure_days",
    "campaign_name": "campaign_name",
    "promo": "CASE WHEN promo_code = 'SAVE20' THEN 'SAVE20' ELSE 'none' END AS promo",
    "promo_flag": "COALESCE(promo_code = 'SAVE20', FALSE) AS promo_flag",
    "checkout_latency_ms": "CAST(checkout_latency_ms AS DOUBLE) AS checkout_latency_ms",
    "converted": "converted",
}
SESSION_COHORT_COLUMNS: tuple[str, ...] = tuple(_SESSION_COHORT_COL_SQL)

_ORDER_COHORT_COL_SQL: dict[str, str] = {
    "order_id": "order_id",
    "session_id": "session_id",
    "customer_id": "customer_id",
    "date": "date",
    "month": "strftime(month, '%Y-%m') AS month",
    "quarter": "quarter",
    "channel": "channel",
    "region": "region",
    "device": "device",
    "tier": "tier",
    "tenure_days": "tenure_days",
    "campaign_name": "campaign_name",
    "promo": "CASE WHEN promo_code = 'SAVE20' THEN 'SAVE20' ELSE 'none' END AS promo",
    "promo_flag": "COALESCE(promo_code = 'SAVE20', FALSE) AS promo_flag",
    "is_wholesale": "is_wholesale",
    "gross_revenue": "CAST(gross_revenue AS DOUBLE) AS gross_revenue",
    "net_margin": "CAST(net_margin AS DOUBLE) AS net_margin",
}
ORDER_COHORT_COLUMNS: tuple[str, ...] = tuple(_ORDER_COHORT_COL_SQL)


# --- Result type ----------------------------------------------------------------------------


@dataclass(frozen=True)
class QueryResult:
    """Result of a governed BI query.

    Attributes
    ----------
    frame:
        Result rows as a :class:`pandas.DataFrame`.
    trace:
        List of ``{"label": str, "sql": str, "params": list[Any]}`` dicts matching
        ``app.schemas.SqlTraceEntry``. Each ``sql`` is the exact parameterized SQL executed
        against DuckDB with ``?`` placeholders and JSON-safe ``params``.
    """

    frame: pd.DataFrame
    trace: list[dict[str, Any]]


# --- Internal parsing & execution helpers ---------------------------------------------------


def _parse_date(value: dt.date | dt.datetime | str | None, field_name: str) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        try:
            return dt.date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"Invalid ISO date for {field_name}: {value!r}") from exc
    raise ValueError(f"Invalid date type for {field_name}: {type(value).__name__}")


def _parse_month(value: str | dt.date | dt.datetime) -> str:
    """Normalize a month specifier ('YYYY-MM' or date) to first-of-month ISO 'YYYY-MM-01'."""
    if isinstance(value, dt.datetime):
        return value.date().replace(day=1).isoformat()
    if isinstance(value, dt.date):
        return value.replace(day=1).isoformat()
    if isinstance(value, str):
        if _MONTH_RE.fullmatch(value):
            parsed = dt.date.fromisoformat(f"{value}-01")
            return parsed.isoformat()
        try:
            parsed = dt.date.fromisoformat(value)
            return parsed.replace(day=1).isoformat()
        except ValueError as exc:
            raise ValueError(f"Invalid month specifier (expected YYYY-MM): {value!r}") from exc
    raise ValueError(f"Invalid month specifier type: {type(value).__name__}")


def _validate_quarters(periods: Sequence[str]) -> list[str]:
    if not periods:
        raise ValueError("periods must be non-empty when provided")
    validated: list[str] = []
    for period in periods:
        if not isinstance(period, str) or not _QUARTER_RE.fullmatch(period):
            raise ValueError(f"Invalid quarter specifier (expected YYYY-Q#): {period!r}")
        if period not in validated:
            validated.append(period)
    return validated


def _dedupe_str_list(values: Sequence[Any] | None, field_name: str) -> list[str]:
    if values is None:
        return []
    if isinstance(values, (str, bytes)):
        raise ValueError(f"{field_name} must be a sequence of strings, not a single string")
    result: list[str] = []
    for item in values:
        text = str(item)
        if text not in result:
            result.append(text)
    return result


def _extract_filters(
    filters: Any,
) -> tuple[dt.date | None, dt.date | None, list[str], list[str], list[str], list[str]]:
    if filters is None:
        return None, None, [], [], [], []
    if isinstance(filters, dict):
        get = filters.get
    else:

        def get(name: str, default: Any = None) -> Any:
            return getattr(filters, name, default)

    date_from = _parse_date(get("date_from"), "date_from")
    date_to = _parse_date(get("date_to"), "date_to")
    if date_from is not None and date_to is not None and date_from > date_to:
        raise ValueError(
            f"date_from ({date_from.isoformat()}) must be on or before "
            f"date_to ({date_to.isoformat()})"
        )
    channels = _dedupe_str_list(get("channels"), "channels")
    regions = _dedupe_str_list(get("regions"), "regions")
    devices = _dedupe_str_list(get("devices"), "devices")
    tiers = _dedupe_str_list(get("tiers"), "tiers")
    return date_from, date_to, channels, regions, devices, tiers


def _run_query(
    conn: duckdb.DuckDBPyConnection,
    label: str,
    sql: str,
    params: Sequence[Any] = (),
) -> QueryResult:
    cleaned_sql = "\n".join(line.rstrip() for line in sql.strip().splitlines())
    param_list = list(params)
    frame = conn.execute(cleaned_sql, param_list).df()
    return QueryResult(
        frame=frame,
        trace=[{"label": label, "sql": cleaned_sql, "params": param_list}],
    )


# --- Filter clause builder ------------------------------------------------------------------


def build_filter_clause(
    filters: Any = None,
    *,
    alias: str = "",
    date_col: str = "date",
    extra_conditions: Sequence[str] = (),
    extra_params: Sequence[Any] = (),
    include_where: bool = True,
) -> tuple[str, list[Any]]:
    """Build a parameterized SQL ``WHERE`` clause and bound parameter list from a Filters object.

    Accepts ``None``, ``app.schemas.Filters``, a ``dict``, or any object exposing optional
    attributes ``date_from``, ``date_to``, ``channels``, ``regions``, ``devices``, ``tiers``.
    Empty or ``None`` lists mean "all" (no predicate added). Raises :class:`ValueError` if
    ``date_from > date_to`` or if ``alias`` / ``date_col`` fail validation.

    Returns
    -------
    tuple[str, list[Any]]
        ``(clause_sql, params)``. When ``include_where`` is ``True`` (default), ``clause_sql``
        starts with ``"WHERE "`` if any predicates exist, or is ``""`` otherwise. When
        ``include_where`` is ``False``, ``clause_sql`` is the bare ``" AND "``-joined predicate
        expression (or ``""``).
    """
    if alias and not _ALIAS_RE.fullmatch(alias):
        raise ValueError(f"Invalid SQL table alias: {alias!r}")
    if date_col not in _VALID_DATE_COLS:
        raise ValueError(f"Unsupported date column: {date_col!r}")

    prefix = f"{alias}." if alias else ""
    date_from, date_to, channels, regions, devices, tiers = _extract_filters(filters)

    conditions: list[str] = list(extra_conditions)
    params: list[Any] = list(extra_params)

    if date_from is not None:
        conditions.append(f"{prefix}{date_col} >= CAST(? AS DATE)")
        params.append(date_from.isoformat())
    if date_to is not None:
        conditions.append(f"{prefix}{date_col} <= CAST(? AS DATE)")
        params.append(date_to.isoformat())

    for col, values in (
        ("channel", channels),
        ("region", regions),
        ("device", devices),
        ("tier", tiers),
    ):
        if values:
            placeholders = ", ".join("?" for _ in values)
            conditions.append(f"{prefix}{col} IN ({placeholders})")
            params.extend(values)

    if not conditions:
        return "", params
    joined = " AND ".join(conditions)
    return (f"WHERE {joined}" if include_where else joined), params


# --- Metadata & dataset queries -------------------------------------------------------------


def get_filter_options(conn: duckdb.DuckDBPyConnection) -> QueryResult:
    """Return available filter values and date bounds from ``vw_sessions``.

    Frame columns (1 row):
    - ``channels`` (list[str]): distinct channels sorted alphabetically.
    - ``regions`` (list[str]): distinct regions sorted alphabetically.
    - ``devices`` (list[str]): distinct devices sorted alphabetically.
    - ``tiers`` (list[str]): distinct non-null customer tiers sorted alphabetically.
    - ``date_min`` (datetime64 / date): earliest session date.
    - ``date_max`` (datetime64 / date): latest session date.
    """
    sql = """
SELECT
    COALESCE(list(DISTINCT channel ORDER BY channel), []) AS channels,
    COALESCE(list(DISTINCT region ORDER BY region), []) AS regions,
    COALESCE(list(DISTINCT device ORDER BY device), []) AS devices,
    COALESCE(list(DISTINCT tier ORDER BY tier) FILTER (WHERE tier IS NOT NULL), []) AS tiers,
    MIN(date) AS date_min,
    MAX(date) AS date_max
FROM vw_sessions
"""
    result = _run_query(conn, "Filter options", sql)
    frame = result.frame.copy()
    for col in ("channels", "regions", "devices", "tiers"):
        frame[col] = frame[col].map(lambda v: list(v) if v is not None else [])
    return QueryResult(frame=frame, trace=result.trace)


def get_grouping_values(conn: duckdb.DuckDBPyConnection, group_by: str, limit: int) -> QueryResult:
    """``value``: the groups ``group_by`` takes over the whole dataset (filters ignored).

    Months and quarters come oldest first; other groupings by row count, largest first (ties in
    alphabetical order), at most ``limit`` of them. ``promo`` counts orders, its only grain.
    """
    if group_by not in _GROUP_BY_SQL:
        raise ValueError(f"Unsupported hypothesis group_by {group_by!r}")
    expression = _GROUP_BY_SQL[group_by]
    where = f"({expression}) IS NOT NULL"
    if group_by == "promo":
        where += " AND order_id IS NOT NULL"
    if group_by in ("month", "quarter"):
        tail, params = "ORDER BY 1", []
    else:
        tail, params = "ORDER BY COUNT(*) DESC, 1 LIMIT ?", [limit]
    sql = f"""
SELECT {expression} AS value
FROM vw_sessions
WHERE {where}
GROUP BY 1
{tail}
"""
    return _run_query(conn, f"Groups: {group_by}", sql, params)


# The unit a NovaCart metric is written with in prose; counts have none.
METRIC_UNITS: dict[str, str] = {
    "gross_revenue": "usd",
    "net_margin": "usd",
    "revenue": "usd",
    "aov": "usd",
    "checkout_latency_ms": "ms",
    "conversion_pct": "pct",
}


# How prose names a NovaCart column whose own name is not a phrase; uploads keep their names.
PROSE_NAMES: dict[str, str] = {
    "net_margin": "net margin",
    "gross_revenue": "order value",
    "converted": "conversion",
    "tenure_days": "customer tenure",
    "tier": "customer tier",
    "is_wholesale": "wholesale status",
}


def get_dataset_row_counts(conn: duckdb.DuckDBPyConnection) -> QueryResult:
    """Return row counts per NovaCart base table via ``vw_dataset_row_counts``.

    Frame columns (one row per base table):
    - ``table_name`` (str): base table name.
    - ``row_count`` (int): number of rows in that table.
    """
    sql = """
SELECT
    table_name,
    CAST(row_count AS BIGINT) AS row_count
FROM vw_dataset_row_counts
ORDER BY table_name
"""
    return _run_query(conn, "Dataset row counts", sql)


# --- Dashboard KPI & trend queries ----------------------------------------------------------


def get_monthly_kpis(conn: duckdb.DuckDBPyConnection, filters: Any = None) -> QueryResult:
    """Return monthly KPI and trend aggregates from ``vw_sessions``.

    Serves both the KPI strip (latest vs previous full calendar month) and the Trend chart.

    Frame columns (one row per calendar month with matching sessions, ordered by ``month``):
    - ``month`` (date): first day of the calendar month.
    - ``period`` (str): ``"YYYY-MM"`` label.
    - ``sessions`` (int): session count.
    - ``orders`` (int): order count.
    - ``conversion_pct`` (float): conversion rate in percent (``12.0`` = 12%).
    - ``revenue`` (float): total gross revenue in USD.
    - ``aov`` (float): average order value in USD (``0.0`` when ``orders == 0``).
    - ``net_margin`` (float): total net margin in USD.
    """
    where_sql, params = build_filter_clause(filters)
    sql = f"""
SELECT
    month,
    strftime(month, '%Y-%m') AS period,
    CAST(COUNT(session_id) AS BIGINT) AS sessions,
    CAST(COUNT(order_id) AS BIGINT) AS orders,
    COALESCE(100.0 * COUNT(order_id) / NULLIF(COUNT(session_id), 0), 0.0) AS conversion_pct,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)) / NULLIF(COUNT(order_id), 0), 0.0) AS aov,
    COALESCE(SUM(CAST(net_margin AS DOUBLE)), 0.0) AS net_margin
FROM vw_sessions
{where_sql}
GROUP BY month
ORDER BY month
"""
    return _run_query(conn, "Monthly KPIs and trend", sql, params)


def get_month_orders(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    months: Sequence[str | dt.date],
) -> QueryResult:
    """Return per-order values for the named calendar months (for KPI CIs and tests).

    Parameters
    ----------
    months:
        Non-empty sequence of month strings (``"YYYY-MM"``) or :class:`datetime.date` objects
        (e.g. ``("2026-10", "2026-11")``).

    Frame columns (one row per order in the named months matching ``filters``):
    - ``order_id`` (int)
    - ``month`` (date): first day of the month.
    - ``period`` (str): ``"YYYY-MM"`` label.
    - ``date`` (date): session/order date.
    - ``gross_revenue`` (float): gross order value in USD.
    - ``net_margin`` (float): net margin in USD.
    - ``is_wholesale`` (bool): whether the customer is a wholesale account.
    - ``promo_code`` (str | None): promo code applied, if any.
    """
    if not months:
        raise ValueError("months must be non-empty")
    normalized = list(dict.fromkeys(_parse_month(m) for m in months))
    placeholders = ", ".join("CAST(? AS DATE)" for _ in normalized)
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=["order_id IS NOT NULL", f"month IN ({placeholders})"],
        extra_params=normalized,
    )
    sql = f"""
SELECT
    order_id,
    month,
    strftime(month, '%Y-%m') AS period,
    date,
    CAST(gross_revenue AS DOUBLE) AS gross_revenue,
    CAST(net_margin AS DOUBLE) AS net_margin,
    is_wholesale,
    promo_code
FROM vw_sessions
{where_sql}
ORDER BY month, order_id
"""
    return _run_query(conn, "Order values for selected months", sql, params)


def get_daily_series(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    metric: str = "sessions",
    split_by_device: bool = False,
) -> QueryResult:
    """Return a daily time series for one whitelisted metric, optionally split by device.

    Parameters
    ----------
    metric:
        One of :data:`TIMESERIES_METRICS` (``sessions``, ``orders``, ``conversion_pct``,
        ``revenue``, ``net_margin``, ``aov``, ``checkout_latency_ms``). Raises
        :class:`ValueError` for any other metric name.
    split_by_device:
        When ``True``, returns one row per ``(date, device)`` instead of per ``date``.

    Frame columns:
    - ``date`` (date)
    - ``device`` (str, only when ``split_by_device=True``)
    - ``value`` (float): metric value in its native units (count, percent for
      ``conversion_pct``, USD for ``revenue``/``net_margin``/``aov``, milliseconds for
      ``checkout_latency_ms``).
    """
    if metric not in _TIMESERIES_METRIC_SQL:
        raise ValueError(
            f"Unsupported timeseries metric {metric!r}; allowed: {', '.join(TIMESERIES_METRICS)}"
        )
    metric_expr = _TIMESERIES_METRIC_SQL[metric]
    where_sql, params = build_filter_clause(filters)
    if split_by_device:
        sql = f"""
SELECT
    date,
    device,
    {metric_expr} AS value
FROM vw_sessions
{where_sql}
GROUP BY date, device
ORDER BY date, device
"""
        label = f"Daily {metric} by device"
    else:
        sql = f"""
SELECT
    date,
    {metric_expr} AS value
FROM vw_sessions
{where_sql}
GROUP BY date
ORDER BY date
"""
        label = f"Daily {metric}"
    return _run_query(conn, label, sql, params)


# --- Channel & campaign queries -------------------------------------------------------------


def get_channel_monthly(conn: duckdb.DuckDBPyConnection, filters: Any = None) -> QueryResult:
    """Return channel × month sessions, orders, revenue, net margin, and spend.

    Frame columns (one row per matched ``(channel, month)``):
    - ``channel`` (str)
    - ``month`` (date): first day of month.
    - ``period`` (str): ``"YYYY-MM"`` label.
    - ``sessions`` (int)
    - ``orders`` (int)
    - ``conversion_pct`` (float): percent (``12.0`` = 12%).
    - ``revenue`` (float): USD.
    - ``net_margin`` (float): USD.
    - ``spend`` (float): USD (channel-month campaign spend from ``vw_channel_funnel``).
    """
    where_sql, session_params = build_filter_clause(filters)
    date_from, date_to, channels, _regions, _devices, _tiers = _extract_filters(filters)

    spend_conds: list[str] = []
    spend_params: list[Any] = []
    if date_from is not None:
        spend_conds.append("month >= CAST(date_trunc('month', CAST(? AS DATE)) AS DATE)")
        spend_params.append(date_from.isoformat())
    if date_to is not None:
        spend_conds.append("month <= CAST(date_trunc('month', CAST(? AS DATE)) AS DATE)")
        spend_params.append(date_to.isoformat())
    if channels:
        placeholders = ", ".join("?" for _ in channels)
        spend_conds.append(f"channel IN ({placeholders})")
        spend_params.extend(channels)
    spend_where = f"WHERE {' AND '.join(spend_conds)}" if spend_conds else ""

    sql = f"""
WITH session_agg AS (
    SELECT
        channel,
        month,
        CAST(COUNT(session_id) AS BIGINT) AS sessions,
        CAST(COUNT(order_id) AS BIGINT) AS orders,
        COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,
        COALESCE(SUM(CAST(net_margin AS DOUBLE)), 0.0) AS net_margin
    FROM vw_sessions
    {where_sql}
    GROUP BY channel, month
),
spend_agg AS (
    SELECT
        channel,
        month,
        COALESCE(SUM(CAST(spend AS DOUBLE)), 0.0) AS spend
    FROM vw_channel_funnel
    {spend_where}
    GROUP BY channel, month
)
SELECT
    sa.channel,
    sa.month,
    strftime(sa.month, '%Y-%m') AS period,
    sa.sessions,
    sa.orders,
    COALESCE(100.0 * sa.orders / NULLIF(sa.sessions, 0), 0.0) AS conversion_pct,
    sa.revenue,
    sa.net_margin,
    COALESCE(sp.spend, 0.0) AS spend
FROM session_agg AS sa
LEFT JOIN spend_agg AS sp
    ON sp.channel = sa.channel
    AND sp.month = sa.month
ORDER BY sa.month, sa.channel
"""
    return _run_query(
        conn,
        "Channel funnel by month",
        sql,
        [*session_params, *spend_params],
    )


def get_channel_funnel(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    periods: Sequence[str] | None = ("2026-Q2", "2026-Q3"),
) -> QueryResult:
    """Return channel × quarter funnel totals plus the ``Overall`` summary row per quarter.

    Parameters
    ----------
    periods:
        Quarter labels (``"YYYY-Q#"``) to include. Defaults to ``("2026-Q2", "2026-Q3")``.
        Pass ``None`` to include every quarter present in the filtered range.

    Frame columns:
    - ``channel`` (str): channel name, or ``"Overall"`` for the period summary row.
    - ``quarter`` (str): ``"YYYY-Q#"`` label.
    - ``is_overall`` (bool): ``False`` for channel rows, ``True`` for ``"Overall"``.
    - ``sessions`` (int)
    - ``orders`` (int)
    - ``conversion_pct`` (float): conversion rate in percent (``12.0`` = 12%).
    - ``revenue`` (float): USD.
    - ``spend`` (float): USD (summed from ``vw_channel_funnel`` over matching months).
    """
    validated_periods = _validate_quarters(periods) if periods is not None else None

    extra_conds: list[str] = []
    extra_params: list[Any] = []
    if validated_periods is not None:
        q_placeholders = ", ".join("?" for _ in validated_periods)
        extra_conds.append(f"quarter IN ({q_placeholders})")
        extra_params.extend(validated_periods)

    where_sql, session_params = build_filter_clause(
        filters,
        extra_conditions=extra_conds,
        extra_params=extra_params,
    )

    date_from, date_to, channels, _regions, _devices, _tiers = _extract_filters(filters)
    spend_conds: list[str] = []
    spend_params: list[Any] = []
    if date_from is not None:
        spend_conds.append("month >= CAST(date_trunc('month', CAST(? AS DATE)) AS DATE)")
        spend_params.append(date_from.isoformat())
    if date_to is not None:
        spend_conds.append("month <= CAST(date_trunc('month', CAST(? AS DATE)) AS DATE)")
        spend_params.append(date_to.isoformat())
    if channels:
        c_placeholders = ", ".join("?" for _ in channels)
        spend_conds.append(f"channel IN ({c_placeholders})")
        spend_params.extend(channels)
    if validated_periods is not None:
        q_placeholders = ", ".join("?" for _ in validated_periods)
        spend_conds.append(
            f"(strftime(month, '%Y') || '-Q' || CAST(quarter(month) AS VARCHAR))"
            f" IN ({q_placeholders})"
        )
        spend_params.extend(validated_periods)
    spend_where = f"WHERE {' AND '.join(spend_conds)}" if spend_conds else ""

    sql = f"""
WITH session_agg AS (
    SELECT
        channel,
        quarter,
        CAST(COUNT(session_id) AS BIGINT) AS sessions,
        CAST(COUNT(order_id) AS BIGINT) AS orders,
        COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue
    FROM vw_sessions
    {where_sql}
    GROUP BY channel, quarter
),
spend_agg AS (
    SELECT
        channel,
        strftime(month, '%Y') || '-Q' || CAST(quarter(month) AS VARCHAR) AS quarter,
        COALESCE(SUM(CAST(spend AS DOUBLE)), 0.0) AS spend
    FROM vw_channel_funnel
    {spend_where}
    GROUP BY channel, strftime(month, '%Y') || '-Q' || CAST(quarter(month) AS VARCHAR)
),
per_channel AS (
    SELECT
        sa.channel,
        sa.quarter,
        FALSE AS is_overall,
        sa.sessions,
        sa.orders,
        COALESCE(100.0 * sa.orders / NULLIF(sa.sessions, 0), 0.0) AS conversion_pct,
        sa.revenue,
        COALESCE(sp.spend, 0.0) AS spend
    FROM session_agg AS sa
    LEFT JOIN spend_agg AS sp
        ON sp.channel = sa.channel
        AND sp.quarter = sa.quarter
),
overall AS (
    SELECT
        'Overall' AS channel,
        quarter,
        TRUE AS is_overall,
        CAST(SUM(sessions) AS BIGINT) AS sessions,
        CAST(SUM(orders) AS BIGINT) AS orders,
        COALESCE(100.0 * SUM(orders) / NULLIF(SUM(sessions), 0), 0.0) AS conversion_pct,
        COALESCE(SUM(revenue), 0.0) AS revenue,
        COALESCE(SUM(spend), 0.0) AS spend
    FROM per_channel
    GROUP BY quarter
)
SELECT
    channel,
    quarter,
    is_overall,
    sessions,
    orders,
    conversion_pct,
    revenue,
    spend
FROM per_channel
UNION ALL
SELECT
    channel,
    quarter,
    is_overall,
    sessions,
    orders,
    conversion_pct,
    revenue,
    spend
FROM overall
ORDER BY is_overall ASC, channel ASC, quarter ASC
"""
    return _run_query(
        conn,
        "Channel funnel by quarter",
        sql,
        [*session_params, *spend_params],
    )


def _idle_campaign_scope(
    filters: Any, spend_expr: str, spend_params: Sequence[Any] = ()
) -> tuple[str, list[Any]]:
    """WHERE fragment (on alias ``cp``) for campaigns that spent in the window with no sessions.

    Spend is known per campaign, month and channel, never per region, device or tier, so a
    campaign with no sessions in the filtered slice can only be told apart from one the slice
    excludes when those three filters are off; with any of them on, no such campaign qualifies.
    Channel filters apply to the campaign's own channel. ``spend_expr`` is the SQL that gives the
    campaign's spend in the window and ``spend_params`` the values of its placeholders, which
    come back first in ``params`` because the expression is repeated. Returns ``(sql, params)``.
    """
    _from, _to, channels, regions, devices, tiers = _extract_filters(filters)
    if regions or devices or tiers:
        return "FALSE", []
    sql = f"{spend_expr} > 0"
    params: list[Any] = list(spend_params)
    if channels:
        sql += f" AND cp.channel IN ({', '.join('?' for _ in channels)})"
        params.extend(channels)
    return f"({sql})", params


def get_campaigns(
    conn: duckdb.DuckDBPyConnection, filters: Any = None, *, include_idle: bool = False
) -> QueryResult:
    """Return per-campaign performance leaderboard ranked by conversion rate descending.

    A campaign with no sessions in the window is left out, unless ``include_idle`` is set: then
    one that still spent in the window (see ``_idle_campaign_scope``) comes back with zero
    sessions, orders and revenue and a null conversion rate, so its spend is not lost.
    Statistics that need trials must drop those rows (``sessions > 0``); the default keeps every
    existing caller unchanged.

    Frame columns (one row per campaign with matching attributed sessions, plus the idle ones
    when ``include_idle`` is set):
    - ``campaign_id`` (int)
    - ``campaign_name`` (str)
    - ``channel`` (str)
    - ``start_date`` (date)
    - ``end_date`` (date)
    - ``sessions`` (int)
    - ``orders`` (int)
    - ``conversion_pct`` (float): percent (``12.0`` = 12%); null for an idle campaign.
    - ``spend`` (float): USD (campaign spend across months overlapping the date filter).
    - ``revenue`` (float): USD.
    - ``roi`` (float): ratio ``(revenue - spend) / spend`` (``0.0`` when ``spend == 0``).
    """
    where_sql, session_params = build_filter_clause(
        filters,
        extra_conditions=["campaign_id IS NOT NULL"],
    )
    date_from, date_to, _channels, _regions, _devices, _tiers = _extract_filters(filters)

    spend_params: list[Any] = []
    if date_from is None and date_to is None:
        spend_expr = "CAST(cp.spend AS DOUBLE)"
    else:
        if date_from is not None:
            start_expr = "GREATEST(cp.start_date, CAST(? AS DATE))"
            spend_params.append(date_from.isoformat())
        else:
            start_expr = "cp.start_date"
        if date_to is not None:
            end_expr = "LEAST(cp.end_date, CAST(? AS DATE))"
            spend_params.append(date_to.isoformat())
        else:
            end_expr = "cp.end_date"
        # Repeat bound params for the two occurrences of start_expr / end_expr in the CASE.
        if date_from is not None:
            spend_params.append(date_from.isoformat())
        if date_to is not None:
            spend_params.append(date_to.isoformat())
        spend_expr = (
            f"CASE WHEN {start_expr} <= {end_expr} "
            f"THEN CAST(cp.monthly_spend AS DOUBLE) "
            f"* (date_diff('month', date_trunc('month', {start_expr}), "
            f"date_trunc('month', {end_expr})) + 1) "
            f"ELSE 0.0 END"
        )

    if include_idle:
        idle_sql, idle_params = _idle_campaign_scope(filters, spend_expr, spend_params)
        join_sql = f"""FROM vw_campaign_performance AS cp
    LEFT JOIN session_agg AS sa
        ON sa.campaign_id = cp.campaign_id
    WHERE sa.campaign_id IS NOT NULL OR {idle_sql}"""
        idle_spend_params = [*spend_params, *idle_params]  # the SELECT's, then the idle scope's
        sessions_sql = "COALESCE(sa.sessions, 0) AS sessions"
        orders_sql = "COALESCE(sa.orders, 0) AS orders"
        revenue_sql = "COALESCE(sa.revenue, 0.0) AS revenue"
        # No sessions, no rate: NULL, never 0%.
        conversion_sql = "100.0 * sa.orders / NULLIF(sa.sessions, 0) AS conversion_pct"
    else:
        join_sql = """FROM session_agg AS sa
    INNER JOIN vw_campaign_performance AS cp
        ON cp.campaign_id = sa.campaign_id"""
        idle_spend_params = list(spend_params)
        sessions_sql, orders_sql, revenue_sql = "sa.sessions", "sa.orders", "sa.revenue"
        conversion_sql = (
            "COALESCE(100.0 * sa.orders / NULLIF(sa.sessions, 0), 0.0) AS conversion_pct"
        )

    sql = f"""
WITH session_agg AS (
    SELECT
        campaign_id,
        CAST(COUNT(session_id) AS BIGINT) AS sessions,
        CAST(COUNT(order_id) AS BIGINT) AS orders,
        COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue
    FROM vw_sessions
    {where_sql}
    GROUP BY campaign_id
),
campaign_metrics AS (
    SELECT
        cp.campaign_id,
        cp.campaign_name,
        cp.channel,
        cp.start_date,
        cp.end_date,
        {sessions_sql},
        {orders_sql},
        {conversion_sql},
        {spend_expr} AS spend,
        {revenue_sql}
    {join_sql}
)
SELECT
    campaign_id,
    campaign_name,
    channel,
    start_date,
    end_date,
    sessions,
    orders,
    conversion_pct,
    spend,
    revenue,
    CASE WHEN spend > 0 THEN (revenue - spend) / spend ELSE 0.0 END AS roi
FROM campaign_metrics
ORDER BY conversion_pct DESC NULLS LAST, campaign_id ASC
"""
    return _run_query(
        conn,
        "Campaign leaderboard",
        sql,
        [*session_params, *idle_spend_params],
    )


def get_campaign_conversion_clusters(
    conn: duckdb.DuckDBPyConnection, filters: Any = None
) -> QueryResult:
    """Sessions and orders per campaign and customer, for cluster-robust campaign conversion.

    A known customer's sessions in one campaign form one row; every anonymous session (no
    ``customer_id``) is its own row with a null ``customer_id`` (a singleton cluster). A customer
    reached through several campaigns has one row in each, so a test of one campaign against the
    others can share the customer as a cluster. Same filters as ``get_campaigns``.
    Columns: ``campaign_id``, ``customer_id`` (nullable), ``sessions``, ``orders``.
    """
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=["campaign_id IS NOT NULL"],
    )
    sql = f"""
SELECT
    campaign_id,
    customer_id,
    CAST(COUNT(session_id) AS BIGINT) AS sessions,
    CAST(COUNT(order_id) AS BIGINT) AS orders
FROM vw_sessions
{where_sql}
GROUP BY campaign_id, customer_id, CASE WHEN customer_id IS NULL THEN session_id END
ORDER BY campaign_id, customer_id NULLS LAST, MIN(session_id)
"""
    return _run_query(conn, "Sessions and orders per campaign and customer", sql, params)


# --- AOV & promo queries --------------------------------------------------------------------


def get_aov_quarters(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    periods: Sequence[str] | None = ("2026-Q2", "2026-Q3"),
) -> QueryResult:
    """Return quarterly order counts, revenue, mean and median order values (USD).

    Parameters
    ----------
    periods:
        Quarter labels (``"YYYY-Q#"``) to include. Defaults to ``("2026-Q2", "2026-Q3")``.
        Pass ``None`` for all quarters in the filtered range.

    Frame columns:
    - ``period`` (str): ``"YYYY-Q#"`` label.
    - ``orders`` (int)
    - ``revenue`` (float): total gross revenue in USD.
    - ``mean_order_value`` (float): mean ``gross_revenue`` in USD.
    - ``median_order_value`` (float): median ``gross_revenue`` in USD.
    """
    extra_conds = ["order_id IS NOT NULL"]
    extra_params: list[Any] = []
    if periods is not None:
        validated = _validate_quarters(periods)
        placeholders = ", ".join("?" for _ in validated)
        extra_conds.append(f"quarter IN ({placeholders})")
        extra_params.extend(validated)

    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=extra_conds,
        extra_params=extra_params,
    )
    sql = f"""
SELECT
    quarter AS period,
    CAST(COUNT(order_id) AS BIGINT) AS orders,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,
    AVG(CAST(gross_revenue AS DOUBLE)) AS mean_order_value,
    MEDIAN(CAST(gross_revenue AS DOUBLE)) AS median_order_value
FROM vw_sessions
{where_sql}
GROUP BY quarter
ORDER BY quarter
"""
    return _run_query(conn, "Quarterly AOV summary", sql, params)


def get_order_values(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    periods: Sequence[str] | None = ("2026-Q2", "2026-Q3"),
) -> QueryResult:
    """Return per-order values and wholesale flags for quarterly AOV overlays.

    Parameters
    ----------
    periods:
        Quarter labels (``"YYYY-Q#"``) to include. Defaults to ``("2026-Q2", "2026-Q3")``.
        Pass ``None`` for all quarters in the filtered range.

    Frame columns (one row per matching order):
    - ``order_id`` (int)
    - ``period`` (str): quarter label ``"YYYY-Q#"``.
    - ``month`` (str): ``"YYYY-MM"``.
    - ``date`` (date)
    - ``gross_revenue`` (float): USD.
    - ``net_margin`` (float): USD.
    - ``is_wholesale`` (bool)
    - ``promo_code`` (str | None)
    - ``promo`` (bool): ``True`` iff ``promo_code == 'SAVE20'``.
    """
    extra_conds = ["order_id IS NOT NULL"]
    extra_params: list[Any] = []
    if periods is not None:
        validated = _validate_quarters(periods)
        placeholders = ", ".join("?" for _ in validated)
        extra_conds.append(f"quarter IN ({placeholders})")
        extra_params.extend(validated)

    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=extra_conds,
        extra_params=extra_params,
    )
    sql = f"""
SELECT
    order_id,
    quarter AS period,
    strftime(month, '%Y-%m') AS month,
    date,
    CAST(gross_revenue AS DOUBLE) AS gross_revenue,
    CAST(net_margin AS DOUBLE) AS net_margin,
    is_wholesale,
    promo_code,
    COALESCE(promo_code = 'SAVE20', FALSE) AS promo
FROM vw_sessions
{where_sql}
ORDER BY quarter, order_id
"""
    return _run_query(conn, "Order values by quarter", sql, params)


def get_promo_summary(conn: duckdb.DuckDBPyConnection, filters: Any = None) -> QueryResult:
    """Return SAVE20 vs non-promo customer LTV and order net-margin comparison.

    Follows ``docs/contracts/DATA_SPEC.md`` T5 and ``frontend/src/mocks/dashboard-chart-aov.json``:
    - ``customers`` and ``mean_ltv`` group purchasing customers by whether they placed at least
      one ``SAVE20`` order within the filtered orders.
    - ``orders`` and ``mean_net_margin`` group orders by whether the order used ``SAVE20``.

    Frame columns (up to 2 rows: ``"SAVE20"`` then ``"No promo"``):
    - ``group`` (str): ``"SAVE20"`` or ``"No promo"``.
    - ``customers`` (int): distinct purchasing customers in that group.
    - ``orders`` (int): order count in that group.
    - ``mean_ltv`` (float): mean customer lifetime gross revenue (within filters) in USD.
    - ``mean_net_margin`` (float): mean per-order net margin in USD.
    """
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=["order_id IS NOT NULL"],
    )
    sql = f"""
WITH filtered_orders AS (
    SELECT
        order_id,
        customer_id,
        CAST(gross_revenue AS DOUBLE) AS gross_revenue,
        CAST(net_margin AS DOUBLE) AS net_margin,
        COALESCE(promo_code = 'SAVE20', FALSE) AS is_promo
    FROM vw_sessions
    {where_sql}
),
customer_ltv AS (
    SELECT
        customer_id,
        BOOL_OR(is_promo) AS used_promo,
        SUM(gross_revenue) AS ltv
    FROM filtered_orders
    GROUP BY customer_id
),
customer_agg AS (
    SELECT
        CASE WHEN used_promo THEN 'SAVE20' ELSE 'No promo' END AS grp,
        CAST(COUNT(*) AS BIGINT) AS customers,
        AVG(ltv) AS mean_ltv
    FROM customer_ltv
    GROUP BY used_promo
),
order_agg AS (
    SELECT
        CASE WHEN is_promo THEN 'SAVE20' ELSE 'No promo' END AS grp,
        CAST(COUNT(*) AS BIGINT) AS orders,
        AVG(net_margin) AS mean_net_margin
    FROM filtered_orders
    GROUP BY is_promo
)
SELECT
    COALESCE(c.grp, o.grp) AS "group",
    COALESCE(c.customers, 0) AS customers,
    COALESCE(o.orders, 0) AS orders,
    COALESCE(c.mean_ltv, 0.0) AS mean_ltv,
    COALESCE(o.mean_net_margin, 0.0) AS mean_net_margin
FROM customer_agg AS c
FULL OUTER JOIN order_agg AS o
    ON o.grp = c.grp
ORDER BY CASE WHEN COALESCE(c.grp, o.grp) = 'SAVE20' THEN 0 ELSE 1 END
"""
    return _run_query(conn, "Promo vs non-promo LTV and margin", sql, params)


# --- Stat Lab cohort & module frame queries -------------------------------------------------


def get_session_cohort(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    columns: Sequence[str] | None = None,
) -> QueryResult:
    """Return a session-grain cohort frame restricted to :data:`SESSION_COHORT_COLUMNS`.

    Columns (all returned when ``columns=None``):
    ``session_id``, ``date``, ``month`` (``"YYYY-MM"``), ``quarter`` (``"YYYY-Q#"``),
    ``channel``, ``region``, ``device``, ``tier``, ``tenure_days``, ``campaign_name``,
    ``promo`` (``"SAVE20"``/``"none"``), ``promo_flag`` (bool), ``checkout_latency_ms`` (ms),
    ``converted`` (bool).
    """
    selected = SESSION_COHORT_COLUMNS if columns is None else tuple(dict.fromkeys(columns))
    if not selected:
        raise ValueError("columns must be non-empty when provided")
    unknown = [col for col in selected if col not in _SESSION_COHORT_COL_SQL]
    if unknown:
        raise ValueError(
            f"Unsupported session cohort column(s): {', '.join(repr(c) for c in unknown)}"
        )

    select_list = ",\n    ".join(_SESSION_COHORT_COL_SQL[col] for col in selected)
    where_sql, params = build_filter_clause(filters)
    sql = f"""
SELECT
    {select_list}
FROM vw_sessions
{where_sql}
ORDER BY session_id
"""
    return _run_query(conn, "Session-grain cohort", sql, params)


def get_order_cohort(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    columns: Sequence[str] | None = None,
) -> QueryResult:
    """Return an order-grain cohort frame restricted to :data:`ORDER_COHORT_COLUMNS`.

    Columns (all returned when ``columns=None``):
    ``order_id``, ``session_id``, ``customer_id``, ``date``, ``month`` (``"YYYY-MM"``),
    ``quarter`` (``"YYYY-Q#"``), ``channel``, ``region``, ``device``, ``tier``,
    ``tenure_days``, ``campaign_name``, ``promo`` (``"SAVE20"``/``"none"``),
    ``promo_flag`` (bool), ``is_wholesale`` (bool), ``gross_revenue`` (USD),
    ``net_margin`` (USD).
    """
    selected = ORDER_COHORT_COLUMNS if columns is None else tuple(dict.fromkeys(columns))
    if not selected:
        raise ValueError("columns must be non-empty when provided")
    unknown = [col for col in selected if col not in _ORDER_COHORT_COL_SQL]
    if unknown:
        raise ValueError(
            f"Unsupported order cohort column(s): {', '.join(repr(c) for c in unknown)}"
        )

    select_list = ",\n    ".join(_ORDER_COHORT_COL_SQL[col] for col in selected)
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=["order_id IS NOT NULL"],
    )
    sql = f"""
SELECT
    {select_list}
FROM vw_sessions
{where_sql}
ORDER BY order_id
"""
    return _run_query(conn, "Order-grain cohort", sql, params)


def get_hypothesis_frame(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    metric: str,
    group_by: str,
    groups: Sequence[str] | None = None,
) -> QueryResult:
    """Return ``(group, value)`` rows for ``POST /api/statlab/hypothesis``.

    Validates ``metric`` against :data:`HYPOTHESIS_METRICS` and ``group_by`` against
    :data:`HYPOTHESIS_GROUP_BY` (raises :class:`ValueError` otherwise). Automatically selects
    session grain for ``converted`` / ``checkout_latency_ms`` and order grain for
    ``gross_revenue`` / ``net_margin``. Rows with a ``NULL`` group value are excluded.

    Frame columns:
    - ``group`` (str): group label (e.g. ``"2026-10"``, ``"2026-Q3"``, ``"SAVE20"``).
    - ``value`` (int | float): ``0``/``1`` for ``converted``, milliseconds for
      ``checkout_latency_ms``, USD for ``gross_revenue`` / ``net_margin``.
    """
    if metric not in HYPOTHESIS_METRICS:
        raise ValueError(
            f"Unsupported hypothesis metric {metric!r}; allowed: {', '.join(HYPOTHESIS_METRICS)}"
        )
    if group_by not in _GROUP_BY_SQL:
        raise ValueError(
            f"Unsupported hypothesis group_by {group_by!r}; "
            f"allowed: {', '.join(HYPOTHESIS_GROUP_BY)}"
        )
    group_pair: list[str] | None = None
    if groups is not None:
        if isinstance(groups, (str, bytes)) or len(groups) != 2:
            raise ValueError("groups must be a 2-element sequence when provided")
        group_pair = [str(groups[0]), str(groups[1])]

    grain = HYPOTHESIS_METRICS[metric]
    group_expr = _GROUP_BY_SQL[group_by]
    metric_expr = _HYPOTHESIS_METRIC_SQL[metric]

    extra_conds: list[str] = []
    extra_params: list[Any] = []
    if grain == "order":
        extra_conds.append("order_id IS NOT NULL")
    extra_conds.append(f"({group_expr}) IS NOT NULL")
    if group_pair is not None:
        extra_conds.append(f"({group_expr}) IN (?, ?)")
        extra_params.extend(group_pair)

    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=extra_conds,
        extra_params=extra_params,
    )
    order_col = "order_id" if grain == "order" else "session_id"
    sql = f"""
SELECT
    {group_expr} AS "group",
    {metric_expr} AS value
FROM vw_sessions
{where_sql}
ORDER BY {order_col}
"""
    return _run_query(conn, f"Hypothesis cohort: {metric} by {group_by}", sql, params)


def get_regression_frame(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    outcome: str,
    predictors: Sequence[str],
    controls: Sequence[str] = (),
    family: str,
) -> QueryResult:
    """Return a modeling frame ready for ``services.modeling.naive_vs_adjusted``.

    Enforces ``API.md`` Pin §3:
    - ``outcome`` in :data:`REGRESSION_OUTCOMES` and ``family`` matches the outcome's allowed
      family (``ols`` for ``net_margin``/``gross_revenue``; ``logit`` for ``converted``).
    - ``predictors`` non-empty; every feature in ``predictors`` and ``controls`` is whitelisted
      for that outcome's grain (``promo`` and ``is_wholesale`` are order-grain only).
    - ``promo`` is emitted as boolean (``SAVE20 = True``) so ``modeling.naive_vs_adjusted``
      produces the term ``"promo"``.
    """
    if outcome not in REGRESSION_OUTCOMES:
        raise ValueError(
            f"Unsupported regression outcome {outcome!r}; allowed: {', '.join(REGRESSION_OUTCOMES)}"
        )
    grain, expected_family = REGRESSION_OUTCOMES[outcome]
    if family != expected_family:
        raise ValueError(f"Outcome {outcome!r} requires family={expected_family!r}, got {family!r}")
    if not predictors:
        raise ValueError("predictors must be non-empty")

    allowed_features = (
        REGRESSION_ORDER_FEATURES if grain == "order" else REGRESSION_SESSION_FEATURES
    )
    allowed_set = set(allowed_features)
    for role, names in (("predictor", predictors), ("control", controls)):
        bad = [name for name in names if name not in allowed_set]
        if bad:
            raise ValueError(
                f"Unsupported {role}(s) for {outcome!r}: {', '.join(repr(b) for b in bad)}; "
                f"allowed: {', '.join(allowed_features)}"
            )

    selected = list(dict.fromkeys([outcome, *predictors, *controls]))
    select_list = ",\n    ".join(_REGRESSION_COL_SQL[col] for col in selected)
    extra_conds = ["order_id IS NOT NULL"] if grain == "order" else []
    order_col = "order_id" if grain == "order" else "session_id"
    where_sql, params = build_filter_clause(filters, extra_conditions=extra_conds)
    sql = f"""
SELECT
    {select_list}
FROM vw_sessions
{where_sql}
ORDER BY {order_col}
"""
    return _run_query(conn, f"Regression frame: {outcome} ({family})", sql, params)


# Per-customer regression (L-LAB-DRIVER, API.md Wave 5 pin 7 `outcome_basis: per_customer`).
REGRESSION_CUSTOMER_FEATURES: tuple[str, ...] = (
    "promo",
    "tenure_days",
    "tier",
    "region",
    "is_wholesale",
)
_CUSTOMER_OUTCOME_SQL: dict[str, str] = {
    "net_margin": "CAST(COALESCE(SUM(CAST(net_margin AS DOUBLE)), 0) AS DOUBLE) AS net_margin",
    "gross_revenue": (
        "CAST(COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0) AS DOUBLE) AS gross_revenue"
    ),
}


def get_customer_outcome_frame(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    outcome: str,
) -> QueryResult:
    """Return one row per identified customer with a session in the filtered window.

    The outcome is the customer's total over their orders in those sessions, **zero** for a
    customer who did not buy, so the model is not limited to buyers.

    Frame columns: ``customer_id`` (int), ``<outcome>`` (float, USD: ``net_margin`` or
    ``gross_revenue``), ``promo`` (bool, at least one SAVE20 order), ``promo_gross`` (float, USD,
    gross revenue of the SAVE20 orders), ``orders`` (int), ``tenure_days`` (int), ``tier``,
    ``region`` (str) and ``is_wholesale`` (bool).
    """
    if outcome not in _CUSTOMER_OUTCOME_SQL:
        raise ValueError(
            f"outcome_basis 'per_customer' supports {', '.join(_CUSTOMER_OUTCOME_SQL)}, "
            f"not {outcome!r}"
        )
    where_sql, params = build_filter_clause(filters, extra_conditions=["customer_id IS NOT NULL"])
    sql = f"""
SELECT
    customer_id,
    {_CUSTOMER_OUTCOME_SQL[outcome]},
    COALESCE(BOOL_OR(promo_code = 'SAVE20'), FALSE) AS promo,
    CAST(COALESCE(SUM(CASE WHEN promo_code = 'SAVE20' THEN gross_revenue END), 0) AS DOUBLE)
        AS promo_gross,
    COUNT(order_id) AS orders,
    MIN(tenure_days) AS tenure_days,
    MIN(tier) AS tier,
    MIN(region) AS region,
    BOOL_OR(is_wholesale) AS is_wholesale
FROM vw_sessions
{where_sql}
GROUP BY customer_id
ORDER BY customer_id
"""
    return _run_query(conn, f"Regression frame: {outcome} per customer", sql, params)


def get_distribution_frame(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    metric: str,
) -> QueryResult:
    """Return ``(id, value)`` rows for ``POST /api/statlab/distribution``.

    Validates ``metric`` against :data:`DISTRIBUTION_METRICS` (``gross_revenue``,
    ``net_margin``, ``checkout_latency_ms``). Raises :class:`ValueError` otherwise.

    Frame columns:
    - ``id`` (int): ``order_id`` for order-grain metrics, ``session_id`` for
      ``checkout_latency_ms``.
    - ``value`` (float): USD for ``gross_revenue``/``net_margin``, milliseconds for
      ``checkout_latency_ms``.
    """
    if metric not in DISTRIBUTION_METRICS:
        raise ValueError(
            f"Unsupported distribution metric {metric!r}; "
            f"allowed: {', '.join(DISTRIBUTION_METRICS)}"
        )
    grain = DISTRIBUTION_METRICS[metric]
    id_col = "order_id" if grain == "order" else "session_id"
    metric_expr = _DISTRIBUTION_COL_SQL[metric]
    extra_conds = ["order_id IS NOT NULL"] if grain == "order" else []
    where_sql, params = build_filter_clause(filters, extra_conditions=extra_conds)
    sql = f"""
SELECT
    {id_col} AS id,
    {metric_expr} AS value
FROM vw_sessions
{where_sql}
ORDER BY {id_col}
"""
    return _run_query(conn, f"Distribution values: {metric}", sql, params)


# --- Blindspot audit queries (loaded from sql/03_audit_queries.sql) -------------------------


@functools.lru_cache(maxsize=1)
def load_audit_queries() -> dict[str, tuple[str, str]]:
    """Load named audit queries from ``sql/03_audit_queries.sql`` using Python file I/O.

    Returns a mapping ``{name: (label, sql_template)}``. Uses Python file I/O rather than
    DuckDB filesystem functions because read-only connections disable external access.
    """
    text = AUDIT_QUERIES_PATH.read_text(encoding="utf-8")
    queries: dict[str, tuple[str, str]] = {}
    current_name: str | None = None
    current_label: str | None = None
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_name, current_label, current_lines
        if current_name is None:
            return
        body = "\n".join(current_lines).strip().rstrip(";").strip()
        if not body:
            raise ValueError(f"Audit query {current_name!r} has an empty SQL body")
        queries[current_name] = (current_label or current_name, body)
        current_name = None
        current_label = None
        current_lines = []

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("-- name:"):
            flush()
            current_name = stripped.removeprefix("-- name:").strip()
            if not current_name:
                raise ValueError("Encountered empty '-- name:' header in 03_audit_queries.sql")
            if current_name in queries:
                raise ValueError(f"Duplicate audit query name {current_name!r}")
        elif current_name is not None and stripped.startswith("-- label:"):
            current_label = stripped.removeprefix("-- label:").strip()
        elif current_name is not None:
            current_lines.append(line)

    flush()
    return queries


def list_audit_queries() -> tuple[str, ...]:
    """Return the tuple of whitelisted named audit query IDs in ``sql/03_audit_queries.sql``."""
    return tuple(load_audit_queries())


def run_audit_query(
    conn: duckdb.DuckDBPyConnection,
    name: str,
    filters: Any = None,
) -> QueryResult:
    """Execute a whitelisted named audit query from ``sql/03_audit_queries.sql`` with filters.

    Raises :class:`ValueError` if ``name`` is not defined in ``sql/03_audit_queries.sql`` or
    if ``filters`` is invalid (e.g. ``date_from > date_to``).
    """
    catalog = load_audit_queries()
    if name not in catalog:
        raise ValueError(f"Unknown audit query {name!r}; allowed: {', '.join(sorted(catalog))}")
    label, template = catalog[name]

    has_where_marker = "/* WHERE */" in template
    has_and_marker = "/* AND_FILTERS */" in template
    if has_where_marker and has_and_marker:
        raise ValueError(f"Audit query {name!r} must use at most one filter marker")

    if has_where_marker:
        where_sql, params = build_filter_clause(filters, include_where=True)
        sql = template.replace("/* WHERE */", where_sql)
    elif has_and_marker:
        pred_sql, params = build_filter_clause(filters, include_where=False)
        replacement = f"AND {pred_sql}" if pred_sql else ""
        sql = template.replace("/* AND_FILTERS */", replacement)
    else:
        _extract_filters(filters)
        sql, params = template, []

    # Collapse blank lines left behind when a filter marker expands to "".
    sql = "\n".join(line for line in sql.splitlines() if line.strip())
    return _run_query(conn, label, sql, params)


def get_promo_share_by_tier(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
) -> QueryResult:
    """Return SAVE20 order share per customer tier (via ``promo_share_by_tier`` audit query).

    Frame columns: ``tier`` (str), ``orders`` (int), ``promo_orders`` (int),
    ``promo_share_pct`` (float, percent).
    """
    return run_audit_query(conn, "promo_share_by_tier", filters)


def get_wholesale_quarter_summary(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
) -> QueryResult:
    """Return per-quarter wholesale vs retail AOV summary (via ``wholesale_quarter_summary``).

    Frame columns: ``quarter`` (str), ``total_orders`` (int), ``wholesale_orders`` (int),
    ``total_revenue`` (float, USD), ``wholesale_revenue`` (float, USD),
    ``wholesale_revenue_share_pct`` (float, percent), ``mean_all`` (float, USD),
    ``median_all`` (float, USD), ``mean_excl_wholesale`` (float, USD).
    """
    return run_audit_query(conn, "wholesale_quarter_summary", filters)


# --- Wave 6 Insights queries (L-INSIGHTS, additive) ----------------------------------------

INSIGHTS_DIMENSIONS: tuple[str, ...] = ("channel", "device", "region", "tier")

_INSIGHTS_DIM_SQL: dict[str, str] = {
    "channel": "COALESCE(CAST(channel AS VARCHAR), 'Unknown')",
    "device": "COALESCE(CAST(device AS VARCHAR), 'Unknown')",
    "region": "COALESCE(CAST(region AS VARCHAR), 'Unknown')",
    "tier": "COALESCE(CAST(tier AS VARCHAR), 'Anonymous')",
}

_INSIGHTS_CONTINUOUS_SQL: dict[str, tuple[str, str]] = {
    "aov": ("CAST(gross_revenue AS DOUBLE)", "order"),
    "gross_revenue": ("CAST(gross_revenue AS DOUBLE)", "order"),
    "net_margin": ("CAST(net_margin AS DOUBLE)", "order"),
    "checkout_latency_ms": ("CAST(checkout_latency_ms AS DOUBLE)", "session"),
}


def get_dimension_period_binary(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    dimension: str,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
) -> QueryResult:
    """Return ``(segment, period_tag, n, successes)`` for conversion over two date windows."""
    if dimension not in _INSIGHTS_DIM_SQL:
        raise ValueError(
            f"Unsupported root-cause dimension {dimension!r}; "
            f"allowed: {', '.join(INSIGHTS_DIMENSIONS)}"
        )
    dim_expr = _INSIGHTS_DIM_SQL[dimension]
    window_pred = (
        "((date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)) "
        "OR (date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)))"
    )
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=[window_pred],
        extra_params=[
            prev_start.isoformat(),
            prev_end.isoformat(),
            curr_start.isoformat(),
            curr_end.isoformat(),
        ],
    )
    period_case = (
        "CASE WHEN date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) "
        "THEN 'current' ELSE 'previous' END"
    )
    sql = f"""
SELECT
    {dim_expr} AS segment,
    {period_case} AS period_tag,
    CAST(COUNT(session_id) AS BIGINT) AS n,
    CAST(SUM(CASE WHEN converted THEN 1 ELSE 0 END) AS BIGINT) AS successes
FROM vw_sessions
{where_sql}
GROUP BY 1, 2
ORDER BY 1, 2
"""
    return _run_query(
        conn,
        f"Rate vs mix by {dimension}",
        sql,
        [curr_start.isoformat(), curr_end.isoformat(), *params],
    )


def get_dimension_period_continuous(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    metric: str,
    dimension: str,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
) -> QueryResult:
    """Return ``(segment, period_tag, n, mean_val, var_val, total_val)`` for a continuous metric."""
    if dimension not in _INSIGHTS_DIM_SQL:
        raise ValueError(
            f"Unsupported root-cause dimension {dimension!r}; "
            f"allowed: {', '.join(INSIGHTS_DIMENSIONS)}"
        )
    if metric not in _INSIGHTS_CONTINUOUS_SQL:
        raise ValueError(
            f"Unsupported continuous metric {metric!r}; "
            f"allowed: {', '.join(_INSIGHTS_CONTINUOUS_SQL)}"
        )
    dim_expr = _INSIGHTS_DIM_SQL[dimension]
    metric_expr, grain = _INSIGHTS_CONTINUOUS_SQL[metric]
    extra_conds = [
        f"({metric_expr}) IS NOT NULL",
        "((date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)) "
        "OR (date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)))",
    ]
    if grain == "order":
        extra_conds.insert(0, "order_id IS NOT NULL")
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=extra_conds,
        extra_params=[
            prev_start.isoformat(),
            prev_end.isoformat(),
            curr_start.isoformat(),
            curr_end.isoformat(),
        ],
    )
    period_case = (
        "CASE WHEN date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) "
        "THEN 'current' ELSE 'previous' END"
    )
    sql = f"""
SELECT
    {dim_expr} AS segment,
    {period_case} AS period_tag,
    CAST(COUNT(*) AS BIGINT) AS n,
    AVG({metric_expr}) AS mean_val,
    COALESCE(VAR_SAMP({metric_expr}), 0.0) AS var_val,
    COALESCE(SUM({metric_expr}), 0.0) AS total_val
FROM vw_sessions
{where_sql}
GROUP BY 1, 2
ORDER BY 1, 2
"""
    return _run_query(
        conn,
        f"{metric} rate vs mix by {dimension}",
        sql,
        [curr_start.isoformat(), curr_end.isoformat(), *params],
    )


def get_window_conversion_clusters(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
) -> QueryResult:
    """Customer-clustered conversion counts for any two date windows."""
    window_pred = (
        "((date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)) "
        "OR (date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)))"
    )
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=[window_pred],
        extra_params=[
            prev_start.isoformat(),
            prev_end.isoformat(),
            curr_start.isoformat(),
            curr_end.isoformat(),
        ],
    )
    period_case = (
        "CASE WHEN date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) "
        "THEN 'current' ELSE 'previous' END"
    )
    sql = f"""
SELECT
    {period_case} AS period_tag,
    customer_id,
    CAST(COUNT(session_id) AS BIGINT) AS sessions,
    CAST(COUNT(order_id) AS BIGINT) AS orders
FROM vw_sessions
{where_sql}
GROUP BY 1, customer_id, CASE WHEN customer_id IS NULL THEN session_id END
ORDER BY 1, customer_id NULLS LAST
"""
    return _run_query(
        conn,
        "Customer-clustered conversion over comparison window",
        sql,
        [curr_start.isoformat(), curr_end.isoformat(), *params],
    )


def get_window_orders(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
) -> QueryResult:
    """Orders with gross_revenue, net_margin and wholesale flag across two windows."""
    window_pred = (
        "((date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)) "
        "OR (date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)))"
    )
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=["order_id IS NOT NULL", window_pred],
        extra_params=[
            prev_start.isoformat(),
            prev_end.isoformat(),
            curr_start.isoformat(),
            curr_end.isoformat(),
        ],
    )
    period_case = (
        "CASE WHEN date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) "
        "THEN 'current' ELSE 'previous' END"
    )
    sql = f"""
SELECT
    {period_case} AS period_tag,
    CAST(gross_revenue AS DOUBLE) AS gross_revenue,
    CAST(net_margin AS DOUBLE) AS net_margin,
    COALESCE(is_wholesale, FALSE) AS is_wholesale
FROM vw_sessions
{where_sql}
ORDER BY 1, order_id
"""
    return _run_query(
        conn,
        "Order values over comparison window",
        sql,
        [curr_start.isoformat(), curr_end.isoformat(), *params],
    )


def get_window_daily_flows(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
) -> QueryResult:
    """Daily sessions, orders, revenue and net_margin across two comparison windows."""
    window_pred = (
        "((date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)) "
        "OR (date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)))"
    )
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=[window_pred],
        extra_params=[
            prev_start.isoformat(),
            prev_end.isoformat(),
            curr_start.isoformat(),
            curr_end.isoformat(),
        ],
    )
    sql = f"""
SELECT
    date,
    CAST(COUNT(session_id) AS DOUBLE) AS sessions,
    CAST(COUNT(order_id) AS DOUBLE) AS orders,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,
    COALESCE(SUM(CAST(net_margin AS DOUBLE)), 0.0) AS net_margin
FROM vw_sessions
{where_sql}
GROUP BY date
ORDER BY date
"""
    return _run_query(conn, "Daily KPI flows over comparison window", sql, params)


def get_window_summary(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
) -> QueryResult:
    """Overall summary of sessions, orders, revenue, net_margin across two windows."""
    window_pred = (
        "((date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)) "
        "OR (date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)))"
    )
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=[window_pred],
        extra_params=[
            prev_start.isoformat(),
            prev_end.isoformat(),
            curr_start.isoformat(),
            curr_end.isoformat(),
        ],
    )
    period_case = (
        "CASE WHEN date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) "
        "THEN 'current' ELSE 'previous' END"
    )
    sql = f"""
SELECT
    {period_case} AS period_tag,
    CAST(COUNT(session_id) AS BIGINT) AS sessions,
    CAST(COUNT(order_id) AS BIGINT) AS orders,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,
    COALESCE(SUM(CAST(net_margin AS DOUBLE)), 0.0) AS net_margin,
    AVG(CAST(checkout_latency_ms AS DOUBLE)) AS mean_latency
FROM vw_sessions
{where_sql}
GROUP BY 1
ORDER BY 1
"""
    return _run_query(
        conn,
        "Comparison window summary",
        sql,
        [curr_start.isoformat(), curr_end.isoformat(), *params],
    )


# --- Wave 6 L-VIZ additive query helpers ----------------------------------------------------

_SPLIT_BY_COLS: frozenset[str] = frozenset({"device", "region"})


def get_monthly_kpis_split(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    split_by: str,
) -> QueryResult:
    """Return monthly KPIs faceted by ``device`` or ``region`` for trend small multiples."""
    if split_by not in _SPLIT_BY_COLS:
        raise ValueError(f"Unsupported split_by dimension {split_by!r}; expected device or region")
    where_sql, params = build_filter_clause(filters)
    sql = f"""
SELECT
    {split_by} AS group_val,
    month,
    strftime(month, '%Y-%m') AS period,
    CAST(COUNT(session_id) AS BIGINT) AS sessions,
    CAST(COUNT(order_id) AS BIGINT) AS orders,
    COALESCE(100.0 * COUNT(order_id) / NULLIF(COUNT(session_id), 0), 0.0) AS conversion_pct,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)) / NULLIF(COUNT(order_id), 0), 0.0) AS aov,
    COALESCE(SUM(CAST(net_margin AS DOUBLE)), 0.0) AS net_margin
FROM vw_sessions
{where_sql}
GROUP BY {split_by}, month
ORDER BY {split_by} ASC, month ASC
"""
    return _run_query(conn, f"Monthly trend split by {split_by}", sql, params)


def get_monthly_kpi_sparklines(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
) -> QueryResult:
    """Return monthly KPI series for sparklines, using retail AOV to match the AOV tile."""
    where_sql, params = build_filter_clause(filters)
    sql = f"""
SELECT
    month,
    strftime(month, '%Y-%m') AS period,
    CAST(COUNT(session_id) AS DOUBLE) AS sessions,
    COALESCE(100.0 * COUNT(order_id) / NULLIF(COUNT(session_id), 0), 0.0) AS conversion_pct,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,
    COALESCE(
        AVG(CAST(gross_revenue AS DOUBLE)) FILTER (WHERE order_id IS NOT NULL AND NOT is_wholesale),
        0.0
    ) AS retail_aov,
    COALESCE(SUM(CAST(net_margin AS DOUBLE)), 0.0) AS net_margin
FROM vw_sessions
{where_sql}
GROUP BY month
ORDER BY month
"""
    return _run_query(conn, "Monthly KPI sparklines", sql, params)


def _month_overlap_share(
    month_col: str,
    date_from: dt.date | None,
    date_to: dt.date | None,
) -> tuple[str, list[Any]]:
    """SQL fraction (0..1) of the calendar month starting at ``month_col`` inside the filter.

    ``(days of the month within [date_from, date_to]) / (days in the month)``. With no bounds, or
    when the bounds cover the whole month, the share is exactly 1, so whole-month ranges keep
    their full monthly spend. Returns ``(sql, params)`` with one ``?`` per bound that is set.
    """
    if date_from is None and date_to is None:
        return "1.0", []
    params: list[Any] = []
    if date_from is not None:
        lo = f"GREATEST({month_col}, CAST(? AS DATE))"
        params.append(date_from.isoformat())
    else:
        lo = month_col
    month_end = f"last_day({month_col})"
    if date_to is not None:
        hi = f"LEAST({month_end}, CAST(? AS DATE))"
        params.append(date_to.isoformat())
    else:
        hi = month_end
    sql = (
        f"(GREATEST(0, date_diff('day', {lo}, {hi}) + 1) "
        f"/ (date_diff('day', {month_col}, {month_end}) + 1.0))"
    )
    return sql, params


def get_channel_economics_summary(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
) -> QueryResult:
    """Return per-channel sessions, orders, spend, revenue, and net margin."""
    where_sql, session_params = build_filter_clause(filters)
    date_from, date_to, channels, _regions, _devices, _tiers = _extract_filters(filters)

    spend_conds: list[str] = []
    spend_params: list[Any] = []
    if date_from is not None:
        spend_conds.append("month >= CAST(date_trunc('month', CAST(? AS DATE)) AS DATE)")
        spend_params.append(date_from.isoformat())
    if date_to is not None:
        spend_conds.append("month <= CAST(date_trunc('month', CAST(? AS DATE)) AS DATE)")
        spend_params.append(date_to.isoformat())
    if channels:
        placeholders = ", ".join("?" for _ in channels)
        spend_conds.append(f"channel IN ({placeholders})")
        spend_params.extend(channels)
    spend_where = f"WHERE {' AND '.join(spend_conds)}" if spend_conds else ""
    # Monthly spend is pro-rated by the days of each month inside [date_from, date_to].
    share_sql, share_params = _month_overlap_share("month", date_from, date_to)

    sql = f"""
WITH session_agg AS (
    SELECT
        channel,
        CAST(COUNT(session_id) AS BIGINT) AS sessions,
        CAST(COUNT(order_id) AS BIGINT) AS orders,
        COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,
        COALESCE(SUM(CAST(net_margin AS DOUBLE)), 0.0) AS net_margin
    FROM vw_sessions
    {where_sql}
    GROUP BY channel
),
spend_agg AS (
    SELECT
        channel,
        COALESCE(SUM(CAST(spend AS DOUBLE) * {share_sql}), 0.0) AS spend
    FROM vw_channel_funnel
    {spend_where}
    GROUP BY channel
)
SELECT
    sa.channel,
    sa.sessions,
    sa.orders,
    COALESCE(sp.spend, 0.0) AS spend,
    sa.revenue,
    sa.net_margin
FROM session_agg AS sa
LEFT JOIN spend_agg AS sp
    ON sp.channel = sa.channel
ORDER BY COALESCE(sp.spend, 0.0) DESC, sa.revenue DESC, sa.channel ASC
"""
    return _run_query(
        conn,
        "Channel economics summary",
        sql,
        [*session_params, *share_params, *spend_params],
    )


def get_campaign_economics_summary(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
) -> QueryResult:
    """Return per-campaign sessions, orders, spend, revenue, and net margin.

    A campaign that spent in the window but had no sessions in it still gets a row (zero
    sessions, orders, revenue and margin), so the spend is not lost; see ``_idle_campaign_scope``
    for when a campaign qualifies.
    """
    where_sql, session_params = build_filter_clause(
        filters,
        extra_conditions=["campaign_id IS NOT NULL"],
    )
    date_from, date_to, _channels, _regions, _devices, _tiers = _extract_filters(filters)

    # Each campaign spends `monthly_spend` in every calendar month between its start and end
    # dates; a month the filter only partly covers contributes its pro-rated share.
    share_sql, spend_params = _month_overlap_share("m", date_from, date_to)
    idle_sql, idle_params = _idle_campaign_scope(filters, "COALESCE(sp.spend, 0.0)")

    sql = f"""
WITH session_agg AS (
    SELECT
        campaign_id,
        CAST(COUNT(session_id) AS BIGINT) AS sessions,
        CAST(COUNT(order_id) AS BIGINT) AS orders,
        COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,
        COALESCE(SUM(CAST(net_margin AS DOUBLE)), 0.0) AS net_margin
    FROM vw_sessions
    {where_sql}
    GROUP BY campaign_id
),
campaign_months AS (
    SELECT
        campaign_id,
        CAST(monthly_spend AS DOUBLE) AS monthly_spend,
        CAST(
            unnest(
                generate_series(
                    CAST(date_trunc('month', start_date) AS DATE),
                    CAST(date_trunc('month', end_date) AS DATE),
                    INTERVAL 1 MONTH
                )
            ) AS DATE
        ) AS m
    FROM vw_campaign_performance
),
spend_agg AS (
    SELECT
        campaign_id,
        COALESCE(SUM(monthly_spend * {share_sql}), 0.0) AS spend
    FROM campaign_months
    GROUP BY campaign_id
)
SELECT
    cp.campaign_id,
    cp.campaign_name,
    cp.channel,
    COALESCE(sa.sessions, 0) AS sessions,
    COALESCE(sa.orders, 0) AS orders,
    COALESCE(sp.spend, 0.0) AS spend,
    COALESCE(sa.revenue, 0.0) AS revenue,
    COALESCE(sa.net_margin, 0.0) AS net_margin
FROM vw_campaign_performance AS cp
LEFT JOIN session_agg AS sa
    ON sa.campaign_id = cp.campaign_id
LEFT JOIN spend_agg AS sp
    ON sp.campaign_id = cp.campaign_id
WHERE sa.campaign_id IS NOT NULL OR {idle_sql}
ORDER BY spend DESC, revenue DESC, cp.campaign_id ASC
"""
    return _run_query(
        conn,
        "Campaign economics summary",
        sql,
        [*session_params, *spend_params, *idle_params],
    )


def get_economics_orders(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    level: str = "channel",
) -> QueryResult:
    """Return per-order revenue and net margin keyed by channel or campaign for bootstrap CIs."""
    if level not in ("channel", "campaign"):
        raise ValueError(f"Unsupported economics level {level!r}")
    key_col = "channel" if level == "channel" else "campaign_id"
    extra_conds = ["order_id IS NOT NULL"]
    if level == "campaign":
        extra_conds.append("campaign_id IS NOT NULL")
    where_sql, params = build_filter_clause(filters, extra_conditions=extra_conds)
    sql = f"""
SELECT
    {key_col},
    CAST(gross_revenue AS DOUBLE) AS gross_revenue,
    CAST(net_margin AS DOUBLE) AS net_margin
FROM vw_sessions
{where_sql}
ORDER BY {key_col}, order_id
"""
    return _run_query(conn, f"Per-order revenue and margin ({level})", sql, params)


def get_conversion_clusters_for_windows(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
) -> QueryResult:
    """Customer-clustered session/order counts for arbitrary previous vs current date windows."""
    where_prev, params_prev = build_filter_clause(
        filters,
        extra_conditions=["date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)"],
        extra_params=[prev_start.isoformat(), prev_end.isoformat()],
    )
    where_curr, params_curr = build_filter_clause(
        filters,
        extra_conditions=["date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)"],
        extra_params=[curr_start.isoformat(), curr_end.isoformat()],
    )
    sql = f"""
SELECT
    'previous' AS period,
    customer_id,
    CAST(COUNT(session_id) AS BIGINT) AS sessions,
    CAST(COUNT(order_id) AS BIGINT) AS orders
FROM vw_sessions
{where_prev}
GROUP BY customer_id, CASE WHEN customer_id IS NULL THEN session_id END
UNION ALL
SELECT
    'current' AS period,
    customer_id,
    CAST(COUNT(session_id) AS BIGINT) AS sessions,
    CAST(COUNT(order_id) AS BIGINT) AS orders
FROM vw_sessions
{where_curr}
GROUP BY customer_id, CASE WHEN customer_id IS NULL THEN session_id END
"""
    return _run_query(
        conn,
        "Sessions and orders per customer across comparison windows",
        sql,
        [*params_prev, *params_curr],
    )


def get_orders_for_windows(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
) -> QueryResult:
    """Per-order values and wholesale flag for arbitrary previous vs current date windows."""
    where_prev, params_prev = build_filter_clause(
        filters,
        extra_conditions=[
            "order_id IS NOT NULL",
            "date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)",
        ],
        extra_params=[prev_start.isoformat(), prev_end.isoformat()],
    )
    where_curr, params_curr = build_filter_clause(
        filters,
        extra_conditions=[
            "order_id IS NOT NULL",
            "date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)",
        ],
        extra_params=[curr_start.isoformat(), curr_end.isoformat()],
    )
    sql = f"""
SELECT
    'previous' AS period,
    CAST(gross_revenue AS DOUBLE) AS gross_revenue,
    COALESCE(is_wholesale, FALSE) AS is_wholesale
FROM vw_sessions
{where_prev}
UNION ALL
SELECT
    'current' AS period,
    CAST(gross_revenue AS DOUBLE) AS gross_revenue,
    COALESCE(is_wholesale, FALSE) AS is_wholesale
FROM vw_sessions
{where_curr}
"""
    return _run_query(
        conn,
        "Order values and wholesale flag across comparison windows",
        sql,
        [*params_prev, *params_curr],
    )


def get_channel_funnel_windows(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
    prev_label: str,
    curr_label: str,
) -> QueryResult:
    """Channel funnel totals for two comparison windows (same schema as get_channel_funnel)."""
    _, _, channels, _, _, _ = _extract_filters(filters)

    def _window_cte(start: dt.date, end: dt.date, label: str) -> tuple[str, list[Any]]:
        w_sql, s_params = build_filter_clause(
            filters,
            extra_conditions=["date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)"],
            extra_params=[start.isoformat(), end.isoformat()],
        )
        sp_conds = [
            "month >= CAST(date_trunc('month', CAST(? AS DATE)) AS DATE)",
            "month <= CAST(date_trunc('month', CAST(? AS DATE)) AS DATE)",
        ]
        sp_params: list[Any] = [start.isoformat(), end.isoformat()]
        if channels:
            ph = ", ".join("?" for _ in channels)
            sp_conds.append(f"channel IN ({ph})")
            sp_params.extend(channels)
        sp_where = f"WHERE {' AND '.join(sp_conds)}"
        block = f"""
SELECT
    sa.channel,
    ? AS quarter,
    FALSE AS is_overall,
    sa.sessions,
    sa.orders,
    COALESCE(100.0 * sa.orders / NULLIF(sa.sessions, 0), 0.0) AS conversion_pct,
    sa.revenue,
    COALESCE(sp.spend, 0.0) AS spend
FROM (
    SELECT
        channel,
        CAST(COUNT(session_id) AS BIGINT) AS sessions,
        CAST(COUNT(order_id) AS BIGINT) AS orders,
        COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue
    FROM vw_sessions
    {w_sql}
    GROUP BY channel
) AS sa
LEFT JOIN (
    SELECT channel, COALESCE(SUM(CAST(spend AS DOUBLE)), 0.0) AS spend
    FROM vw_channel_funnel
    {sp_where}
    GROUP BY channel
) AS sp
    ON sp.channel = sa.channel
"""
        return block, [label, *s_params, *sp_params]

    prev_block, prev_params = _window_cte(prev_start, prev_end, prev_label)
    curr_block, curr_params = _window_cte(curr_start, curr_end, curr_label)
    sql = f"""
WITH per_channel AS (
    {prev_block}
    UNION ALL
    {curr_block}
),
overall AS (
    SELECT
        'Overall' AS channel,
        quarter,
        TRUE AS is_overall,
        CAST(SUM(sessions) AS BIGINT) AS sessions,
        CAST(SUM(orders) AS BIGINT) AS orders,
        COALESCE(100.0 * SUM(orders) / NULLIF(SUM(sessions), 0), 0.0) AS conversion_pct,
        COALESCE(SUM(revenue), 0.0) AS revenue,
        COALESCE(SUM(spend), 0.0) AS spend
    FROM per_channel
    GROUP BY quarter
)
SELECT * FROM per_channel
UNION ALL
SELECT * FROM overall
ORDER BY is_overall ASC, channel ASC, quarter ASC
"""
    return _run_query(
        conn,
        "Channel funnel across comparison windows",
        sql,
        [*prev_params, *curr_params],
    )


def get_aov_windows(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
    prev_label: str,
    curr_label: str,
    *,
    segment: str = "all",
) -> QueryResult:
    """Order value summary across two arbitrary comparison windows."""

    def _window_select(start: dt.date, end: dt.date, label: str) -> tuple[str, list[Any]]:
        extra_conds = [
            "order_id IS NOT NULL",
            "date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)",
        ]
        extra_params: list[Any] = [start.isoformat(), end.isoformat()]
        if segment != "all":
            extra_conds.append("is_wholesale = ?")
            extra_params.append(segment == "wholesale")
        w_sql, w_params = build_filter_clause(
            filters, extra_conditions=extra_conds, extra_params=extra_params
        )
        block = f"""
SELECT
    ? AS period,
    CAST(COUNT(order_id) AS BIGINT) AS orders,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue,
    AVG(CAST(gross_revenue AS DOUBLE)) AS mean_order_value,
    MEDIAN(CAST(gross_revenue AS DOUBLE)) AS median_order_value
FROM vw_sessions
{w_sql}
HAVING COUNT(order_id) > 0
"""
        return block, [label, *w_params]

    prev_block, prev_params = _window_select(prev_start, prev_end, prev_label)
    curr_block, curr_params = _window_select(curr_start, curr_end, curr_label)
    sql = f"{prev_block}\nUNION ALL\n{curr_block}"
    return _run_query(
        conn,
        f"AOV summary across comparison windows ({segment})",
        sql,
        [*prev_params, *curr_params],
    )


def get_order_values_windows(
    conn: duckdb.DuckDBPyConnection,
    filters: Any,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
    prev_label: str,
    curr_label: str,
    *,
    segment: str = "all",
) -> QueryResult:
    """Per-order values across two arbitrary comparison windows."""

    def _window_select(start: dt.date, end: dt.date, label: str) -> tuple[str, list[Any]]:
        extra_conds = [
            "order_id IS NOT NULL",
            "date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)",
        ]
        extra_params: list[Any] = [start.isoformat(), end.isoformat()]
        if segment != "all":
            extra_conds.append("is_wholesale = ?")
            extra_params.append(segment == "wholesale")
        w_sql, w_params = build_filter_clause(
            filters, extra_conditions=extra_conds, extra_params=extra_params
        )
        block = f"""
SELECT
    order_id,
    ? AS period,
    strftime(month, '%Y-%m') AS month,
    date,
    CAST(gross_revenue AS DOUBLE) AS gross_revenue,
    CAST(net_margin AS DOUBLE) AS net_margin,
    is_wholesale,
    promo_code,
    COALESCE(promo_code = 'SAVE20', FALSE) AS promo
FROM vw_sessions
{w_sql}
"""
        return block, [label, *w_params]

    prev_block, prev_params = _window_select(prev_start, prev_end, prev_label)
    curr_block, curr_params = _window_select(curr_start, curr_end, curr_label)
    sql = f"{prev_block}\nUNION ALL\n{curr_block}"
    return _run_query(
        conn,
        f"Order values across comparison windows ({segment})",
        sql,
        [*prev_params, *curr_params],
    )


# --- Event Impact / DiD (L-DID; API.md Wave 6 pin 3) ----------------------------------------

# metric -> (n expression, total expression, orders only); flows count rows per day.
_EVENT_IMPACT_METRIC_SQL: dict[str, tuple[str, str, bool]] = {
    "checkout_latency_ms": (
        "COUNT(checkout_latency_ms)",
        "SUM(CAST(checkout_latency_ms AS DOUBLE))",
        False,
    ),
    "converted": ("COUNT(session_id)", "SUM(CAST(converted AS INTEGER))", False),
    "gross_revenue": ("COUNT(order_id)", "SUM(CAST(gross_revenue AS DOUBLE))", True),
    "net_margin": ("COUNT(order_id)", "SUM(CAST(net_margin AS DOUBLE))", True),
    "sessions": ("COUNT(session_id)", "COUNT(session_id)", False),
    "orders": ("COUNT(order_id)", "COUNT(order_id)", False),
}
EVENT_IMPACT_METRICS: tuple[str, ...] = tuple(_EVENT_IMPACT_METRIC_SQL)

# segment_by -> the global `Filters` field that filters the same column.
EVENT_IMPACT_SEGMENTS: dict[str, str] = {
    "device": "devices",
    "channel": "channels",
    "region": "regions",
    "tier": "tiers",
}


def _event_impact_where(
    filters: Any, segment_by: str, arms: Sequence[str], date_from: dt.date, date_to: dt.date
) -> tuple[str, list[Any]]:
    if segment_by not in EVENT_IMPACT_SEGMENTS:
        raise ValueError(
            f"Unsupported segment_by {segment_by!r}; allowed: {', '.join(EVENT_IMPACT_SEGMENTS)}"
        )
    return build_filter_clause(
        filters,
        extra_conditions=[
            "date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)",
            f"{segment_by} IN ({', '.join('?' for _ in arms)})",
        ],
        extra_params=[date_from.isoformat(), date_to.isoformat(), *arms],
    )


def get_event_impact_daily(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    metric: str,
    segment_by: str,
    treated: str,
    control: str,
    date_from: dt.date,
    date_to: dt.date,
    label: str = "Event Impact daily arms",
) -> QueryResult:
    """Per-day, per-arm sums for the Event Impact studio.

    ``filters`` must already exclude the date range and the ``segment_by`` filter (the router
    drops them); the window is ``date_from``..``date_to``. Frame columns: ``date``, ``arm``
    (``"treated"`` | ``"control"``), ``n`` (rows with a value: sessions, or orders for the
    order metrics) and ``total`` (sum of the metric; the count itself for ``sessions`` /
    ``orders``).
    """
    if metric not in _EVENT_IMPACT_METRIC_SQL:
        allowed = ", ".join(EVENT_IMPACT_METRICS)
        raise ValueError(f"Unsupported Event Impact metric {metric!r}; allowed: {allowed}")
    n_sql, total_sql, orders_only = _EVENT_IMPACT_METRIC_SQL[metric]
    where_sql, params = _event_impact_where(
        filters, segment_by, [treated, control], date_from, date_to
    )
    if orders_only:
        where_sql += " AND order_id IS NOT NULL"
    sql = f"""
SELECT
    date,
    CASE WHEN {segment_by} = ? THEN 'treated' ELSE 'control' END AS arm,
    {n_sql} AS n,
    COALESCE({total_sql}, 0) AS total
FROM vw_sessions
{where_sql}
GROUP BY 1, 2
ORDER BY 1, 2
"""
    return _run_query(conn, label, sql, [treated, *params])


def get_event_impact_volume(
    conn: duckdb.DuckDBPyConnection,
    filters: Any = None,
    *,
    segment_by: str,
    treated: str,
    date_from: dt.date,
    date_to: dt.date,
) -> QueryResult:
    """Treated-arm volume in the post-event window, for monthly revenue at stake.

    One row: ``days`` (distinct days with sessions), ``sessions``, ``orders``, ``revenue``
    (gross, USD).
    """
    where_sql, params = _event_impact_where(filters, segment_by, [treated], date_from, date_to)
    sql = f"""
SELECT
    COUNT(DISTINCT date) AS days,
    COUNT(session_id) AS sessions,
    COUNT(order_id) AS orders,
    COALESCE(SUM(CAST(gross_revenue AS DOUBLE)), 0.0) AS revenue
FROM vw_sessions
{where_sql}
"""
    return _run_query(conn, "Treated arm volume after the event (revenue at stake)", sql, params)
