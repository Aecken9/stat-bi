"""The NovaCart story through the live API, and the blindspot rules that tell it."""

import datetime as dt
from typing import Any

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from app import schemas as s
from app.services import blindspots as b
from app.services.timeseries import analyze_timeseries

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
    assert spots["multiple_testing"]["title"] == "No campaign survives multiple-testing correction"
    assert "22.2% on 18 sessions" in spots["multiple_testing"]["summary"]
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
    assert evidence["shift_pct"] == pytest.approx(20.80, abs=0.01)
    assert evidence["shift_pct"] == pytest.approx(
        response["interpretation"]["details"]["statistics"]["shift_pct"]
    )
    (overlay,) = chart(api_client, "trend")["lens_overlay"]["changepoints"]
    assert (overlay["device"], overlay["date"]) == ("mobile", "2026-08-12")


@pytest.mark.parametrize("date_from", ["2026-07-29", "2026-08-01", "2026-08-12"])
def test_a_range_that_starts_near_the_step_still_dates_it(api_client, date_from):
    spot = audit(api_client, date_from=date_from)["changepoint"]
    assert spot["evidence"]["date"] == "2026-08-12"
    assert spot["evidence"]["shift_ms"] == pytest.approx(170.44, abs=0.01)
    assert "date_from" not in spot["investigate"]["filters"]
    (shift,) = run_preset(api_client, spot)["changepoints"]
    assert (shift["date"], shift["magnitude"]) == (
        "2026-08-12",
        pytest.approx(spot["evidence"]["shift_ms"]),
    )
    body = {"filters": NOVACART | {"date_from": date_from}, "lens": "statistical"}
    trend = post(api_client, "/api/dashboard/chart/trend", body)
    assert [c["date"] for c in trend["lens_overlay"]["changepoints"]] == ["2026-08-12"]


def trend_shifts(client, **filters) -> list[dict[str, Any]]:
    body = {"filters": NOVACART | filters, "lens": "statistical"}
    return post(client, "/api/dashboard/chart/trend", body)["lens_overlay"]["changepoints"]


@pytest.mark.parametrize(
    ("filters", "shift_ms"),
    [
        ({"date_to": "2026-08-18"}, 165.98),
        ({"date_to": "2026-08-21"}, 164.03),
        ({"date_to": "2026-08-22"}, 162.37),
        ({"tiers": ["VIP"], "date_to": "2026-08-31"}, 168.00),
        ({"regions": ["Pacific NW"], "date_to": "2026-08-24"}, 170.49),
    ],
)
def test_a_range_that_ends_soon_after_the_step_dates_it(api_client, filters, shift_ms):
    # The CUSUM splits alone date these between 07-31 and 08-08.
    spot = audit(api_client, **filters)["changepoint"]
    assert spot["evidence"]["date"] == "2026-08-12"
    assert spot["evidence"]["shift_ms"] == pytest.approx(shift_ms, abs=0.01)
    (shift,) = run_preset(api_client, spot)["changepoints"]
    assert (shift["date"], shift["magnitude"]) == ("2026-08-12", pytest.approx(shift_ms, abs=0.01))
    (overlay,) = trend_shifts(api_client, **filters)
    assert (overlay["date"], overlay["magnitude"]) == (shift["date"], shift["magnitude"])


def test_a_range_that_ends_five_days_after_the_step_reports_none(api_client):
    filters = {"date_to": "2026-08-16"}
    assert "changepoint" not in audit(api_client, **filters)
    assert trend_shifts(api_client, **filters) == []


def test_a_step_split_in_two_is_shown_once_on_the_dashboard(api_client):
    # A small cohort: the engine accepts two rises, which re-dating brings five days apart.
    filters = {"tiers": ["VIP"], "regions": ["West"], "date_to": "2026-09-15"}
    body = {"filters": NOVACART | filters | {"devices": ["mobile"]}}
    body |= {"metric": "checkout_latency_ms", "freq": "D", "horizon": 30}
    found = post(api_client, "/api/statlab/timeseries", body)["changepoints"]
    assert [c["date"] for c in found] == ["2026-08-12", "2026-08-17"]
    assert [c["magnitude"] for c in found] == pytest.approx([122.26, 54.24], abs=0.01)
    spot = audit(api_client, **filters)["changepoint"]
    assert spot["evidence"]["date"] == "2026-08-12"
    assert spot["evidence"]["shift_ms"] == pytest.approx(122.26, abs=0.01)
    mobile = [c for c in trend_shifts(api_client, **filters) if c["device"] == "mobile"]
    assert [c["date"] for c in mobile] == ["2026-08-12"]


@pytest.mark.parametrize("date_to", ["2026-08-26", "2026-08-31", "2026-09-30"])
def test_a_range_that_ends_after_the_step_dates_it(api_client, date_to):
    assert audit(api_client, date_to=date_to)["changepoint"]["evidence"]["date"] == "2026-08-12"


def test_noise_is_not_claimed_when_the_interval_excludes_zero(api_client):
    # 14/82 to 5/75: Fisher's p is 0.053, the interval of the change -20 to -0.4 points.
    assert "phantom_crisis" not in audit(api_client, regions=["Southeast"], devices=["tablet"])


def test_barely_spread_shrunk_rates_are_not_ranked(api_client):
    assert "small_sample" not in audit(api_client, tiers=["Plus"], devices=["mobile"])


def test_a_step_before_the_range_is_not_reported(api_client):
    assert "changepoint" not in audit(api_client, date_from="2026-08-13")


# --- The audit as a whole -------------------------------------------------------------------


def test_default_filters_show_all_seven_blindspots(spots):
    assert sorted(spots) == sorted(ALL_KINDS)
    assert len({spot["id"] for spot in spots.values()}) == 7


def test_every_preset_runs(api_client, spots):
    for spot in spots.values():
        assert run_preset(api_client, spot)["sql"]


@pytest.mark.parametrize(
    ("filters", "gone", "kept"),
    [
        # No mobile sessions, so there is no slow-down; the Simpson pattern also breaks.
        (
            {"devices": ["desktop"]},
            {"changepoint", "simpson", "small_sample", "phantom_crisis"},
            {"whale_skew", "confounding", "multiple_testing"},
        ),
        # Standard accounts hold no wholesale orders, and the promo never looks profitable.
        (
            {"tiers": ["Standard"]},
            {"whale_skew", "confounding", "simpson"},
            {"changepoint", "multiple_testing"},
        ),
        # A range that ends before August cannot contain the latency step or the Q3 surge.
        (
            {"date_to": "2026-06-30"},
            {"changepoint", "whale_skew", "simpson"},
            {"confounding"},
        ),
    ],
)
def test_a_filter_that_removes_a_condition_removes_its_blindspot(api_client, filters, gone, kept):
    found = audit(api_client, **filters)
    assert kept <= set(found)
    assert not gone & set(found)


def test_campaigns_of_one_or_two_sessions_are_not_a_multiple_testing_problem(api_client):
    found = audit(api_client, date_from="2026-03-01", date_to="2026-03-02")
    assert "multiple_testing" not in found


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
    if spot is not None:
        assert "95% interval for the change runs from -" in spot["summary"]
        assert "test" not in spot["evidence"]


def test_phantom_crisis_names_fishers_test_when_cells_are_sparse():
    spot = b.phantom_crisis(monthly((40, 40), (6, 2)), MONTHS, NOVACART)
    evidence = spot["evidence"]
    assert evidence["test"] == "fisher_exact"
    assert evidence["p_value"] == pytest.approx(stats.fisher_exact([[6, 34], [2, 38]]).pvalue)
    assert evidence["z_p_value"] == pytest.approx(2 * stats.norm.sf(abs(evidence["z"])))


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
    noisy = campaigns([500, 500, 500, 500, 500, 15], [50, 62, 40, 55, 45, 4])
    spot = b.small_sample(noisy, NOVACART)
    assert spot["evidence"]["campaign"] == "C6"
    assert spot["summary"].startswith("C6 leads on 15 sessions.")
    many = b.multiple_testing(noisy, NOVACART)
    assert many["evidence"]["campaigns_tested"] == 6
    assert many["title"] == "No campaign stands out from the pooled rate"
    assert "26.7% on 15 sessions" in many["summary"]
    real = campaigns([500, 500, 500, 500, 500, 500], [50, 55, 45, 52, 48, 150])
    assert b.small_sample(real, NOVACART) is None  # the leader is large
    assert b.multiple_testing(real, NOVACART) is None  # and it survives correction
    flat = campaigns([500] * 6, [50, 51, 49, 50, 52, 48])
    assert b.multiple_testing(flat, NOVACART) is None  # nothing looks like a winner
    assert b.multiple_testing(noisy.tail(5), NOVACART) is None  # only four of MIN_N sessions
    tiny = campaigns([2] * 6, [1, 0, 0, 0, 0, 0])
    assert b.multiple_testing(tiny, NOVACART) is None


def test_small_sample_is_silent_when_shrunk_rates_cannot_be_ranked():
    # No more spread than binomial noise: the prior hits its cap and every rate shrinks alike.
    even = campaigns([500, 500, 500, 500, 500, 15], [50, 55, 45, 52, 48, 3])
    shrunk = [row.shrunk_pct for row in b.campaign_shrinkage(even).rows]
    assert max(shrunk) - min(shrunk) < b.SHRUNK_SPREAD_MIN_PP
    assert b.small_sample(even, NOVACART) is None


def test_small_sample_discloses_a_tie_for_the_lead():
    tied = campaigns([500, 500, 500, 500, 500, 4, 2], [50, 80, 30, 65, 40, 2, 1])
    spot = b.small_sample(tied, NOVACART)
    assert spot["evidence"]["campaign"] == "C7"  # the smaller of the two
    assert spot["summary"].startswith("C7 ties with 1 other campaign for the lead on 2 sessions.")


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


@pytest.mark.parametrize(
    ("extra", "flagged", "title"),
    [
        ([4000, 4000, 4000], [True, True, True], "A few wholesale orders drive the AOV surge"),
        ([12000], [True], "One wholesale order drives the AOV surge"),
        # An ordinary-sized wholesale order is not what moved the mean.
        (
            [100, 4000, 4000, 4000],
            [True, False, False, False],
            "A few very large orders drive the AOV surge",
        ),
    ],
)
def test_whale_rule_blames_wholesale_only_when_it_explains_the_surge(extra, flagged, title):
    base = np.random.default_rng(7).normal(98, 10, 500)
    frame = quarter_orders(np.r_[base, extra])
    frame.loc[frame.index[-len(flagged) :], "is_wholesale"] = flagged
    spot = b.whale_skew(frame, QUARTERS, NOVACART)
    assert spot["title"] == title
    count = sum(flagged)
    assert f"holds {count} wholesale order{'' if count == 1 else 's'};" in spot["summary"]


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


@pytest.mark.parametrize("device", ["desktop", "mobile", "tablet"])
def test_latency_shifts_match_the_stat_lab_analysis(novacart, device):
    frame = novacart.execute(
        "SELECT date, device, AVG(checkout_latency_ms) AS value FROM vw_sessions "
        "WHERE device = ? GROUP BY ALL ORDER BY date",
        [device],
    ).df()
    series = pd.Series(frame["value"].to_numpy(), index=pd.DatetimeIndex(frame["date"]))
    expected = analyze_timeseries(series, "D", 1).changepoints
    found = b.latency_shifts(frame)
    assert [(s.date, s.p_value) for s in found] == [(c.date, c.p_value) for c in expected]
    assert [s.magnitude for s in found] == pytest.approx([c.magnitude for c in expected])


@pytest.mark.parametrize(
    ("url", "body"),
    [
        ("/api/dashboard/blindspots", {"filters": NOVACART}),
        ("/api/dashboard/chart/trend", STATISTICAL),
    ],
)
def test_latency_detection_fits_no_forecast(api_client, monkeypatch, url, body):
    def unwanted(*args, **kwargs):
        raise AssertionError("an ETS model was fitted")

    monkeypatch.setattr("app.services.timeseries.ETSModel", unwanted)
    post(api_client, url, body)


@pytest.mark.parametrize(
    ("shifts", "pieces"),
    [
        ([(12, 120.0), (17, 55.0)], {1}),  # one rise in two pieces: the larger stays
        ([(7, 40.0), (12, 130.0)], {0}),
        ([(12, 120.0), (26, 55.0)], set()),  # a minimum segment apart: two shifts
        ([(12, 120.0), (17, -55.0)], set()),  # opposite directions
        ([(12, -120.0), (17, -55.0)], {1}),
        ([(1, 90.0), (10, 80.0), (19, 70.0)], {1, 2}),
    ],
)
def test_pieces_of_one_transition(shifts, pieces):
    found = [
        s.Changepoint(date=dt.date(2026, 8, day), magnitude=size, p_value=0.001)
        for day, size in shifts
    ]
    assert b._lesser_pieces(found, 14) == pieces


def test_changepoint_rule_reports_only_shifts_inside_the_window():
    span = (dt.date(2026, 1, 1), dt.date(2026, 7, 19))
    filters = NOVACART | {"date_from": "2026-03-20"}
    spot = b.changepoint(latency(160), filters, span, dt.date(2026, 3, 20))
    assert spot["evidence"]["date"] == "2026-03-22"
    assert spot["investigate"]["filters"] == NOVACART | {"devices": ["mobile"]}
    assert b.changepoint(latency(160), filters, span, dt.date(2026, 3, 23)) is None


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
