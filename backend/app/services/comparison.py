"""Shared comparison-window resolver for Wave 6 endpoints (API.md Wave 6 pin 1b).

Pure function module (no FastAPI imports) used by KPIs, dashboard charts, Channel Economics,
Explore, What-changed, and Automated Root Cause so every period comparison uses one canonical
window definition, label format, and error contract.
"""

from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass
from typing import Literal

from app.schemas import ComparisonMode, ComparisonWindowSpec
from app.services import InsufficientDataError

_MONTH_ABBR = (
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


@dataclass(frozen=True)
class ResolvedComparisonWindow:
    """Resolved current vs. previous calendar bounds and human-readable card label."""

    mode: ComparisonMode
    current_from: dt.date
    current_to: dt.date
    previous_from: dt.date
    previous_to: dt.date
    label: str

    @property
    def per_day_label(self) -> str:
        return f"{self.label} · per day"


def _month_bounds(year: int, month: int) -> tuple[dt.date, dt.date]:
    last_day = calendar.monthrange(year, month)[1]
    return dt.date(year, month, 1), dt.date(year, month, last_day)


def _quarter_bounds(year: int, quarter: int) -> tuple[dt.date, dt.date]:
    start_month = (quarter - 1) * 3 + 1
    end_month = start_month + 2
    return _month_bounds(year, start_month)[0], _month_bounds(year, end_month)[1]


def _full_months_in_range(start: dt.date, end: dt.date) -> list[tuple[dt.date, dt.date, str]]:
    if start > end:
        return []
    found: list[tuple[dt.date, dt.date, str]] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        m_start, m_end = _month_bounds(year, month)
        if m_start >= start and m_end <= end:
            found.append((m_start, m_end, f"{_MONTH_ABBR[month]} {year}"))
        if month == 12:
            year, month = year + 1, 1
        else:
            month += 1
    return found


def _full_quarters_in_range(start: dt.date, end: dt.date) -> list[tuple[dt.date, dt.date, str]]:
    if start > end:
        return []
    found: list[tuple[dt.date, dt.date, str]] = []
    year = start.year
    quarter = (start.month - 1) // 3 + 1
    end_q = (end.year, (end.month - 1) // 3 + 1)
    while (year, quarter) <= end_q:
        q_start, q_end = _quarter_bounds(year, quarter)
        if q_start >= start and q_end <= end:
            found.append((q_start, q_end, f"{year}-Q{quarter}"))
        if quarter == 4:
            year, quarter = year + 1, 1
        else:
            quarter += 1
    return found


def _format_span(start: dt.date, end: dt.date) -> str:
    if start.year == end.year and start.month == end.month:
        m_start, m_end = _month_bounds(start.year, start.month)
        if start == m_start and end == m_end:
            return f"{_MONTH_ABBR[start.month]} {start.year}"
    if start.year == end.year:
        return (
            f"{_MONTH_ABBR[start.month]} {start.day} – "
            f"{_MONTH_ABBR[end.month]} {end.day}, {end.year}"
        )
    return (
        f"{_MONTH_ABBR[start.month]} {start.day}, {start.year} – "
        f"{_MONTH_ABBR[end.month]} {end.day}, {end.year}"
    )


def resolve_comparison_window(
    mode: ComparisonMode | None,
    window: ComparisonWindowSpec | None,
    date_min: dt.date,
    date_max: dt.date,
    *,
    default_mode: Literal["mom", "qoq"] = "mom",
) -> ResolvedComparisonWindow:
    """Resolve `(mode, window)` against `[date_min, date_max]` into concrete period bounds.

    - `ValueError` (HTTP 400 `bad_filter`): inverted dates (`from > to`), missing
      `comparison_window` for `mode == "custom"`, or `comparison_window` supplied for a
      non-custom mode.
    - `InsufficientDataError` (HTTP 422 `insufficient_data`): fewer than two full calendar
      months (`mom`) or full calendar quarters (`qoq`) inside `[date_min, date_max]`.
    """
    if date_min > date_max:
        raise ValueError("date_from cannot be after date_to")

    effective_mode: ComparisonMode = mode or default_mode
    if effective_mode != "custom" and window is not None:
        raise ValueError("comparison_window is only valid when comparison_mode is 'custom'")

    if effective_mode == "custom":
        if window is None:
            raise ValueError("comparison_window is required when comparison_mode is 'custom'")
        if window.current_from > window.current_to:
            raise ValueError("comparison_window.current_from cannot be after current_to")
        if window.previous_from > window.previous_to:
            raise ValueError("comparison_window.previous_from cannot be after previous_to")
        label = (
            f"{_format_span(window.current_from, window.current_to)} vs "
            f"{_format_span(window.previous_from, window.previous_to)}"
        )
        return ResolvedComparisonWindow(
            mode="custom",
            current_from=window.current_from,
            current_to=window.current_to,
            previous_from=window.previous_from,
            previous_to=window.previous_to,
            label=label,
        )

    if effective_mode == "mom":
        months = _full_months_in_range(date_min, date_max)
        if len(months) < 2:
            raise InsufficientDataError(
                "the date range needs at least two full calendar months for a MoM comparison"
            )
        prev, curr = months[-2], months[-1]
        return ResolvedComparisonWindow(
            mode="mom",
            current_from=curr[0],
            current_to=curr[1],
            previous_from=prev[0],
            previous_to=prev[1],
            label=f"{curr[2]} vs {prev[2]}",
        )

    quarters = _full_quarters_in_range(date_min, date_max)
    if len(quarters) < 2:
        raise InsufficientDataError(
            "the date range needs at least two full calendar quarters for a QoQ comparison"
        )
    prev_q, curr_q = quarters[-2], quarters[-1]
    return ResolvedComparisonWindow(
        mode="qoq",
        current_from=curr_q[0],
        current_to=curr_q[1],
        previous_from=prev_q[0],
        previous_to=prev_q[1],
        label=f"{curr_q[2]} vs {prev_q[2]}",
    )
