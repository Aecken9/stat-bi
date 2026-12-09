"""Parameterized queries over an uploaded table.

Identifiers come only from the dataset's `TableProfile` (the names DuckDB gave the columns at
load time) and are always quoted; request text never becomes SQL. Every value is bound through a
`?` parameter. Each query returns a `bi_queries.QueryResult` with the SQL that ran.
"""

import datetime as dt
from collections.abc import Sequence
from typing import Any

import duckdb
import pandas as pd

from app.services.bi_queries import QueryResult
from app.services.profiler import (
    ColumnProfile,
    DatePart,
    TableProfile,
    is_date_type,
    is_fraction_type,
)

# Fourth powers (kurtosis) overflow or vanish outside these: larger magnitudes are treated as
# missing, smaller ones as zero.
LARGEST, SMALLEST = "1e60", "1e-60"


def quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _table(table: str) -> str:
    return f"main.{quote(table)}"


def number_sql(column: ColumnProfile) -> str:
    """The column as a finite DOUBLE, else NULL."""
    value = f"CAST({quote(column.name)} AS DOUBLE)"
    return (
        f"CASE WHEN abs({value}) < {SMALLEST} THEN 0.0 "
        f"WHEN isfinite({value}) AND abs({value}) < {LARGEST} THEN {value} END"
    )


def date_sql(name: str, dtype: str) -> str:
    """The column as a DATE in years 1 to 9999, else NULL. Zoned timestamps are read in UTC."""
    source = quote(name)
    local = f"{source} AT TIME ZONE 'UTC'" if "TIME ZONE" in dtype.upper() else source
    day = f"CAST({local} AS DATE)"
    return f"CASE WHEN isfinite({source}) AND year({day}) BETWEEN 1 AND 9999 THEN {day} END"


def text_sql(column: ColumnProfile) -> str:
    return f"CAST({quote(column.name)} AS VARCHAR)"


def _value_sql(column: ColumnProfile) -> str:
    """A model input: a number for numeric columns, text for categorical ones."""
    return number_sql(column) if column.role == "numeric" else text_sql(column)


def _run(
    conn: duckdb.DuckDBPyConnection, label: str, sql: str, params: Sequence[Any] = ()
) -> QueryResult:
    values = list(params)
    frame = conn.execute(sql, values).df()
    return QueryResult(frame=frame, trace=[{"label": label, "sql": sql, "params": values}])


def _where(
    profile: TableProfile, filters: Any, conditions: Sequence[str] = ()
) -> tuple[str, list[Any]]:
    """The WHERE clause: `conditions` plus the date filters on the date column, if there is one."""
    clauses, params = list(conditions), []
    date = profile.date_column
    if date is not None and filters is not None:
        day = date_sql(date.name, date.dtype)
        for bound, operator in ((filters.date_from, ">="), (filters.date_to, "<=")):
            if bound is not None:
                clauses.append(f"{day} {operator} CAST(? AS DATE)")
                params.append(bound.isoformat())
    return (f" WHERE {' AND '.join(clauses)}" if clauses else ""), params


# --- Loading --------------------------------------------------------------------------------


def get_column_types(conn: duckdb.DuckDBPyConnection, table: str) -> dict[str, str]:
    """Column name to DuckDB type, in file order."""
    return {row[0]: row[1] for row in conn.execute(f"DESCRIBE {_table(table)}").fetchall()}


def get_profile_frame(
    conn: duckdb.DuckDBPyConnection, table: str, dtypes: dict[str, str]
) -> pd.DataFrame:
    """Every column as the profiler reads it.

    Fractions as finite doubles and everything else (integers included, so large ids stay
    distinct) as text; a date outside the supported years is NULL.
    """
    selected = []
    for name, dtype in dtypes.items():
        column = ColumnProfile(name, dtype, "numeric", 0, 0)
        if is_date_type(dtype):  # text keeps timestamps distinct; unusable dates are missing
            expression = (
                f"CASE WHEN ({date_sql(name, dtype)}) IS NOT NULL THEN {text_sql(column)} END"
            )
        elif is_fraction_type(dtype):
            expression = number_sql(column)
        else:
            expression = text_sql(column)
        selected.append(f"{expression} AS {quote(name)}")
    return conn.execute(f"SELECT {', '.join(selected)} FROM {_table(table)}").df()


# --- Overview -------------------------------------------------------------------------------


def get_column_counts(conn: duckdb.DuckDBPyConnection, profile: TableProfile) -> QueryResult:
    """One row: the table's rows and each column's non-null count."""
    counts = [f"COUNT({quote(c.name)}) AS {quote(f'n_{c.name}')}" for c in profile.columns]
    sql = f"SELECT COUNT(*) AS n_rows, {', '.join(counts)} FROM {_table(profile.table)}"
    return _run(conn, "Column profile", sql)


def get_numeric_values(
    conn: duckdb.DuckDBPyConnection, profile: TableProfile, column: ColumnProfile
) -> QueryResult:
    """`value`: one row per table row, NULL where missing."""
    sql = f"SELECT {number_sql(column)} AS value FROM {_table(profile.table)}"
    return _run(conn, f"Histogram: {column.name}", sql)


def get_value_counts(
    conn: duckdb.DuckDBPyConnection, profile: TableProfile, column: ColumnProfile, limit: int
) -> QueryResult:
    """`value, count`, most frequent first (ties in alphabetical order)."""
    sql = (
        f"SELECT {text_sql(column)} AS value, COUNT(*) AS count FROM {_table(profile.table)} "
        f"WHERE {quote(column.name)} IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT ?"
    )
    return _run(conn, f"Top values: {column.name}", sql, [limit])


def get_daily_counts(
    conn: duckdb.DuckDBPyConnection, profile: TableProfile, column: ColumnProfile
) -> QueryResult:
    """`date, n_rows` for every day that has rows."""
    sql = (
        f"SELECT {date_sql(column.name, column.dtype)} AS date, COUNT(*) AS n_rows "
        f"FROM {_table(profile.table)} GROUP BY 1 HAVING date IS NOT NULL ORDER BY 1"
    )
    return _run(conn, f"Rows per day: {column.name}", sql)


def get_group_values(
    conn: duckdb.DuckDBPyConnection,
    profile: TableProfile,
    group: ColumnProfile,
    metrics: Sequence[ColumnProfile],
) -> QueryResult:
    """`group` and the metrics as `m0`, `m1`, one row per row with a group value."""
    selected = [f'{text_sql(group)} AS "group"']
    selected += [f"{number_sql(metric)} AS m{i}" for i, metric in enumerate(metrics)]
    sql = (
        f"SELECT {', '.join(selected)} FROM {_table(profile.table)} "
        f"WHERE {quote(group.name)} IS NOT NULL"
    )
    return _run(conn, f"Groups: {group.name}", sql)


# --- Stat Lab -------------------------------------------------------------------------------


def get_date_bounds(conn: duckdb.DuckDBPyConnection, profile: TableProfile) -> QueryResult:
    """One row: `date_min, date_max` of the date column."""
    date = profile.date_column
    if date is None:
        raise ValueError("this dataset has no date column")
    day = date_sql(date.name, date.dtype)
    sql = f"SELECT MIN({day}) AS date_min, MAX({day}) AS date_max FROM {_table(profile.table)}"
    return _run(conn, "Date range", sql)


def _group_sql(group: ColumnProfile, part: DatePart | None) -> str:
    """A row's group as the hypothesis endpoint names it."""
    if part is None:
        return text_sql(group)
    day = date_sql(group.name, group.dtype)
    if part == "month":
        return f"strftime({day}, '%Y-%m')"
    return f"strftime({day}, '%Y') || '-Q' || CAST(quarter({day}) AS VARCHAR)"


def get_date_part_values(
    conn: duckdb.DuckDBPyConnection, profile: TableProfile, group: ColumnProfile, part: DatePart
) -> QueryResult:
    """`value`: the months or quarters that have rows, oldest first."""
    expression = _group_sql(group, part)
    sql = (
        f"SELECT {expression} AS value FROM {_table(profile.table)} "
        f"WHERE {expression} IS NOT NULL "
        f"GROUP BY 1 ORDER BY MIN({date_sql(group.name, group.dtype)})"
    )
    return _run(conn, f"Groups: {group.name} by {part}", sql)


def get_hypothesis_frame(
    conn: duckdb.DuckDBPyConnection,
    profile: TableProfile,
    filters: Any,
    *,
    metric: ColumnProfile,
    group: ColumnProfile,
    part: DatePart | None,
    groups: Sequence[str] | None,
) -> QueryResult:
    """`group, value` for rows that have both. A date part reads `2026-10` or `2026-Q3`."""
    expression = _group_sql(group, part)
    value = number_sql(metric)
    where, params = _where(profile, filters, [f"{expression} IS NOT NULL", f"{value} IS NOT NULL"])
    if groups is not None:
        placeholders = ", ".join("?" for _ in groups)
        where += f" AND {expression} IN ({placeholders})"
        params += list(groups)
    sql = f'SELECT {expression} AS "group", {value} AS value FROM {_table(profile.table)}{where}'
    return _run(conn, f"{metric.name} by {group.name}", sql, params)


def get_regression_frame(
    conn: duckdb.DuckDBPyConnection,
    profile: TableProfile,
    filters: Any,
    *,
    columns: Sequence[ColumnProfile],
) -> QueryResult:
    """The requested columns under their own names, one row per table row."""
    selected = ", ".join(f"{_value_sql(c)} AS {quote(c.name)}" for c in columns)
    where, params = _where(profile, filters)
    sql = f"SELECT {selected} FROM {_table(profile.table)}{where}"
    return _run(conn, "Regression rows", sql, params)


def get_daily_totals(
    conn: duckdb.DuckDBPyConnection,
    profile: TableProfile,
    filters: Any,
    *,
    metric: ColumnProfile | None,
) -> QueryResult:
    """`date, n_rows` per day, plus the metric's non-null count `n` and sum `total`."""
    date = profile.date_column
    if date is None:
        raise ValueError("this dataset has no date column")
    day = date_sql(date.name, date.dtype)
    selected = f"{day} AS date, COUNT(*) AS n_rows"
    if metric is not None:
        value = number_sql(metric)
        selected += f", COUNT({value}) AS n, SUM({value}) AS total"
    where, params = _where(profile, filters, [f"{day} IS NOT NULL"])
    sql = f"SELECT {selected} FROM {_table(profile.table)}{where} GROUP BY 1 ORDER BY 1"
    label = f"Daily {'rows' if metric is None else metric.name}"
    return _run(conn, label, sql, params)


def get_distribution_frame(
    conn: duckdb.DuckDBPyConnection,
    profile: TableProfile,
    filters: Any,
    *,
    metric: ColumnProfile,
) -> QueryResult:
    """`id, value` for rows with a value. The id is the first id column, else the row number."""
    key = next((c for c in profile.columns if c.role == "id"), None)
    source = _table(profile.table)
    if key is not None:
        # Narrow integers stay numbers; wider ones and names are sent as text.
        exact = key.dtype.upper() in ("TINYINT", "SMALLINT", "INTEGER", "BIGINT")
        identifier = quote(key.name) if exact else text_sql(key)
    else:  # numbered before any filtering, under a name no column has
        names = {c.name.lower() for c in profile.columns}
        number = "row_no"
        while number in names:
            number += "_"
        identifier = quote(number)
        source = f"(SELECT row_number() OVER () AS {identifier}, * FROM {source})"
    value = number_sql(metric)
    where, params = _where(profile, filters, [f"({value}) IS NOT NULL"])
    sql = f"SELECT {identifier} AS id, {value} AS value FROM {source}{where}"
    return _run(conn, f"Distribution: {metric.name}", sql, params)


def get_event_impact_daily(
    conn: duckdb.DuckDBPyConnection,
    profile: TableProfile,
    *,
    metric: ColumnProfile | None,
    segment: ColumnProfile,
    treated: str,
    control: str,
    date_from: dt.date,
    date_to: dt.date,
) -> QueryResult:
    """Event Impact (L-DID): `date, arm, n, total` per day and arm in the window.

    `metric=None` counts rows (`n` and `total` are both the row count).
    """
    date = profile.date_column
    if date is None:
        raise ValueError("this dataset has no date column")
    day = date_sql(date.name, date.dtype)
    group = text_sql(segment)
    if metric is None:
        n_sql, total_sql = "COUNT(*)", "COUNT(*)"
        conditions: list[str] = []
    else:
        value = number_sql(metric)
        n_sql, total_sql = f"COUNT({value})", f"COALESCE(SUM({value}), 0)"
        conditions = [f"({value}) IS NOT NULL"]
    conditions += [f"{day} BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)", f"{group} IN (?, ?)"]
    sql = (
        f"SELECT {day} AS date, CASE WHEN {group} = ? THEN 'treated' ELSE 'control' END AS arm, "
        f"{n_sql} AS n, {total_sql} AS total FROM {_table(profile.table)} "
        f"WHERE {' AND '.join(conditions)} GROUP BY 1, 2 ORDER BY 1, 2"
    )
    params = [treated, date_from.isoformat(), date_to.isoformat(), treated, control]
    label = (
        f"Event Impact daily arms: {'rows' if metric is None else metric.name} by {segment.name}"
    )
    return _run(conn, label, sql, params)


def as_day(value: Any) -> dt.date | None:
    """A `get_date_bounds` cell as a date, or None when the column holds no dates."""
    return None if pd.isna(value) else pd.Timestamp(value).date()


# --- Wave 6 Insights queries (L-INSIGHTS, additive) ----------------------------------------


def get_period_dimension_agg(
    conn: duckdb.DuckDBPyConnection,
    profile: TableProfile,
    filters: Any,
    *,
    metric: ColumnProfile,
    dimension: ColumnProfile,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
) -> QueryResult:
    """Per-segment period aggregates `(segment, period_tag, n, mean_val, var_val, total_val)`."""
    date = profile.date_column
    if date is None:
        raise ValueError("this dataset has no date column")
    day = date_sql(date.name, date.dtype)
    val = number_sql(metric)
    dim = f"COALESCE({text_sql(dimension)}, 'Missing')"
    window_cond = (
        f"(({day} BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)) "
        f"OR ({day} BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)))"
    )
    period_case = (
        f"CASE WHEN {day} BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) "
        "THEN 'current' ELSE 'previous' END"
    )
    base_clauses = [f"({val}) IS NOT NULL", window_cond]
    all_params: list[Any] = [
        curr_start.isoformat(),
        curr_end.isoformat(),
        prev_start.isoformat(),
        prev_end.isoformat(),
        curr_start.isoformat(),
        curr_end.isoformat(),
    ]
    if filters is not None:
        for bound, operator in ((filters.date_from, ">="), (filters.date_to, "<=")):
            if bound is not None:
                base_clauses.append(f"{day} {operator} CAST(? AS DATE)")
                all_params.append(bound.isoformat())
    where_clause = f" WHERE {' AND '.join(base_clauses)}"
    sql = (
        f"SELECT {dim} AS segment, {period_case} AS period_tag, "
        f"CAST(COUNT(*) AS BIGINT) AS n, AVG({val}) AS mean_val, "
        f"COALESCE(VAR_SAMP({val}), 0.0) AS var_val, "
        f"COALESCE(SUM({val}), 0.0) AS total_val "
        f"FROM {_table(profile.table)}{where_clause} GROUP BY 1, 2 ORDER BY 1, 2"
    )
    return _run(conn, f"{metric.name} by {dimension.name}", sql, all_params)


def get_segment_metric_agg(
    conn: duckdb.DuckDBPyConnection,
    profile: TableProfile,
    filters: Any,
    *,
    metric: ColumnProfile,
    dimension: ColumnProfile,
) -> QueryResult:
    """Per-segment `(segment, n, mean_val, var_val, total_val)` over the filtered upload."""
    val = number_sql(metric)
    dim = text_sql(dimension)
    where, params = _where(
        profile,
        filters,
        [f"{quote(dimension.name)} IS NOT NULL", f"({val}) IS NOT NULL"],
    )
    sql = (
        f"SELECT {dim} AS segment, CAST(COUNT(*) AS BIGINT) AS n, "
        f"AVG({val}) AS mean_val, COALESCE(VAR_SAMP({val}), 0.0) AS var_val, "
        f"COALESCE(SUM({val}), 0.0) AS total_val "
        f"FROM {_table(profile.table)}{where} GROUP BY 1 ORDER BY 2 DESC, 1"
    )
    return _run(conn, f"{metric.name} by {dimension.name}", sql, params)


def get_period_metric_agg(
    conn: duckdb.DuckDBPyConnection,
    profile: TableProfile,
    filters: Any,
    *,
    metric: ColumnProfile,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
) -> QueryResult:
    """Overall `(period_tag, n, mean_val, var_val, total_val)` over two windows on an upload."""
    date = profile.date_column
    if date is None:
        raise ValueError("this dataset has no date column")
    day = date_sql(date.name, date.dtype)
    val = number_sql(metric)
    window_cond = (
        f"(({day} BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)) "
        f"OR ({day} BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)))"
    )
    period_case = (
        f"CASE WHEN {day} BETWEEN CAST(? AS DATE) AND CAST(? AS DATE) "
        "THEN 'current' ELSE 'previous' END"
    )
    clauses = [f"({val}) IS NOT NULL", window_cond]
    params: list[Any] = [
        curr_start.isoformat(),
        curr_end.isoformat(),
        prev_start.isoformat(),
        prev_end.isoformat(),
        curr_start.isoformat(),
        curr_end.isoformat(),
    ]
    if filters is not None:
        for bound, operator in ((filters.date_from, ">="), (filters.date_to, "<=")):
            if bound is not None:
                clauses.append(f"{day} {operator} CAST(? AS DATE)")
                params.append(bound.isoformat())
    sql = (
        f"SELECT {period_case} AS period_tag, CAST(COUNT(*) AS BIGINT) AS n, "
        f"AVG({val}) AS mean_val, COALESCE(VAR_SAMP({val}), 0.0) AS var_val, "
        f"COALESCE(SUM({val}), 0.0) AS total_val "
        f"FROM {_table(profile.table)} WHERE {' AND '.join(clauses)} GROUP BY 1 ORDER BY 1"
    )
    return _run(conn, f"{metric.name} across comparison window", sql, params)


def get_window_daily_rows(
    conn: duckdb.DuckDBPyConnection,
    profile: TableProfile,
    filters: Any,
    *,
    prev_start: dt.date,
    prev_end: dt.date,
    curr_start: dt.date,
    curr_end: dt.date,
) -> QueryResult:
    """Daily row counts across two comparison windows on an upload."""
    date = profile.date_column
    if date is None:
        raise ValueError("this dataset has no date column")
    day = date_sql(date.name, date.dtype)
    window_cond = (
        f"(({day} BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)) "
        f"OR ({day} BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)))"
    )
    clauses = [f"({day}) IS NOT NULL", window_cond]
    params: list[Any] = [
        prev_start.isoformat(),
        prev_end.isoformat(),
        curr_start.isoformat(),
        curr_end.isoformat(),
    ]
    if filters is not None:
        for bound, operator in ((filters.date_from, ">="), (filters.date_to, "<=")):
            if bound is not None:
                clauses.append(f"{day} {operator} CAST(? AS DATE)")
                params.append(bound.isoformat())
    sql = (
        f"SELECT {day} AS date, CAST(COUNT(*) AS DOUBLE) AS n_rows "
        f"FROM {_table(profile.table)} WHERE {' AND '.join(clauses)} GROUP BY 1 ORDER BY 1"
    )
    return _run(conn, "Daily row count across comparison window", sql, params)


def get_numeric_pair_frame(
    conn: duckdb.DuckDBPyConnection,
    profile: TableProfile,
    filters: Any,
    *,
    outcome: ColumnProfile,
    predictor: ColumnProfile,
) -> QueryResult:
    """`(y, x)` finite pairs for fast bivariate association testing on an upload."""
    y_sql, x_sql = number_sql(outcome), number_sql(predictor)
    where, params = _where(profile, filters, [f"({y_sql}) IS NOT NULL", f"({x_sql}) IS NOT NULL"])
    sql = f"SELECT {y_sql} AS y, {x_sql} AS x FROM {_table(profile.table)}{where}"
    return _run(conn, f"{outcome.name} vs {predictor.name}", sql, params)
