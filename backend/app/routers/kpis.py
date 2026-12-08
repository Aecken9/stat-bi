"""The KPI strip: latest full month against the month before it (API.md Wave 5 pin 2).

Every tile answers "did it change?" with one verdict on the *change* (statistical lens only):
flows per calendar day, conversion as a clustered rate difference, AOV as a retail mean. There is
no interval on a level: every session and dollar of a month was observed. The statistics are in
`services/kpi_stats.py`; this module fetches the data and assembles the pinned shape.
"""

from typing import Any

import numpy as np
import pandas as pd

from app.routers.common import Queries, date_range
from app.schemas import Filters, KpisRequest, KpiThresholds, Lens
from app.services import InsufficientDataError, kpi_queries
from app.services.blindspots import Period, last_two_months
from app.services.kpi_stats import (
    DEFAULT_THRESHOLDS,
    MIN_N,
    aov_verdict,
    comparison_window,
    conversion_verdict,
    flow_verdict,
    month_label,
)


def _kpi(
    kpi_id: str, label: str, unit: str, previous: float, value: float, extra: dict | None = None
) -> dict[str, Any]:
    delta = None if previous == 0 else 100 * (value - previous) / abs(previous)  # no base
    kpi = {"id": kpi_id, "label": label, "value": value, "unit": unit}
    kpi |= {"previous": previous, "delta_pct": delta}
    return kpi | (extra or {})


def thresholds_for(thresholds: KpiThresholds | None) -> dict[str, float]:
    """The request's thresholds over the defaults (stats-audit §9.2)."""
    given = thresholds.model_dump(exclude_none=True) if thresholds is not None else {}
    return DEFAULT_THRESHOLDS | given


def kpi_months(queries: Queries, filters: Filters) -> tuple[Period, Period]:
    """(previous, latest) full calendar months of the filtered range."""
    months = last_two_months(*date_range(queries, filters))
    if months is None:
        raise InsufficientDataError("the date range needs at least two full calendar months")
    return months


def daily_flows(queries: Queries, filters: Filters, months: tuple[Period, Period]) -> pd.DataFrame:
    """Daily sessions, orders, revenue and net margin on every day of both months (0 if none)."""
    previous, latest = months
    frame = queries.run(kpi_queries.get_daily_flows, filters, previous.start, latest.end)
    days = pd.date_range(previous.start, latest.end)
    columns = ["sessions", "orders", "revenue", "net_margin"]
    if frame.empty:
        return pd.DataFrame(0.0, index=days, columns=columns)
    frame = frame.set_index(pd.DatetimeIndex(frame["date"])).drop(columns="date")
    return frame[columns].astype(float).reindex(days, fill_value=0.0)


def month_rows(frame: pd.DataFrame, month: Period) -> pd.DataFrame:
    return frame.loc[pd.Timestamp(month.start) : pd.Timestamp(month.end)]


def kpis_response(queries: Queries, body: KpisRequest) -> dict[str, Any]:
    """The response without its SQL trace."""
    months = kpi_months(queries, body.filters)
    kpis = build_kpis(queries, body.filters, body.lens, body.thresholds, months=months)
    return {"kpis": kpis, "comparison_window": comparison_window(months[0].start, months[1].start)}


def build_kpis(
    queries: Queries,
    filters: Filters,
    lens: Lens,
    thresholds: KpiThresholds | None = None,
    *,
    months: tuple[Period, Period] | None = None,
) -> list[dict[str, Any]]:
    previous, latest = months or kpi_months(queries, filters)
    limits = thresholds_for(thresholds)
    statistical = lens == "statistical"
    window = comparison_window(previous.start, latest.start)
    per_day_window = comparison_window(previous.start, latest.start, per_day=True)
    daily = daily_flows(queries, filters, (previous, latest))
    rows = [month_rows(daily, m) for m in (previous, latest)]
    sessions = [float(r["sessions"].sum()) for r in rows]
    orders = [float(r["orders"].sum()) for r in rows]

    def flow(kpi_id: str, label: str, unit: str, column: str, counts: list[float]) -> dict:
        series = [r[column] for r in rows]
        change = flow_verdict(
            series[0].to_numpy(),
            series[1].to_numpy(),
            series[0].index,
            series[1].index,
            limits[kpi_id],
            enough=min(counts) >= MIN_N,
        )
        extra: dict[str, Any] = {
            "basis": "per_day",
            "per_day_value": change.per_day_value,
            "per_day_previous": change.per_day_previous,
            "comparison_window": per_day_window,
        }
        if statistical:
            extra["verdict"] = change.verdict
        totals = [float(s.sum()) for s in series]
        return _kpi(kpi_id, label, unit, totals[0], totals[1], extra)

    def conversion() -> dict:
        rates = [100 * o / s if s else 0.0 for o, s in zip(orders, sessions, strict=True)]
        extra: dict[str, Any] = {"basis": "rate", "comparison_window": window}
        if statistical:
            frame = queries.run(
                kpi_queries.get_conversion_clusters, filters, previous.start, latest.end
            )
            groups = [frame[frame["period"] == m.label] for m in (previous, latest)]
            extra["verdict"] = conversion_verdict(*groups, limits["conversion"]).verdict
        return _kpi("conversion", "Conversion rate", "pct", rates[0], rates[1], extra)

    def average_order_value() -> dict:
        frame = queries.run(kpi_queries.get_kpi_orders, filters, previous.start, latest.end)
        frame["is_wholesale"] = frame["is_wholesale"].astype(bool)
        retail = [
            frame.loc[(frame["period"] == m.label) & ~frame["is_wholesale"], "gross_revenue"]
            .to_numpy(dtype=float)
            for m in (previous, latest)
        ]  # fmt: skip
        wholesale = int(frame["is_wholesale"].sum())
        means = [float(v.mean()) if v.size else 0.0 for v in retail]
        medians = [float(np.median(v)) if v.size else None for v in retail]
        extra: dict[str, Any] = {
            "basis": "mean",
            "median": medians[1],
            "median_previous": medians[0],
            "segment_note": _wholesale_note(wholesale, previous, latest),
            "comparison_window": window,
        }
        if statistical:
            extra["verdict"] = aov_verdict(retail[0], retail[1], limits["aov"])
        extra = {k: v for k, v in extra.items() if v is not None}
        return _kpi("aov", "Average order value", "usd", means[0], means[1], extra)

    return [
        flow("sessions", "Sessions", "count", "sessions", sessions),
        conversion(),
        flow("revenue", "Revenue", "usd", "revenue", orders),
        average_order_value(),
        flow("net_margin", "Net profit", "usd", "net_margin", orders),
    ]


def _wholesale_note(count: int, previous: Period, latest: Period) -> str:
    first = month_label(previous.start)
    if previous.start.year == latest.start.year:
        first = first[:3]
    months = f"{first} or {month_label(latest.start)}"
    if count == 0:
        return f"retail orders; no wholesale orders in {months}"
    plural = "order" if count == 1 else "orders"
    return f"retail orders; {count} wholesale {plural} left out (see the Order value card)"
