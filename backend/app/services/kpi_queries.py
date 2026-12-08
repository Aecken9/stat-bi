"""Parameterized queries for the KPI strip and the revenue bridge (L-KPI).

They read only the governed ``vw_sessions`` view, bind every value with ``?`` and return a
``bi_queries.QueryResult`` (frame plus SQL trace), like ``services/bi_queries.py``.
No FastAPI imports live in this module.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import duckdb

from app.services.bi_queries import QueryResult, _run_query, build_filter_clause


def get_daily_flows(
    conn: duckdb.DuckDBPyConnection, filters: Any, start: dt.date, end: dt.date
) -> QueryResult:
    """Daily sessions, orders, gross revenue and net margin from ``start`` to ``end``.

    One row per day that has at least one matching session (callers fill the other days
    with 0). Columns: ``date``, ``sessions``, ``orders``, ``revenue``, ``net_margin``.
    """
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=["date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)"],
        extra_params=[start.isoformat(), end.isoformat()],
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
    return _run_query(conn, "Daily sessions, orders, revenue and net profit", sql, params)


def get_conversion_clusters(
    conn: duckdb.DuckDBPyConnection, filters: Any, start: dt.date, end: dt.date
) -> QueryResult:
    """Sessions and orders per customer and month, for a cluster-robust conversion rate.

    A known customer's sessions in a month form one row; every anonymous session (no
    ``customer_id``) is its own row with a null ``customer_id`` (a singleton cluster).
    Columns: ``period`` (``"YYYY-MM"``), ``customer_id`` (nullable), ``sessions``, ``orders``.
    """
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=["date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)"],
        extra_params=[start.isoformat(), end.isoformat()],
    )
    sql = f"""
SELECT
    strftime(month, '%Y-%m') AS period,
    customer_id,
    CAST(COUNT(session_id) AS BIGINT) AS sessions,
    CAST(COUNT(order_id) AS BIGINT) AS orders
FROM vw_sessions
{where_sql}
GROUP BY month, customer_id, CASE WHEN customer_id IS NULL THEN session_id END
ORDER BY month, customer_id NULLS LAST
"""
    return _run_query(conn, "Sessions and orders per customer and month", sql, params)


def get_kpi_orders(
    conn: duckdb.DuckDBPyConnection, filters: Any, start: dt.date, end: dt.date
) -> QueryResult:
    """Every order from ``start`` to ``end``: its month, value and wholesale flag.

    Columns: ``period`` (``"YYYY-MM"``), ``gross_revenue`` (USD), ``is_wholesale`` (bool).
    """
    where_sql, params = build_filter_clause(
        filters,
        extra_conditions=[
            "order_id IS NOT NULL",
            "date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)",
        ],
        extra_params=[start.isoformat(), end.isoformat()],
    )
    sql = f"""
SELECT
    strftime(month, '%Y-%m') AS period,
    CAST(gross_revenue AS DOUBLE) AS gross_revenue,
    COALESCE(is_wholesale, FALSE) AS is_wholesale
FROM vw_sessions
{where_sql}
ORDER BY month, order_id
"""
    return _run_query(conn, "Order values and wholesale flag by month", sql, params)
