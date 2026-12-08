"""Edge cases of the KPI verdicts and the bridge payload (`services/kpi_stats.py`)."""

import math

import numpy as np
import pandas as pd
import pytest

from app import schemas as s
from app.services import InsufficientDataError
from app.services.kpi_stats import (
    BridgeInput,
    aov_verdict,
    bridge_data,
    comparison_window,
    conversion_verdict,
    flow_verdict,
)

OCT = pd.date_range("2026-10-01", "2026-10-31")
NOV = pd.date_range("2026-11-01", "2026-11-30")


def test_comparison_window_reads_like_pin_5():
    assert comparison_window(OCT[0].date(), NOV[0].date()) == "Nov 2026 vs Oct 2026"
    assert comparison_window(OCT[0].date(), NOV[0].date(), per_day=True) == (
        "Nov 2026 vs Oct 2026 · per day"
    )


def test_a_flow_with_the_same_daily_level_is_no_meaningful_change():
    rng = np.random.default_rng(20261203)
    a, b = rng.normal(1000, 50, 31), rng.normal(1000, 50, 30)
    change = flow_verdict(a, b, OCT, NOV, 5.0)
    verdict = s.Verdict.model_validate(change.verdict)
    assert verdict.state == "no_meaningful_change"
    assert verdict.estimate == pytest.approx(100 * (b.mean() / a.mean() - 1))
    assert verdict.tost_p < 0.025


def test_a_constant_flow_is_known_exactly():
    change = flow_verdict(np.full(31, 10.0), np.full(30, 12.0), OCT, NOV, 5.0)
    verdict = change.verdict
    assert verdict["estimate"] == pytest.approx(20.0)
    assert verdict["ci_low"] == verdict["ci_high"] == pytest.approx(20.0)
    assert (verdict["state"], verdict["p_value"], verdict["tost_p"]) == ("clear_change", 0.0, 1.0)


@pytest.mark.parametrize(
    ("previous", "enough", "why"),
    [
        (np.zeros(31), True, "zero or negative"),
        (np.full(31, -5.0), True, "zero or negative"),  # a loss-making month has no % change
        (np.full(31, 5.0), False, "Too few"),
    ],
)
def test_a_flow_without_a_base_is_insufficient(previous, enough, why):
    change = flow_verdict(previous, np.full(30, 3.0), OCT, NOV, 5.0, enough=enough)
    verdict = s.Verdict.model_validate(change.verdict)
    assert verdict.state == "insufficient_data" and verdict.estimate is None
    assert why in verdict.method


def test_a_flow_whose_base_is_not_clearly_above_zero_is_insufficient():
    # A mean of 1 with a standard deviation of 10 over 31 days: the base's own 95% interval
    # (about ±3.7) includes zero, so the ratio's interval is unbounded.
    rng = np.random.default_rng(20261203)
    previous = rng.normal(0, 10, 31)
    previous += 1 - previous.mean()
    change = flow_verdict(previous, np.full(30, 3.0), OCT, NOV, 5.0)
    verdict = s.Verdict.model_validate(change.verdict)
    assert verdict.state == "insufficient_data" and verdict.estimate is None
    assert "too close to zero" in verdict.method
    assert change.per_day_previous == pytest.approx(1.0)


def clusters(customers: list[int | None], sessions: list[int], orders: list[int]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "customer_id": pd.array(customers, dtype="Int64"),
            "sessions": sessions,
            "orders": orders,
        }
    )


def wilson(k: float, n: float) -> tuple[float, float]:
    z = 1.959963984540054
    p = k / n
    centre, half = p + z**2 / (2 * n), z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2))
    return (centre - half) / (1 + z**2 / n), (centre + half) / (1 + z**2 / n)


def test_conversion_without_repeat_customers_is_newcombe():
    # Every session its own cluster: the design effect is G/(G - 1) = 800/799.
    a = clusters([None] * 400, [1] * 400, [1] * 40 + [0] * 360)
    b = clusters([None] * 400, [1] * 400, [1] * 60 + [0] * 340)
    change = conversion_verdict(a, b, 0.5)
    deff = 800 / 799
    assert change.design_effect == pytest.approx(deff)
    # Newcombe (1998) method 10 on the effective counts, by hand from Wilson bounds.
    (la, ua), (lb, ub) = wilson(40 / deff, 400 / deff), wilson(60 / deff, 400 / deff)
    low = 0.05 - math.hypot(0.15 - lb, ua - 0.10)
    high = 0.05 + math.hypot(ub - 0.15, 0.10 - la)
    verdict = change.verdict
    assert verdict["estimate"] == pytest.approx(5.0)
    assert (verdict["ci_low"], verdict["ci_high"]) == pytest.approx((100 * low, 100 * high))
    assert verdict["state"] == "clear_change" and verdict["p_value"] < 0.05


def test_clustered_conversion_widens_the_interval():
    # Twenty loyal customers who either always or never buy: strong clustering.
    customers = list(range(20))
    a = clusters(customers, [20] * 20, [20] * 4 + [0] * 16)
    b = clusters(customers, [20] * 20, [20] * 6 + [0] * 14)
    change = conversion_verdict(a, b, 0.5)
    assert change.design_effect > 5
    plain = conversion_verdict(
        clusters([None] * 400, [1] * 400, [1] * 80 + [0] * 320),
        clusters([None] * 400, [1] * 400, [1] * 120 + [0] * 280),
        0.5,
    )
    width = change.verdict["ci_high"] - change.verdict["ci_low"]
    assert width > 2 * (plain.verdict["ci_high"] - plain.verdict["ci_low"])
    assert change.verdict["estimate"] == pytest.approx(plain.verdict["estimate"])


def test_a_design_effect_below_one_is_floored():
    # The same 400 customers in both months, one session each month, and the same buyers:
    # p_b - p_a varies far less than two independent binomials, so the raw deff is near 0.
    customers = list(range(400))
    orders_a = [1] * 40 + [0] * 360
    orders_b = [1] * 40 + [1] * 10 + [0] * 350
    change = conversion_verdict(
        clusters(customers, [1] * 400, orders_a), clusters(customers, [1] * 400, orders_b), 0.5
    )
    assert change.design_effect < 0.2  # reported raw; the counts use the floor
    assert "(floored at 1)" in change.verdict["method"]
    assert "effective sessions 400 vs 400" in change.verdict["method"]
    # At deff = 1 the interval is plain Newcombe on the raw counts.
    (la, ua), (lb, ub) = wilson(40, 400), wilson(50, 400)
    low = 0.025 - math.hypot(0.125 - lb, ua - 0.10)
    high = 0.025 + math.hypot(ub - 0.125, 0.10 - la)
    verdict = change.verdict
    assert (verdict["ci_low"], verdict["ci_high"]) == pytest.approx((100 * low, 100 * high))


def test_conversion_with_few_sessions_is_insufficient():
    tiny = clusters([None] * 10, [1] * 10, [1] + [0] * 9)
    verdict = conversion_verdict(tiny, tiny, 0.5).verdict
    assert verdict["state"] == "insufficient_data" and verdict["unit"] == "pp"


def test_aov_with_few_orders_is_insufficient():
    verdict = aov_verdict(np.arange(10.0), np.arange(40.0), 5.0)
    assert verdict["state"] == "insufficient_data" and verdict["basis"] == "mean"


def month(days: int, sessions: float, orders: float, revenue: float, profit: float) -> BridgeInput:
    def flat(total: float) -> np.ndarray:
        return np.full(days, total / days)

    return BridgeInput(flat(sessions), flat(orders), flat(revenue), flat(profit))


def test_an_unchanged_total_still_splits():
    # Same revenue, but fewer days with more traffic: the steps cancel and still sum to $0.
    data = bridge_data(month(31, 3100, 310, 31000, 9000), month(30, 3100, 310, 31000, 9000),
                       "revenue")  # fmt: skip
    steps = {step["id"]: step for step in data["steps"]}
    assert data["total_usd"] == pytest.approx(0, abs=1e-9)
    assert data["total_log_change"] == pytest.approx(0, abs=1e-12)
    assert steps["calendar_days"]["effect_usd"] == pytest.approx(31000 * math.log(30 / 31))
    assert sum(step["effect_usd"] for step in data["steps"]) == pytest.approx(0, abs=1e-9)
    s.RevenueBridgeData.model_validate(data)


def test_a_negative_margin_cannot_be_logged():
    with pytest.raises(InsufficientDataError, match="net margin %"):
        bridge_data(month(31, 3100, 310, 31000, 900), month(30, 3000, 300, 30000, -50),
                    "net_profit")  # fmt: skip
