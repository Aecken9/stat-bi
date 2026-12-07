"""The KPI strip: latest full month against the month before it.

Each KPI is tested on the unit its value is built from: conversion on sessions (two-proportion
z), average order value on orders (Welch, since the value is a mean), and the three monthly
totals on their daily values (Welch on the per-day means, so a 30-day month is not penalised
against a 31-day one). A total's interval is the interval of its daily mean times the days.
"""

from typing import Any

import numpy as np

from app.routers.common import Queries, daily_series, date_range
from app.schemas import Filters, KpisRequest, KpiThresholds, Lens
from app.services import InsufficientDataError, bi_queries
from app.services.blindspots import ALPHA, MIN_N, Period, last_two_months
from app.services.hypothesis import ComparisonResult, compare_two_groups, wilson_ci


def _test(previous: np.ndarray, latest: np.ndarray, kind: str) -> ComparisonResult | None:
    if min(previous.size, latest.size) < 2:
        return None
    return compare_two_groups(previous, latest, kind, n_boot=1)


def _lens(
    test: ComparisonResult | None, testable: bool, interval: tuple[float, float]
) -> dict[str, Any]:
    p_value = None if test is None or not testable else test.p_value
    if p_value is None:
        badge, p_value = "warning", 1.0
    else:
        badge = "signal" if p_value < ALPHA else "noise"
    return {"ci_low": interval[0], "ci_high": interval[1], "p_value": p_value, "badge": badge}


def _kpi(
    kpi_id: str, label: str, unit: str, previous: float, value: float, lens: dict[str, Any] | None
) -> dict[str, Any]:
    delta = None if previous == 0 else 100 * (value - previous) / abs(previous)  # no base
    kpi = {"id": kpi_id, "label": label, "value": value, "unit": unit}
    kpi |= {"previous": previous, "delta_pct": delta}
    if lens is not None:
        kpi["lens"] = lens
    return kpi


def kpis_response(queries: Queries, body: KpisRequest) -> dict[str, Any]:
    """The response without its SQL trace (Wave 5 pin 2 adds `comparison_window` here)."""
    return {"kpis": build_kpis(queries, body.filters, body.lens, body.thresholds)}


def build_kpis(
    queries: Queries, filters: Filters, lens: Lens, thresholds: KpiThresholds | None = None
) -> list[dict[str, Any]]:
    months = last_two_months(*date_range(queries, filters))
    if months is None:
        raise InsufficientDataError("the date range needs at least two full calendar months")
    previous, latest = months
    window = filters.model_copy(update={"date_from": previous.start, "date_to": latest.end})
    rows = queries.run(bi_queries.get_monthly_kpis, window).set_index("period")

    def monthly(month: Period, column: str) -> float:
        return float(rows.loc[month.label, column]) if month.label in rows.index else 0.0

    sessions = [int(monthly(m, "sessions")) for m in months]
    orders = [int(monthly(m, "orders")) for m in months]
    statistical = lens == "statistical"

    def total(kpi_id: str, label: str, unit: str, column: str, counts: list[int]) -> dict[str, Any]:
        values = [monthly(m, column) for m in months]
        overlay = None
        if statistical:
            frame = queries.run(bi_queries.get_daily_series, window, metric=column)
            days = [daily_series(frame, m.start, m.end, 0.0).to_numpy() for m in months]
            test = _test(days[0], days[1], "welch")
            group = test.groups[1]
            low, high = group.ci_low * days[1].size, group.ci_high * days[1].size
            if column != "net_margin":  # counts and revenue cannot be negative
                low = max(low, 0.0)
            overlay = _lens(test, min(counts) >= MIN_N, (low, high))
        return _kpi(kpi_id, label, unit, values[0], values[1], overlay)

    def conversion() -> dict[str, Any]:
        values = [monthly(m, "conversion_pct") for m in months]
        overlay = None
        if statistical:
            samples = [
                np.r_[np.ones(k), np.zeros(n - k)] for k, n in zip(orders, sessions, strict=True)
            ]
            interval = (0.0, 100.0)
            if sessions[1]:
                wilson = wilson_ci(orders[1], sessions[1])
                interval = (wilson.ci_low_pct, wilson.ci_high_pct)
            test = _test(samples[0], samples[1], "two_proportion")
            overlay = _lens(test, min(sessions) >= MIN_N, interval)
        return _kpi("conversion", "Conversion rate", "pct", values[0], values[1], overlay)

    def average_order_value() -> dict[str, Any]:
        values = [monthly(m, "aov") for m in months]
        overlay = None
        if statistical:
            frame = queries.run(bi_queries.get_month_orders, filters, [m.label for m in months])
            samples = [
                frame.loc[frame["period"] == m.label, "gross_revenue"].to_numpy(dtype=float)
                for m in months
            ]
            test = _test(samples[0], samples[1], "welch")
            interval = (values[1], values[1])
            own = _test(samples[1], samples[1], "welch")  # the latest month's own t interval
            if own is not None:
                interval = (max(own.groups[1].ci_low, 0.0), own.groups[1].ci_high)
            overlay = _lens(test, min(orders) >= MIN_N, interval)
            overlay["median"] = float(np.median(samples[1])) if samples[1].size else 0.0
        return _kpi("aov", "Average order value", "usd", values[0], values[1], overlay)

    return [
        total("sessions", "Sessions", "count", "sessions", sessions),
        conversion(),
        total("revenue", "Revenue", "usd", "revenue", orders),
        average_order_value(),
        total("net_margin", "Net margin", "usd", "net_margin", orders),
    ]
