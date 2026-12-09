"""Statistical & API tests for Trend upgrades (expected-range, metric picker, small multiples)."""

from __future__ import annotations

import calendar
import math

import numpy as np
import pytest
from scipy import stats

from app import schemas as s
from app.services.viz_trend import (
    TREND_METRICS,
    compute_expected_range,
)

NOVACART = {"dataset": "novacart"}


# --- Pure statistical tests: expected-range prediction band ---------------------------------


def test_expected_range_exact_t_prediction_interval_formula():
    """Verify mean +/- t_{df, 0.975} * s * sqrt(1 + 1/k) at k = 3, 4, 5, 6."""
    rates = [12.0, 13.0, 12.5, 13.5, 12.8, 13.2, 11.9]
    points = [{"period": f"2026-0{i + 1}", "conversion_pct": rate} for i, rate in enumerate(rates)]
    entries = compute_expected_range(points, "conversion_pct")
    # First 3 months (k = 0, 1, 2) omitted; months 4..7 have k = 3, 4, 5, 6.
    assert [e.period for e in entries] == ["2026-04", "2026-05", "2026-06", "2026-07"]
    assert [e.k for e in entries] == [3, 4, 5, 6]

    for idx, entry in enumerate(entries, start=3):
        prior = np.array(rates[max(0, idx - 6) : idx], dtype=float)
        k = prior.size
        mean = float(prior.mean())
        sd = float(prior.std(ddof=1))
        t_crit = float(stats.t.ppf(0.975, k - 1))
        half = t_crit * sd * math.sqrt(1.0 + 1.0 / k)
        assert entry.t_crit == pytest.approx(t_crit)
        assert entry.low == pytest.approx(max(0.0, mean - half))
        assert entry.high == pytest.approx(min(100.0, mean + half))

    # Small-k caveat: k = 3 (df = 2) uses t_{2, 0.975} ~= 4.3027.
    assert entries[0].t_crit == pytest.approx(4.3026527, abs=1e-5)


def test_expected_range_normalizes_flow_metrics_for_calendar_days():
    """Constant daily flow across 28-, 30-, and 31-day months yields a tight exact band."""
    # Exact daily rate = 1000 USD/day across Jan(31), Feb(28), Mar(31), Apr(30), May(31).
    daily_rate = 1000.0
    periods = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05"]
    points = [
        {
            "period": p,
            "revenue": daily_rate * calendar.monthrange(2026, int(p.split("-")[1]))[1],
            "sessions": int(100 * calendar.monthrange(2026, int(p.split("-")[1]))[1]),
        }
        for p in periods
    ]

    rev_entries = compute_expected_range(points, "revenue")
    assert [e.period for e in rev_entries] == ["2026-04", "2026-05"]
    # Apr (30d) -> 30,000; May (31d) -> 31,000 (zero SD on daily rate).
    assert rev_entries[0].low == pytest.approx(30_000.0)
    assert rev_entries[0].high == pytest.approx(30_000.0)
    assert rev_entries[1].low == pytest.approx(31_000.0)
    assert rev_entries[1].high == pytest.approx(31_000.0)
    assert all(e.calendar_normalized for e in rev_entries)

    # With slight variation on 30- vs 31-day months, verify exact per-day scaling.
    noisy_daily = [1000.0, 1050.0, 950.0, 1020.0]
    noisy_periods = ["2026-04", "2026-05", "2026-06", "2026-07"]  # 30, 31, 30, 31 days
    noisy_pts = [
        {
            "period": p,
            "revenue": r * calendar.monthrange(2026, int(p.split("-")[1]))[1],
        }
        for p, r in zip(noisy_periods, noisy_daily, strict=True)
    ]
    (july,) = compute_expected_range(noisy_pts, "revenue")
    prior = np.array(noisy_daily[:3])
    half_daily = float(stats.t.ppf(0.975, 2)) * float(prior.std(ddof=1)) * math.sqrt(1 + 1 / 3)
    assert july.low == pytest.approx((prior.mean() - half_daily) * 31)
    assert july.high == pytest.approx((prior.mean() + half_daily) * 31)


def test_expected_range_floors_non_negative_metrics_and_handles_short_series():
    """High-variance non-negative series floor low at 0; < 4 months yields empty list."""
    points = [
        {"period": "2026-01", "orders": 5},
        {"period": "2026-02", "orders": 200},
        {"period": "2026-03", "orders": 10},
        {"period": "2026-04", "orders": 50},
    ]
    (entry,) = compute_expected_range(points, "orders")
    assert entry.low == 0.0
    assert entry.high > 200.0

    # Fewer than 4 months -> no prior 3-month window exists.
    assert compute_expected_range(points[:3], "orders") == []


# --- Live API tests: trend metric picker, expected_range & small multiples ------------------


def test_trend_expected_range_on_novacart_conversion_and_revenue(api_client, novacart):
    """Re-derive Nov 2026 expected_range from vw_monthly_kpis for conversion and revenue."""
    monthly = novacart.execute(
        "SELECT strftime(month, '%Y-%m') AS period, 100.0 * conversion_rate AS conv, "
        "revenue FROM vw_monthly_kpis ORDER BY month"
    ).df()
    assert len(monthly) == 12
    assert monthly.iloc[-1]["period"] == "2026-11"

    # 1. Conversion rate (non-flow, trailing 6 months = May..Oct 2026).
    conv_res = api_client.post(
        "/api/dashboard/chart/trend",
        json={"filters": NOVACART, "lens": "statistical", "options": {"metric": "conversion_pct"}},
    )
    assert conv_res.status_code == 200, conv_res.text
    conv_body = conv_res.json()
    overlay = s.TrendLensAdditions.model_validate(conv_body["lens_overlay"])
    assert overlay.expected_range is not None
    assert len(overlay.expected_range) == 9  # Mar..Nov 2026
    nov_conv = overlay.expected_range[-1]
    assert nov_conv.period == "2026-11" and nov_conv.metric == "conversion_pct"

    prior_conv = monthly.iloc[5:11]["conv"].to_numpy(dtype=float)
    half_c = float(stats.t.ppf(0.975, 5)) * float(prior_conv.std(ddof=1)) * math.sqrt(1 + 1 / 6)
    assert nov_conv.low == pytest.approx(prior_conv.mean() - half_c, abs=1e-4)
    assert nov_conv.high == pytest.approx(prior_conv.mean() + half_c, abs=1e-4)
    assert conv_body["lens_overlay"]["expected_range_meta"]["window_counts"]["2026-03"] == 3
    assert conv_body["lens_overlay"]["expected_range_meta"]["window_counts"]["2026-11"] == 6

    # 2. Revenue (flow, calendar-day normalized over May..Oct 2026 scaled to Nov's 30 days).
    rev_res = api_client.post(
        "/api/dashboard/chart/trend",
        json={"filters": NOVACART, "lens": "statistical", "options": {"metric": "revenue"}},
    )
    assert rev_res.status_code == 200, rev_res.text
    rev_overlay = s.TrendLensAdditions.model_validate(rev_res.json()["lens_overlay"])
    assert rev_overlay.expected_range is not None
    nov_rev = rev_overlay.expected_range[-1]
    assert nov_rev.period == "2026-11" and nov_rev.metric == "revenue"

    prior_days = np.array(
        [calendar.monthrange(2026, m)[1] for m in (5, 6, 7, 8, 9, 10)], dtype=float
    )
    prior_daily_rev = monthly.iloc[5:11]["revenue"].to_numpy(dtype=float) / prior_days
    half_r = (
        float(stats.t.ppf(0.975, 5)) * float(prior_daily_rev.std(ddof=1)) * math.sqrt(1 + 1 / 6)
    )
    assert nov_rev.low == pytest.approx(max(0.0, (prior_daily_rev.mean() - half_r) * 30), abs=1e-2)
    assert nov_rev.high == pytest.approx((prior_daily_rev.mean() + half_r) * 30, abs=1e-2)


@pytest.mark.parametrize("metric", TREND_METRICS)
def test_trend_supports_every_pinned_metric(api_client, metric):
    res = api_client.post(
        "/api/dashboard/chart/trend",
        json={"filters": NOVACART, "lens": "statistical", "options": {"metric": metric}},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body["data"]["points"]) == 12
    assert all(metric in pt for pt in body["data"]["points"])
    overlay = s.TrendLensAdditions.model_validate(body["lens_overlay"])
    assert overlay.expected_range is not None
    assert all(pt.metric == metric and pt.low <= pt.high for pt in overlay.expected_range)


@pytest.mark.parametrize(
    ("split_by", "option_key"),
    [
        ("device", "devices"),
        ("region", "regions"),
    ],
)
def test_trend_small_multiples_sum_to_overall_totals(api_client, novacart, split_by, option_key):
    expected_groups = api_client.get("/api/dashboard/filter-options?dataset=novacart").json()[
        option_key
    ]
    res = api_client.post(
        "/api/dashboard/chart/trend",
        json={
            "filters": NOVACART,
            "lens": "statistical",
            "options": {"metric": "revenue", "split_by": split_by},
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    additions = s.TrendDataAdditions.model_validate(body["data"])
    assert additions.small_multiples is not None
    assert [m.group for m in additions.small_multiples] == expected_groups

    # Sum of sessions and revenue across facets equals the overall monthly totals every month.
    overall_by_period = {pt["period"]: pt for pt in body["data"]["points"]}
    for period, overall in overall_by_period.items():
        facet_sessions = sum(
            next(p["sessions"] for p in m.points if p["period"] == period)
            for m in additions.small_multiples
        )
        facet_revenue = sum(
            next(p["revenue"] for p in m.points if p["period"] == period)
            for m in additions.small_multiples
        )
        assert facet_sessions == overall["sessions"]
        assert facet_revenue == pytest.approx(overall["revenue"], abs=0.05)

    # Every SQL trace executes cleanly on vw_*.
    for entry in body["sql"]:
        assert entry["sql"].count("?") == len(entry["params"])
        assert "vw_" in entry["sql"]
        assert novacart.execute(entry["sql"], entry["params"]).fetchall()
