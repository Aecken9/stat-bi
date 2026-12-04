"""The NovaCart story through the live API, and the blindspot rules that tell it."""

import datetime as dt
from typing import Any

import numpy as np
import pandas as pd
import pytest

from app import schemas as s
from app.services import blindspots as b

NOVACART = {"dataset": "novacart"}
STATISTICAL = {"filters": NOVACART, "lens": "statistical"}
ALL_KINDS = list(s.BlindspotKind.__args__)


def post(client, url: str, body: dict[str, Any]) -> Any:
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def audit(client, **filters) -> dict[str, dict[str, Any]]:
    body = {"filters": NOVACART | filters}
    spots = post(client, "/api/dashboard/blindspots", body)["blindspots"]
    return {spot["kind"]: spot for spot in spots}


@pytest.fixture(scope="module")
def spots(api_client) -> dict[str, dict[str, Any]]:
    return audit(api_client)


def run_preset(client, spot: dict[str, Any]) -> Any:
    preset = spot["investigate"]
    body = {"filters": preset["filters"], **preset["params"]}
    return post(client, f"/api/statlab/{preset['module']}", body)


def chart(client, chart_id: str) -> Any:
    return post(client, f"/api/dashboard/chart/{chart_id}", STATISTICAL)


# --- The planted traps ----------------------------------------------------------------------


def test_t1_the_november_conversion_drop_is_noise(api_client, spots):
    kpis = post(api_client, "/api/dashboard/kpis", STATISTICAL)["kpis"]
    kpi = next(k for k in kpis if k["id"] == "conversion")
    assert kpi["previous"] == pytest.approx(100 * 600 / 4620)
    assert kpi["value"] == pytest.approx(100 * 550 / 4480)
    assert kpi["delta_pct"] == pytest.approx(-5.469, abs=0.001)
    assert kpi["lens"]["badge"] == "noise"
    assert kpi["lens"]["p_value"] == pytest.approx(0.3080, abs=1e-4)

    spot = spots["phantom_crisis"]
    assert spot["evidence"]["p_value"] == pytest.approx(kpi["lens"]["p_value"])
    assert spot["evidence"]["z"] == pytest.approx(-1.019, abs=0.001)
    result = run_preset(api_client, spot)["result"]
    assert [g["successes"] for g in result["groups"]] == [600, 550]
    assert result["p_value"] == pytest.approx(spot["evidence"]["p_value"])


def test_t2_the_channel_overlay_flags_simpsons_paradox(api_client, spots):
    body = chart(api_client, "channel")
    data, overlay = body["data"], body["lens_overlay"]
    assert data["periods"] == ["2026-Q2", "2026-Q3"]
    assert all(r["q3"]["conversion_pct"] > r["q2"]["conversion_pct"] for r in data["rows"])
    assert data["overall"]["q3"]["conversion_pct"] < data["overall"]["q2"]["conversion_pct"]
    assert (data["overall"]["q2"]["spend"], data["overall"]["q3"]["spend"]) == (12975.0, 15709.0)
    assert overlay["simpson_detected"] is True
    kitagawa = overlay["kitagawa"]
    assert kitagawa["rate_effect_pp"] == pytest.approx(0.589, abs=0.001)
    assert kitagawa["mix_effect_pp"] == pytest.approx(-0.982, abs=0.001)
    assert kitagawa["total_change_pp"] == pytest.approx(
        kitagawa["rate_effect_pp"] + kitagawa["mix_effect_pp"]
    )
    for row in overlay["channels"]:
        assert row["q2_ci_pct"][0] < row["q2_ci_pct"][1]

    spot = spots["simpson"]
    assert spot["evidence"]["mix_effect_pp"] == pytest.approx(kitagawa["mix_effect_pp"])
    assert spot["evidence"]["paid_social_share_change_pp"] == pytest.approx(13.86, abs=0.01)
    assert run_preset(api_client, spot)["result"]["relative_lift_pct"] < 0


def test_t3_the_top_campaign_is_a_small_sample(api_client, spots):
    body = chart(api_client, "campaigns")
    rows, overlay = body["data"]["rows"], body["lens_overlay"]
    top = rows[0]
    assert len(rows) == 18
    assert (top["campaign_name"], top["sessions"], top["orders"]) == ("Alumni Pilot", 18, 4)
    assert top["conversion_pct"] == pytest.approx(22.222, abs=0.001)
    assert overlay["n_significant"] == 0
    assert not any(r["significant"] for r in overlay["rows"])
    shown = next(r for r in overlay["rows"] if r["campaign_id"] == top["campaign_id"])
    assert (shown["raw_rank"], shown["shrunk_rank"]) == (1, 7)
    assert shown["shrunk_pct"] == pytest.approx(14.221, abs=0.001)

    small = spots["small_sample"]["evidence"]
    assert small["campaign"] == "Alumni Pilot"
    assert (small["n_sessions"], small["shrunk_rank"]) == (18, 7)
    many = spots["multiple_testing"]["evidence"]
    assert (many["campaigns_tested"], many["significant_after_bh"]) == (18, 0)
    assert many["min_q_value"] == pytest.approx(0.2647, abs=1e-4)
    result = run_preset(api_client, spots["multiple_testing"])["result"]
    assert result["n_significant"] == 0
    assert min(g["q_value"] for g in result["groups"]) == pytest.approx(many["min_q_value"])
    assert run_preset(api_client, spots["small_sample"])["result"]["groups"][0]["n"] == 18


def test_t4_mean_order_value_rises_while_the_median_falls(api_client, spots):
    body = chart(api_client, "aov")
    q2, q3 = body["data"]["quarters"]
    assert q3["mean_order_value"] / q2["mean_order_value"] - 1 == pytest.approx(0.1765, abs=1e-4)
    assert q3["median_order_value"] / q2["median_order_value"] - 1 == pytest.approx(
        -0.0397, abs=1e-4
    )
    overlay = body["lens_overlay"]
    assert len(overlay["wholesale_values"]) == 6
    later = overlay["distributions"][1]
    assert later["skew"] == pytest.approx(18.37, abs=0.01)
    # The dashboard's client-side "exclude top 1%" rule, over every order of the quarter.
    values = np.array(later["values"])
    assert values.size == q3["orders"]
    assert later["mean_excl_top1pct"] == pytest.approx(
        values[values <= np.quantile(values, 0.99)].mean()
    )

    spot = spots["whale_skew"]
    assert spot["evidence"]["mean_change_pct"] == pytest.approx(17.65, abs=0.01)
    assert spot["evidence"]["median_change_pct"] == pytest.approx(-3.97, abs=0.01)
    assert spot["evidence"]["mean_change_excl_top1pct"] == pytest.approx(-3.29, abs=0.01)
    assert spot["evidence"]["wholesale_orders"] == 6
    summary = run_preset(api_client, spot)["summary"]
    assert summary["n"] == q3["orders"]
    assert summary["skew"] == pytest.approx(spot["evidence"]["skew"])


def test_t5_the_promo_effect_reverses_once_adjusted(api_client, spots):
    response = run_preset(api_client, spots["confounding"])
    naive = next(c for c in response["naive"] if c["term"] == "promo")
    adjusted = next(c for c in response["adjusted"] if c["term"] == "promo")
    assert naive["estimate"] == pytest.approx(6.466, abs=0.001)
    assert adjusted["estimate"] == pytest.approx(-41.413, abs=0.001)
    assert adjusted["ci_high"] < 0
    assert max(v["vif"] for v in response["vif"]) < 5
    shares = response["charts"]["promo_share_pct_by_tier"]
    assert shares["VIP"] > 3 * shares["Standard"]
    evidence = spots["confounding"]["evidence"]
    assert evidence["naive_effect_usd"] == pytest.approx(naive["estimate"])
    assert evidence["adjusted_effect_usd"] == pytest.approx(adjusted["estimate"])
    assert evidence["adjusted_p_value"] == pytest.approx(adjusted["p_value"])

    aov = chart(api_client, "aov")
    promo, none = aov["data"]["promo"]
    assert promo["mean_ltv"] > none["mean_ltv"]
    assert promo["mean_net_margin"] - none["mean_net_margin"] == pytest.approx(naive["estimate"])
    assert aov["lens_overlay"]["promo_adjusted"]["estimate"] == pytest.approx(adjusted["estimate"])


def test_t6_mobile_latency_steps_up_in_august(api_client, spots):
    spot = spots["changepoint"]
    response = run_preset(api_client, spot)
    (shift,) = response["changepoints"]
    assert shift["date"] == "2026-08-12"
    assert shift["magnitude"] == pytest.approx(170.44, abs=0.01)
    assert shift["p_value"] <= 0.01
    assert response["interpretation"]["details"]["statistics"]["shift_ms"] == pytest.approx(
        shift["magnitude"]
    )
    evidence = spot["evidence"]
    assert (evidence["date"], evidence["device"]) == ("2026-08-12", "mobile")
    assert evidence["shift_ms"] == pytest.approx(shift["magnitude"])
    assert evidence["shift_pct"] == pytest.approx(20.81, abs=0.01)
    (overlay,) = chart(api_client, "trend")["lens_overlay"]["changepoints"]
    assert (overlay["device"], overlay["date"]) == ("mobile", "2026-08-12")


# --- The audit as a whole -------------------------------------------------------------------


def test_default_filters_show_all_seven_blindspots(spots):
    assert sorted(spots) == sorted(ALL_KINDS)
    assert len({spot["id"] for spot in spots.values()}) == 7


def test_every_preset_runs(api_client, spots):
    for spot in spots.values():
        assert run_preset(api_client, spot)["sql"]


@pytest.mark.parametrize(
    ("filters", "gone"),
    [
        # No mobile sessions, so there is no slow-down; the Simpson pattern also breaks.
        ({"devices": ["desktop"]}, {"changepoint", "simpson", "small_sample", "phantom_crisis"}),
        # Standard accounts hold no wholesale orders, and the promo never looks profitable.
        ({"tiers": ["Standard"]}, {"whale_skew", "confounding", "simpson"}),
        # A range that ends before August cannot contain the latency step or the Q3 surge.
        ({"date_to": "2026-06-30"}, {"changepoint", "whale_skew", "simpson"}),
    ],
)
def test_a_filter_that_removes_a_condition_removes_its_blindspot(api_client, filters, gone):
    found = audit(api_client, **filters)
    assert len(found) < len(ALL_KINDS)
    assert not gone & set(found)


def test_presets_keep_the_request_filters(api_client):
    found = audit(api_client, regions=["West"])
    assert found
    for spot in found.values():
        assert spot["investigate"]["filters"]["regions"] == ["West"]
        run_preset(api_client, spot)


# --- Rules on constructed frames ------------------------------------------------------------


def test_full_periods():
    year = (dt.date(2025, 12, 1), dt.date(2026, 11, 30))
    assert [m.label for m in b.last_two_months(*year)] == ["2026-10", "2026-11"]
    assert [q.label for q in b.last_two_quarters(*year)] == ["2026-Q2", "2026-Q3"]
    assert b.last_two_months(dt.date(2026, 10, 2), dt.date(2026, 11, 30)) is None
    assert b.last_two_quarters(dt.date(2026, 4, 1), dt.date(2026, 9, 29)) is None
    spanning = b.last_two_quarters(dt.date(2025, 10, 1), dt.date(2026, 3, 31))
    assert [q.label for q in spanning] == ["2025-Q4", "2026-Q1"]
    assert b.last_two_months(dt.date(2026, 5, 1), dt.date(2026, 4, 1)) is None


MONTHS = b.last_two_months(dt.date(2026, 10, 1), dt.date(2026, 11, 30))
QUARTERS = b.last_two_quarters(dt.date(2026, 4, 1), dt.date(2026, 9, 30))


def monthly(sessions: tuple[int, int], orders: tuple[int, int]) -> pd.DataFrame:
    return pd.DataFrame(
        {"period": [m.label for m in MONTHS], "sessions": sessions, "orders": orders}
    )


@pytest.mark.parametrize(
    ("sessions", "orders", "fires"),
    [
        ((1000, 1000), (130, 120), True),  # -7.7%, p about 0.5
        ((100_000, 100_000), (13_000, 12_000), False),  # the same drop, now significant
        ((1000, 1000), (130, 129), False),  # too small a drop to alarm anyone
        ((1000, 1000), (120, 130), False),  # a rise
        ((25, 25), (10, 9), False),  # too few sessions
    ],
)
def test_phantom_crisis_rule(sessions, orders, fires):
    spot = b.phantom_crisis(monthly(sessions, orders), MONTHS, NOVACART)
    assert (spot is not None) == fires


def campaigns(sessions: list[int], orders: list[int]) -> pd.DataFrame:
    ids = list(range(1, len(sessions) + 1))
    return pd.DataFrame(
        {
            "campaign_id": ids,
            "campaign_name": [f"C{i}" for i in ids],
            "sessions": sessions,
            "orders": orders,
        }
    )


def test_campaign_rules_need_a_tiny_leader_and_no_survivor():
    noisy = campaigns([500, 500, 500, 500, 500, 15], [50, 55, 45, 52, 48, 3])
    assert b.small_sample(noisy, NOVACART)["evidence"]["campaign"] == "C6"
    assert b.multiple_testing(noisy, NOVACART)["evidence"]["campaigns_tested"] == 6
    real = campaigns([500, 500, 500, 500, 500, 500], [50, 55, 45, 52, 48, 150])
    assert b.small_sample(real, NOVACART) is None  # the leader is large
    assert b.multiple_testing(real, NOVACART) is None  # and it survives correction
    flat = campaigns([500] * 6, [50, 51, 49, 50, 52, 48])
    assert b.multiple_testing(flat, NOVACART) is None  # nothing looks like a winner
    assert b.multiple_testing(noisy.head(4), NOVACART) is None  # too few comparisons


def quarter_orders(later: np.ndarray) -> pd.DataFrame:
    rng = np.random.default_rng(20261203)
    earlier = rng.normal(100, 10, 500)
    return pd.DataFrame(
        {
            "period": ["2026-Q2"] * earlier.size + ["2026-Q3"] * later.size,
            "gross_revenue": np.r_[earlier, later],
            "is_wholesale": False,
        }
    )


def test_whale_rule_needs_the_surge_to_come_from_the_tail():
    rng = np.random.default_rng(7)
    base = rng.normal(98, 10, 500)
    whales = quarter_orders(np.r_[base, [4000, 4000, 4000]])
    spot = b.whale_skew(whales, QUARTERS, NOVACART)
    assert spot["title"] == "A few very large orders drive the AOV surge"
    assert spot["evidence"]["wholesale_orders"] == 0
    assert b.whale_skew(quarter_orders(base + 25), QUARTERS, NOVACART) is None  # everyone rose
    assert b.whale_skew(quarter_orders(base), QUARTERS, NOVACART) is None  # no surge
    assert b.whale_skew(whales, None, NOVACART) is None


def promo_frame(effect: float) -> pd.DataFrame:
    """Orders where VIPs both spend more and use the code far more often."""
    rng = np.random.default_rng(20261203)
    vip = rng.random(4000) < 0.3
    promo = rng.random(4000) < np.where(vip, 0.7, 0.1)
    margin = 50 + 80 * vip + effect * promo + rng.normal(0, 15, 4000)
    return pd.DataFrame(
        {
            "net_margin": margin,
            "promo": promo,
            "tenure_days": rng.integers(366, 900, 4000),
            "tier": np.where(vip, "VIP", "Standard"),
        }
    )


def test_confounding_rule_needs_a_sign_reversal():
    spot = b.confounding(promo_frame(-20.0), NOVACART)
    assert spot["evidence"]["adjusted_effect_usd"] == pytest.approx(-20, abs=2)
    assert b.confounding(promo_frame(20.0), NOVACART) is None
    assert b.confounding(promo_frame(-20.0).head(40), NOVACART) is None


def latency(step: float, back: float = 0.0) -> pd.DataFrame:
    rng = np.random.default_rng(20261203)
    values = 800 + rng.normal(0, 10, 200)
    values[80:] += step
    values[140:] -= back
    days = pd.date_range("2026-01-01", periods=200)
    return pd.DataFrame({"date": days, "device": "mobile", "value": values})


def test_changepoint_rule_needs_a_lasting_slowdown():
    spot = b.changepoint(latency(160), NOVACART)
    assert spot["evidence"]["date"] == "2026-03-22"
    assert spot["evidence"]["shift_pct"] == pytest.approx(20, abs=1)
    assert spot["investigate"]["filters"]["devices"] == ["mobile"]
    assert b.changepoint(latency(0), NOVACART) is None
    assert b.changepoint(latency(-160), NOVACART) is None  # faster is not a blindspot
    assert b.changepoint(latency(40), NOVACART) is None  # 5% is below the threshold
    assert b.changepoint(latency(160, back=160), NOVACART) is None  # it recovered
    assert b.changepoint(latency(160).head(20), NOVACART) is None  # too short


def test_rules_accept_empty_frames():
    empty = pd.DataFrame()
    found = b.detect_blindspots(
        monthly=empty,
        months=MONTHS,
        funnel=empty,
        order_values=empty,
        quarters=QUARTERS,
        campaigns=empty,
        promo_orders=empty,
        latency=empty,
        filters=NOVACART,
    )
    assert found == []
