"""Pure statistical helpers for the Trend chart: expected-range bands and small multiples.

Follows `docs/contracts/API.md` Wave 6 pin 1d and `docs/stats-audit.md` §3 D3 & §7:
- Trailing rolling window of prior months (default max 6, minimum 3 prior months).
- t-based prediction interval: ``mean +/- t_{df, 0.975} * s * sqrt(1 + 1/k)`` with ``df = k - 1``.
- Flow metrics (``sessions``, ``orders``, ``revenue``, ``net_margin``) are normalized per calendar
  day over the trailing window and scaled back by the target month's calendar days so 28-, 30-,
  and 31-day months do not trigger false alarms.
- Non-negative metrics are floored at 0 (and ``conversion_pct`` is capped at 100).
- Pure functions only (no FastAPI imports).
"""

from __future__ import annotations

import calendar
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
from scipy import stats

from app.schemas import TrendMetric

TREND_METRICS: tuple[TrendMetric, ...] = (
    "conversion_pct",
    "revenue",
    "orders",
    "aov",
    "sessions",
    "net_margin",
)

FLOW_METRICS: frozenset[str] = frozenset({"sessions", "orders", "revenue", "net_margin"})
NON_NEGATIVE_METRICS: frozenset[str] = frozenset(
    {"conversion_pct", "revenue", "orders", "aov", "sessions"}
)

DEFAULT_MAX_WINDOW = 6
DEFAULT_MIN_WINDOW = 3
DEFAULT_CI_LEVEL = 0.95


@dataclass(frozen=True)
class ExpectedRangeEntry:
    """One month's trailing-window prediction band plus window diagnostics."""

    period: str
    metric: str
    low: float
    high: float
    k: int
    t_crit: float
    calendar_normalized: bool

    def as_point_dict(self) -> dict[str, Any]:
        """Exact `ExpectedRangePoint` dict (no extra keys)."""
        return {
            "period": self.period,
            "metric": self.metric,
            "low": self.low,
            "high": self.high,
        }


def calendar_days_in_period(period: str) -> int:
    """Return calendar day count for a ``YYYY-MM`` period string."""
    parts = period.split("-")
    if len(parts) < 2:
        raise ValueError(f"Expected YYYY-MM period string, got {period!r}")
    year, month = int(parts[0]), int(parts[1])
    return calendar.monthrange(year, month)[1]


def days_in_range(period: str, date_from: date | None = None, date_to: date | None = None) -> int:
    """Days of the ``YYYY-MM`` month that fall inside ``[date_from, date_to]`` (inclusive).

    With no bounds this is the full calendar length. When a filter truncates a month (e.g.
    ``date_to = 2026-11-15`` leaves 15 days of November), flow metrics must be normalized by the
    days actually observed, otherwise a half-month total looks like a collapse against a band
    built from whole months.
    """
    year, month = int(period.split("-")[0]), int(period.split("-")[1])
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    start = max(first, date_from) if date_from is not None else first
    end = min(last, date_to) if date_to is not None else last
    return max(0, (end - start).days + 1)


def compute_expected_range(
    points: Sequence[Mapping[str, Any]],
    metric: TrendMetric = "conversion_pct",
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    max_window: int = DEFAULT_MAX_WINDOW,
    min_window: int = DEFAULT_MIN_WINDOW,
    ci_level: float = DEFAULT_CI_LEVEL,
) -> list[ExpectedRangeEntry]:
    """Compute trailing-window t-prediction intervals for ``metric`` across monthly ``points``.

    Parameters
    ----------
    points:
        Chronologically ordered monthly point dicts containing ``"period"`` (``"YYYY-MM"``)
        and the numeric ``metric`` key.
    metric:
        One of ``TREND_METRICS``.
    max_window:
        Maximum number of prior months in the rolling baseline (default 6).
    min_window:
        Minimum number of prior months required before emitting a band (default 3).
    ci_level:
        Two-sided prediction interval coverage (default 0.95).
    date_from, date_to:
        The active filter's inclusive date bounds. Flow metrics are normalized per day by the days
        of each baseline month that lie inside the range, and the band is scaled back by the days
        of the target month inside the range (not the full calendar month).
    """
    if metric not in TREND_METRICS:
        raise ValueError(f"Unsupported trend metric {metric!r}")
    if min_window < 2:
        raise ValueError("min_window must be at least 2 (df = k - 1 >= 1)")
    if max_window < min_window:
        raise ValueError("max_window must be >= min_window")
    if not 0 < ci_level < 1:
        raise ValueError("ci_level must be strictly between 0 and 1")

    is_flow = metric in FLOW_METRICS
    is_non_negative = metric in NON_NEGATIVE_METRICS
    alpha = 1.0 - ci_level

    # Extract finite (period, value, days) tuples in chronological order.
    series: list[tuple[str, float, int]] = []
    for pt in points:
        period = str(pt["period"])
        raw = pt.get(metric)
        if raw is None:
            continue
        val = float(raw)
        if not math.isfinite(val):
            continue
        days = days_in_range(period, date_from, date_to)
        if is_flow and days == 0:
            continue
        series.append((period, val, days))

    entries: list[ExpectedRangeEntry] = []
    for idx, (period, _val, target_days) in enumerate(series):
        prior = series[max(0, idx - max_window) : idx]
        k = len(prior)
        if k < min_window:
            continue

        if is_flow:
            baseline = np.array([v / d for _, v, d in prior], dtype=float)
        else:
            baseline = np.array([v for _, v, _ in prior], dtype=float)

        mean = float(np.mean(baseline))
        sd = float(np.std(baseline, ddof=1))
        df = k - 1
        t_crit = float(stats.t.ppf(1.0 - alpha / 2.0, df))
        half = t_crit * sd * math.sqrt(1.0 + 1.0 / k)

        if is_flow:
            low = (mean - half) * target_days
            high = (mean + half) * target_days
        else:
            low = mean - half
            high = mean + half

        if is_non_negative:
            low = max(0.0, low)
            high = max(0.0, high)
        if metric == "conversion_pct":
            high = min(100.0, high)
            low = min(low, high)

        entries.append(
            ExpectedRangeEntry(
                period=period,
                metric=metric,
                low=float(low),
                high=float(high),
                k=k,
                t_crit=t_crit,
                calendar_normalized=is_flow,
            )
        )

    return entries


def build_expected_range_overlay(
    points: Sequence[Mapping[str, Any]],
    metric: TrendMetric = "conversion_pct",
    *,
    date_from: date | None = None,
    date_to: date | None = None,
) -> tuple[list[dict[str, Any]] | None, dict[str, Any] | None]:
    """Return ``(expected_range, expected_range_meta)`` ready for ``TrendLensAdditions``.

    ``expected_range`` contains only ``{period, metric, low, high}`` objects so strict
    ``ExpectedRangePoint`` validation always passes; ``expected_range_meta`` holds the per-period
    trailing window count ``k`` and ``t_crit`` for tooltips and Statistical Details.
    """
    entries = compute_expected_range(points, metric, date_from=date_from, date_to=date_to)
    if not entries:
        return None, None
    range_points = [e.as_point_dict() for e in entries]
    meta = {
        "metric": metric,
        "max_window": DEFAULT_MAX_WINDOW,
        "min_window": DEFAULT_MIN_WINDOW,
        "ci_level": DEFAULT_CI_LEVEL,
        "calendar_normalized": metric in FLOW_METRICS,
        "window_counts": {e.period: e.k for e in entries},
        "t_critical": {e.period: round(e.t_crit, 4) for e in entries},
    }
    return range_points, meta
