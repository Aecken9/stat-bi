"""The Lens cards' statistics (stats-audit D9-D11, D14-D16; API.md Wave 5 pins 1, 4, 5, 10).

Numbers are asserted on the default NovaCart build and re-derived independently where a
library offers the same method (scipy, statsmodels).
"""

import datetime as dt
import re
from typing import Any

import numpy as np
import pandas as pd
import pytest
from scipy import stats
from statsmodels.stats.contingency_tables import StratifiedTable

from app import schemas as s
from app.services import InsufficientDataError
from app.services import blindspots as b

NOVACART = {"dataset": "novacart"}
STATISTICAL = {"filters": NOVACART, "lens": "statistical"}
TRADITIONAL = {"filters": NOVACART, "lens": "traditional"}
CAUSAL = re.compile(
    r"\b(caus\w*|drives?|drove|driven|because|lifted|hurt|due to|led to|leads? to"
    r"|result(s|ed)? in|impact\w*|boost\w*)\b",
    re.I,
)


def post(client, url: str, body: dict[str, Any]) -> Any:
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture(scope="module")
def channel(api_client) -> Any:
    return post(api_client, "/api/dashboard/chart/channel", STATISTICAL)


@pytest.fixture(scope="module")
def campaigns(api_client) -> Any:
    return post(api_client, "/api/dashboard/chart/campaigns", STATISTICAL)


@pytest.fixture(scope="module")
def trend(api_client) -> Any:
    return post(api_client, "/api/dashboard/chart/trend", STATISTICAL)


def counts(data: dict[str, Any]) -> tuple[np.ndarray, ...]:
    rows = data["rows"]
    return tuple(
        np.array([row[q][field] for row in rows], dtype=float)
        for q in ("q2", "q3")
        for field in ("orders", "sessions")
    )


# --- Channel card: Simpson (D9) -------------------------------------------------------------


def test_channel_waterfall_runs_from_q2_to_q3_through_rate_and_mix(channel):
    kitagawa = channel["lens_overlay"]["kitagawa"]
    assert kitagawa["q2_rate_pct"] == pytest.approx(13.064, abs=1e-3)
    assert kitagawa["rate_effect_pp"] == pytest.approx(0.589, abs=1e-3)
    assert kitagawa["mix_effect_pp"] == pytest.approx(-0.982, abs=1e-3)
    assert kitagawa["q3_rate_pct"] == pytest.approx(12.671, abs=1e-3)
    assert kitagawa["q2_rate_pct"] + kitagawa["total_change_pp"] == pytest.approx(
        kitagawa["q3_rate_pct"]
    )
    for key in ("total_change", "rate_effect", "mix_effect"):
        low, high = kitagawa[f"{key}_ci_pp"]
        assert low < kitagawa[f"{key}_pp"] < high, key
    # The mix shift is clearly negative; the channels' own rise is not clear on its own.
    assert kitagawa["mix_effect_ci_pp"][1] < 0
    assert kitagawa["rate_effect_ci_pp"][0] < 0 < kitagawa["rate_effect_ci_pp"][1]
    assert kitagawa["total_change_ci_pp"][0] < 0 < kitagawa["total_change_ci_pp"][1]
    assert channel["lens_overlay"]["resamples"] == 2000


def test_channel_rate_mix_intervals_match_an_independent_bootstrap(channel):
    """The same resampling scheme rebuilt here, with another seed: the 95% limits agree to
    within bootstrap noise."""
    k_a, n_a, k_b, n_b = counts(channel["data"])
    rng = np.random.default_rng(7)

    def draw(k, n):
        trials = rng.multinomial(int(n.sum()), n / n.sum(), size=4000)
        return rng.binomial(trials, k / n).astype(float), trials.astype(float)

    bk_a, bn_a = draw(k_a, n_a)
    bk_b, bn_b = draw(k_b, n_b)
    r_a, r_b = bk_a / bn_a, bk_b / bn_b
    s_a = bn_a / bn_a.sum(axis=1, keepdims=True)
    s_b = bn_b / bn_b.sum(axis=1, keepdims=True)
    rate = 100 * ((r_b - r_a) * (s_a + s_b) / 2).sum(axis=1)
    mix = 100 * ((s_b - s_a) * (r_a + r_b) / 2).sum(axis=1)
    kitagawa = channel["lens_overlay"]["kitagawa"]
    for draws, key in ((rate, "rate_effect_ci_pp"), (mix, "mix_effect_ci_pp")):
        expected = np.quantile(draws, [0.025, 0.975])
        assert kitagawa[key] == pytest.approx(expected, abs=0.06), key


def test_channel_changes_are_the_quarter_differences_with_newcombe_intervals(channel):
    rows = channel["data"]["rows"]
    overlay = channel["lens_overlay"]
    for row, lens in zip(rows, overlay["channels"], strict=True):
        rates = [row[q]["orders"] / row[q]["sessions"] for q in ("q2", "q3")]
        assert lens["change_pp"] == pytest.approx(100 * (rates[1] - rates[0]))
        low, high = lens["change_ci_pp"]
        assert low < lens["change_pp"] < high
        assert low < 0 < high  # no single channel's rise is clear on its own
    email = next(c for c in overlay["channels"] if c["channel"] == "Email")
    assert email["change_pp"] == pytest.approx(1.951, abs=1e-3)
    assert email["change_ci_pp"] == pytest.approx([-0.179, 4.095], abs=1e-3)


def test_channel_sign_test_and_cmh(channel):
    overlay = channel["lens_overlay"]
    assert (overlay["channels_up"], overlay["channels_down"]) == (6, 0)
    assert overlay["sign_test_p"] == pytest.approx(2 * 0.5**6)  # 0.031
    assert overlay["sign_test_p"] == pytest.approx(stats.binomtest(6, 6).pvalue)
    k_a, n_a, k_b, n_b = counts(channel["data"])
    tables = np.stack(
        [[[b_, nb - b_], [a, na - a]] for a, na, b_, nb in zip(k_a, n_a, k_b, n_b, strict=True)]
    )
    reference = StratifiedTable(np.moveaxis(tables, 0, -1))
    assert overlay["cmh_p"] == pytest.approx(reference.test_null_odds(correction=False).pvalue)
    assert overlay["cmh_p"] == pytest.approx(0.1270, abs=1e-4)
    assert overlay["cmh_odds_ratio"] == pytest.approx(reference.oddsratio_pooled)


def test_channel_card_verdict_judges_the_blended_rate(channel):
    verdict = s.Verdict.model_validate(channel["verdict"])
    data = channel["data"]["overall"]
    q2, q3 = (data[q]["orders"] / data[q]["sessions"] for q in ("q2", "q3"))
    assert verdict.estimate == pytest.approx(100 * (q3 - q2))
    assert verdict.estimate == pytest.approx(-0.393, abs=1e-3)
    assert verdict.relative_pct == pytest.approx(100 * (q3 / q2 - 1))
    assert (verdict.unit, verdict.basis, verdict.threshold, verdict.ci_level) == (
        "pp",
        "rate",
        0.5,
        0.95,
    )
    # CI spans 0 and reaches past -0.5 pp: inconclusive (API.md pin 1).
    assert verdict.ci_low < -0.5 < 0 < verdict.ci_high
    assert verdict.state == "inconclusive"
    assert (verdict.ci_low, verdict.ci_high) == pytest.approx((-1.1473, 0.3604), abs=1e-4)
    assert verdict.p_value == pytest.approx(0.3066, abs=1e-4)
    assert verdict.tost_p == pytest.approx(0.3904, abs=1e-4)
    assert channel["comparison_window"] == "2026-Q3 vs 2026-Q2"
    assert channel["evidence_level"] == "descriptive"


def test_traditional_cards_keep_the_window_but_carry_no_verdict(api_client):
    for chart_id, window in (
        ("channel", "2026-Q3 vs 2026-Q2"),
        ("trend", "Dec 2025 – Nov 2026 · monthly"),
        ("campaigns", "Dec 2025 – Nov 2026 · whole range"),
    ):
        body = post(api_client, f"/api/dashboard/chart/{chart_id}", TRADITIONAL)
        assert body["comparison_window"] == window
        assert "verdict" not in body and "lens_overlay" not in body


def test_channel_lens_additions_validate(channel):
    s.ChannelLensAdditions.model_validate(channel["lens_overlay"])


def test_channel_statistics_are_deterministic(api_client, channel):
    again = post(api_client, "/api/dashboard/chart/channel", STATISTICAL)
    assert again["lens_overlay"] == channel["lens_overlay"]
    assert again["verdict"] == channel["verdict"]


# --- Campaigns card: within-channel shrinkage (D10) ------------------------------------------


def test_campaigns_shrink_within_channel_and_report_tau(campaigns):
    overlay = campaigns["lens_overlay"]
    s.CampaignsLensAdditions.model_validate(overlay)
    hierarchy = overlay["hierarchy"]
    assert hierarchy["level"] == "channel"
    # Campaigns within a channel are compatible with no real difference at all (plain REML sits
    # at the lower bound, tau = 0, and pools them fully). The penalized estimate (Chung et al.
    # 2013, W7a) stays positive so each campaign keeps a little signal; its interval, a plain
    # REML profile, still starts at 0.
    assert hierarchy["tau_pp"] == pytest.approx(0.910, abs=1e-3)
    assert hierarchy["tau_at_zero"] is False
    assert hierarchy["omega_pp"] > 0
    assert hierarchy["tau_ci_pp"][0] == 0.0
    assert hierarchy["tau_ci_pp"][1] == pytest.approx(1.847, abs=1e-3)
    assert {c["channel"] for c in hierarchy["channels"]} == {
        "Email",
        "Paid Search",
        "Paid Social",
        "Referral",
    }
    rows = {r["campaign_id"]: r for r in overlay["rows"]}
    for row in campaigns["data"]["rows"]:
        lens = rows[row["campaign_id"]]
        assert lens["cred_low_pct"] < lens["adjusted_pct"] < lens["cred_high_pct"]
        assert 1 <= lens["rank_low"] <= lens["adjusted_rank"] <= lens["rank_high"] <= 18
        assert lens["revenue_per_session"] == pytest.approx(row["revenue"] / row["sessions"])


def test_campaigns_keep_the_t3_numbers_and_add_the_adjusted_rate(campaigns):
    rows = {r["campaign_name"]: r for r in campaigns["data"]["rows"]}
    lens = {r["campaign_id"]: r for r in campaigns["lens_overlay"]["rows"]}
    alumni = lens[rows["Alumni Pilot"]["campaign_id"]]
    assert (alumni["raw_rank"], alumni["shrunk_rank"]) == (1, 7)  # trap T3 unchanged
    assert alumni["shrunk_pct"] == pytest.approx(14.221, abs=1e-3)
    assert alumni["adjusted_pct"] == pytest.approx(14.921, abs=1e-3)  # near Referral's 14.77
    assert (alumni["rank_low"], alumni["rank_high"]) == (1, 13)
    assert alumni["revenue_per_session"] == pytest.approx(491.90 / 18)  # raw: highest of all
    top = min(lens.values(), key=lambda r: r["adjusted_rank"])
    assert next(n for n, r in rows.items() if r["campaign_id"] == top["campaign_id"]) == (
        "Win-Back Series"
    )
    assert top["adjusted_pct"] == pytest.approx(17.911, abs=1e-3)
    # tau > 0: campaigns in one channel no longer share an adjusted rate (before W7a, tau = 0
    # gave exactly four distinct values, ranks [1, 5, 8, 14]), so all 18 ranks differ.
    assert len({round(r["adjusted_pct"], 6) for r in lens.values()}) == 18
    assert sorted(r["adjusted_rank"] for r in lens.values()) == list(range(1, 19))
    email = sorted(
        (r for r in lens.values() if r["adjusted_pct"] > 17.5), key=lambda r: r["adjusted_rank"]
    )
    # Still shrunk hard: Email's four campaigns span 0.18 pp adjusted against 1.17 pp raw.
    assert max(r["adjusted_pct"] for r in email) - min(r["adjusted_pct"] for r in email) < 0.25


def test_campaign_statistics_are_deterministic(api_client, campaigns):
    again = post(api_client, "/api/dashboard/chart/campaigns", STATISTICAL)
    assert again["lens_overlay"] == campaigns["lens_overlay"]


def test_tied_ranks_share_the_better_rank():
    assert b.tied_ranks([13.06967, 17.8, 13.069669, 13.069668, 9.0]) == [2, 1, 2, 2, 5]
    assert b.tied_ranks([3.0, 2.0, 1.0]) == [1, 2, 3]
    assert b.tied_ranks([]) == []


def test_revenue_per_session_does_not_crown_a_small_campaign(campaigns):
    """D10: the second ranking keeps the small-sample discipline. Alumni Pilot has the highest
    raw revenue per session (18 sessions) but is not ranked; its interval is shown."""
    names = {r["campaign_id"]: r for r in campaigns["data"]["rows"]}
    lens = {names[r["campaign_id"]]["campaign_name"]: r for r in campaigns["lens_overlay"]["rows"]}
    model = campaigns["lens_overlay"]["hierarchy"]["revenue_per_session"]
    assert model["min_sessions"] == 30
    alumni = lens["Alumni Pilot"]
    assert max(lens.values(), key=lambda r: r["revenue_per_session"]) is alumni
    unranked = {"revenue_per_session_rank", "revenue_rank_low", "revenue_rank_high"}
    assert not unranked & alumni.keys()  # absent: too few sessions to rank (pin 5)
    low, high = alumni["revenue_per_session_cred_low"], alumni["revenue_per_session_cred_high"]
    assert low < alumni["revenue_per_session_adjusted"] < alumni["revenue_per_session"]
    assert alumni["revenue_per_session_adjusted"] < high
    # Referral's adjusted conversion x Referral's AOV ($111.11); seeded draws for the interval.
    # W7a: tau > 0 (was 16.39 and (11.95, 21.84) with tau = 0)
    assert alumni["revenue_per_session_adjusted"] == pytest.approx(16.58, abs=0.01)
    assert (low, high) == pytest.approx((11.76, 22.88), abs=0.01)
    assert model["aov_tau_usd"] == 0.0
    assert model["order_sd_usd"] == pytest.approx(105.76, abs=0.01)  # retail orders
    email = lens["Win-Back Series"]
    assert email["revenue_per_session_adjusted"] == pytest.approx(24.23, abs=0.01)  # was 24.11
    # The four Email campaigns no longer share one adjusted rate (tau > 0), so rank 1 is a single
    # campaign; its interval still spans the whole channel (1-5 with the seeded 4000 draws).
    assert email["revenue_rank_low"] == 1 and email["revenue_rank_high"] in (4, 5, 6)
    first = [n for n, r in lens.items() if r.get("revenue_per_session_rank") == 1]
    assert first == ["Win-Back Series"]
    for name, row in lens.items():
        assert row["revenue_per_session_cred_low"] <= row["revenue_per_session_adjusted"]
        assert row["revenue_per_session_adjusted"] <= row["revenue_per_session_cred_high"]
        if names[row["campaign_id"]]["sessions"] >= 30:
            assert row["revenue_rank_low"] <= row["revenue_per_session_rank"], name
            assert row["revenue_per_session_rank"] <= row["revenue_rank_high"] <= 17, name
        else:
            assert "revenue_per_session_rank" not in row, name


def test_revenue_per_session_rebuilds_the_hierarchy_posterior():
    """With equal order values the AOV pools to the channel's, so the adjusted figure is the
    hierarchy's adjusted rate times that AOV: the rebuilt posterior matches the toolkit's."""
    frame = pd.DataFrame(
        {
            "campaign_id": range(1, 7),
            "channel": ["A", "A", "A", "B", "B", "B"],
            "sessions": [20, 400, 90, 300, 60, 500],
            "orders": [9, 50, 12, 20, 9, 60],
        }
    )
    frame["revenue"] = 100.0 * frame["orders"]
    tree = b.campaign_hierarchy(frame)
    result = b.revenue_per_session(frame, tree, order_sd=80.0)
    assert result.aov_tau_usd == 0.0
    for unit, adjusted in zip(tree.units, result.adjusted, strict=True):
        assert adjusted == pytest.approx(unit.adjusted_pct, rel=1e-9)  # x $100 / 100
    assert result.rank[0] is None  # 20 sessions: too few to rank
    assert None not in result.rank[1:]
    assert b.revenue_per_session(frame, tree, order_sd=80.0) == result  # seeded


def test_revenue_per_session_keeps_a_large_campaigns_order_value():
    """A real AOV spread (t > 0) shrinks a small campaign's AOV much more than a large one's.
    t (DerSimonian-Laird) and the random-effects channel mean are recomputed here by hand."""
    orders = np.array([200, 200, 200, 200, 6, 200], dtype=float)
    aov = np.array([50.0, 150.0, 90.0, 110.0, 400.0, 100.0])
    frame = pd.DataFrame(
        {
            "campaign_id": range(1, 7),
            "channel": ["A"] * 6,
            "sessions": [1000, 1000, 1000, 1000, 60, 1000],
            "orders": orders.astype(int),
            "revenue": orders * aov,
        }
    )
    tree = b.campaign_hierarchy(frame)
    result = b.revenue_per_session(frame, tree, order_sd=60.0)
    v = 60.0**2 / orders
    w = 1 / v
    fixed = np.sum(w * aov) / w.sum()
    q = np.sum(w * (aov - fixed) ** 2)
    t2 = max(0.0, (q - 5) / (w.sum() - np.sum(w**2) / w.sum()))
    assert result.aov_tau_usd == pytest.approx(np.sqrt(t2), rel=1e-9)
    assert result.aov_tau_usd == pytest.approx(43.95, abs=0.01)
    mean = np.sum(aov / (t2 + v)) / np.sum(1 / (t2 + v))
    weight = t2 / (t2 + v)
    rate = np.array([u.adjusted_pct / 100 for u in tree.units])
    assert np.array(result.adjusted) / rate == pytest.approx(mean + weight * (aov - mean))
    assert result.adjusted[4] / rate[4] < 400 - 50  # 6 orders: pulled toward the channel
    with pytest.raises(InsufficientDataError):
        b.revenue_per_session(frame, tree, order_sd=0.0)


def test_order_value_draws_match_the_analytic_posterior():
    """t > 0: each campaign's AOV given mu_c is N(B abar + (1 - B) mu_c, B s^2 / k), a campaign
    without orders N(mu_c, t^2); mu_c ~ N(mean, 1 / sum 1 / (t^2 + s^2 / k)). Marginal variance
    B s^2 / k + (1 - B)^2 Var(mu_c), checked by hand and against the draws' 95% interval."""
    orders = np.array([200, 200, 200, 200, 6, 0, 200], dtype=float)
    aov = np.array([50.0, 150.0, 90.0, 110.0, 400.0, 0.0, 100.0])
    frame = pd.DataFrame(
        {
            "campaign_id": range(1, 8),
            "channel": ["A"] * 7,
            "sessions": [1000, 1000, 1000, 1000, 60, 40, 1000],
            "orders": orders.astype(int),
            "revenue": orders * aov,
        }
    )
    value = b.order_value_posterior(frame, order_sd=60.0)
    has = orders > 0
    v = np.where(has, 60.0**2 / np.where(has, orders, 1), np.inf)
    w = np.where(has, 1 / v, 0.0)
    fixed = np.sum(w * aov) / w.sum()
    q = np.sum(w * (aov - fixed) ** 2)
    t2 = max(0.0, (q - 5) / (w.sum() - np.sum(w**2) / w.sum()))
    assert value.t2 == pytest.approx(t2, rel=1e-9) and t2 > 0
    w_re = np.where(has, 1 / (t2 + v), 0.0)
    mu, var_mu = np.sum(w_re * aov) / w_re.sum(), 1 / w_re.sum()
    weight = np.where(has, t2 / (t2 + v), 0.0)
    expected_var = np.where(has, weight * np.where(has, v, 0.0), t2) + (1 - weight) ** 2 * var_mu
    assert value.var == pytest.approx(expected_var, rel=1e-9)
    assert value.mean == pytest.approx(np.where(has, weight * aov + (1 - weight) * mu, mu))
    # A 200-order campaign is pinned near its own AOV.
    assert np.sqrt(value.var[0]) < 6

    draws = value.draw(np.random.default_rng(1), 200_000)
    assert (draws >= 0).all()
    width = np.diff(np.quantile(draws, [0.025, 0.975], axis=0), axis=0)[0]
    assert width == pytest.approx(2 * 1.959964 * np.sqrt(expected_var), rel=0.02)
    # Campaigns share mu_c: the covariance of two of them is (1 - B_i)(1 - B_j) Var(mu_c).
    cov = np.cov(draws[:, 4], draws[:, 5])[0, 1]
    assert cov == pytest.approx((1 - weight[4]) * var_mu, rel=0.15)  # Monte Carlo SE ~ 2.3


def test_revenue_per_session_never_goes_negative(api_client):
    """Filtered slices with few orders (they reached -$59 before the floor): every bound of
    gross revenue per session stays at or above zero."""
    for extra in (
        {"regions": ["West"]},
        {"tiers": ["VIP"]},
        {"devices": ["tablet"]},
        {"date_from": "2026-07-01", "date_to": "2026-09-30"},
    ):
        body = {"filters": NOVACART | extra, "lens": "statistical"}
        rows = post(api_client, "/api/dashboard/chart/campaigns", body)["lens_overlay"]["rows"]
        lows = [r["revenue_per_session_cred_low"] for r in rows]
        assert len(lows) == 18, extra
        assert min(lows) >= 0, extra


def test_revenue_per_session_without_orders_is_not_certain():
    """A campaign without orders takes its channel's AOV; a channel without orders takes the
    overall AOV with the spread of one order, never a zero-width interval."""
    frame = pd.DataFrame(
        {
            "campaign_id": range(1, 8),
            "channel": ["A", "A", "A", "B", "B", "B", "C"],
            "sessions": [200, 300, 250, 40, 50, 45, 100],
            "orders": [20, 0, 30, 0, 0, 0, 10],
            "revenue": [2000.0, 0.0, 3000.0, 0.0, 0.0, 0.0, 2000.0],
        }
    )
    tree = b.campaign_hierarchy(frame)
    result = b.revenue_per_session(frame, tree, order_sd=50.0)
    rate = [u.adjusted_pct / 100 for u in tree.units]
    assert result.adjusted[1] / rate[1] == pytest.approx(100.0)  # channel A's AOV
    for i in (3, 4, 5):  # channel B: the overall AOV, with a wide interval
        assert result.adjusted[i] / rate[i] == pytest.approx(7000 / 60)
        assert result.cred_high[i] - result.cred_low[i] > 1.0
        assert result.cred_low[i] < result.adjusted[i] < result.cred_high[i]
    none = frame.assign(orders=0, revenue=0.0)
    with pytest.raises(InsufficientDataError):
        b.revenue_per_session(none, b.campaign_hierarchy(none), order_sd=50.0)


def test_the_hierarchy_needs_three_campaigns():
    frame = pd.DataFrame(
        {"campaign_id": [1, 2], "orders": [3, 4], "sessions": [30, 40], "channel": ["A", "B"]}
    )
    with pytest.raises(InsufficientDataError):
        b.campaign_hierarchy(frame)


def test_a_channel_filter_keeps_the_hierarchy(api_client):
    body = {"filters": NOVACART | {"channels": ["Email"]}, "lens": "statistical"}
    overlay = post(api_client, "/api/dashboard/chart/campaigns", body)["lens_overlay"]
    assert [c["channel"] for c in overlay["hierarchy"]["channels"]] == ["Email"]
    assert overlay["hierarchy"]["omega_pp"] is None  # one channel: no between-channel spread
    assert all("adjusted_pct" in row for row in overlay["rows"])


def test_campaigns_card_keeps_idle_spend_and_tests_only_campaigns_with_sessions(api_client):
    """CCR #23: on 2026-08-01 nine campaigns spent without a session. They stay on the
    leaderboard with their spend; the statistics see only the nine that had trials."""
    filters = NOVACART | {"date_from": "2026-08-01", "date_to": "2026-08-01"}
    for lens in ("traditional", "statistical"):
        body = post(
            api_client, "/api/dashboard/chart/campaigns", {"filters": filters, "lens": lens}
        )
        rows = body["data"]["rows"]
        idle = [r for r in rows if r["sessions"] == 0]
        assert (len(rows), len(idle)) == (18, 9)
        assert sum(r["spend"] for r in idle) == pytest.approx(2540.0)  # their August budgets
        assert all(r["revenue"] == 0 and r["roi"] == -1.0 for r in idle)
        assert all(r["conversion_pct"] is None for r in idle)
        assert rows[-9:] == idle  # unrated campaigns close the leaderboard
    overlay = body["lens_overlay"]
    active = [r["campaign_id"] for r in rows if r["sessions"] > 0]
    assert [r["campaign_id"] for r in overlay["rows"]] == active
    successes = sum(r["orders"] for r in rows)
    trials = sum(r["sessions"] for r in rows)
    assert overlay["pooled_rate_pct"] == pytest.approx(100 * successes / trials)
    assert sum(c["campaigns"] for c in overlay["hierarchy"]["channels"]) == 9
    assert "penalized" in overlay["hierarchy"]["method"]


# --- Trend card: a related event, not a cause (D11) -----------------------------------------


def test_trend_marks_the_latency_step_as_a_related_event(trend):
    (event,) = trend["lens_overlay"]["changepoints"]
    assert (event["kind"], event["date"]) == ("related_event", "2026-08-12")
    assert event["label"] == "related event (mobile checkout latency)"
    assert len(trend["lens_overlay"]["expected_range"]) == 9  # W6 L-VIZ live
    assert trend["comparison_window"] == "Dec 2025 – Nov 2026 · monthly"
    assert trend["evidence_level"] == "descriptive"
    assert "verdict" not in trend


# --- Blindspots: evidence levels and associational wording (D16) ----------------------------


def test_every_blindspot_has_an_evidence_level_and_no_causal_verb(api_client):
    spots = post(api_client, "/api/dashboard/blindspots", {"filters": NOVACART})["blindspots"]
    assert len(spots) == 7
    levels = {spot["kind"]: spot["evidence_level"] for spot in spots}
    assert levels.pop("confounding") == "adjusted_association"
    assert set(levels.values()) == {"descriptive"}
    for spot in spots:
        assert not CAUSAL.search(spot["title"] + " " + spot["summary"]), spot["kind"]
        s.Blindspot.model_validate(spot)


def test_the_simpson_blindspot_states_the_sign_test(api_client):
    spots = post(api_client, "/api/dashboard/blindspots", {"filters": NOVACART})["blindspots"]
    simpson = next(spot for spot in spots if spot["kind"] == "simpson")
    assert simpson["title"] == "Conversion rose in every channel while the total fell"
    assert simpson["evidence"]["channels_up"] == 6
    assert simpson["evidence"]["sign_test_p_value"] == pytest.approx(0.03125)
    assert "unlikely by chance alone (p = 0.031)" in simpson["summary"]
    assert "no single channel's change is clear on its own" in simpson["summary"]
    assert "−0.982 pp on the mix and +0.589 pp" in simpson["summary"]
    assert simpson["evidence"]["cmh_p_value"] == pytest.approx(0.1270, abs=1e-4)
    assert "How large the within-channel change is remains uncertain (" in simpson["summary"]


def test_the_simpson_blindspot_does_not_claim_a_sign_test_it_lacks(api_client):
    body = {"filters": NOVACART | {"channels": ["Email", "Direct", "Paid Social"]}}
    spots = post(api_client, "/api/dashboard/blindspots", body)["blindspots"]
    simpson = next(spot for spot in spots if spot["kind"] == "simpson")
    assert simpson["evidence"]["sign_test_p_value"] == pytest.approx(0.25)
    assert "unlikely" not in simpson["summary"]
    assert "common by chance alone (p = 0.25)" in simpson["summary"]


# --- Labels ----------------------------------------------------------------------------------


def test_period_and_range_names():
    month = b.Period("2026-11", dt.date(2026, 11, 1), dt.date(2026, 11, 30))
    quarter = b.Period("2026-Q3", dt.date(2026, 7, 1), dt.date(2026, 9, 30))
    assert (b.period_name(month), b.period_name(quarter)) == ("Nov 2026", "2026-Q3")
    assert b.range_name(dt.date(2025, 12, 1), dt.date(2026, 11, 30)) == "Dec 2025 – Nov 2026"
    assert b.range_name(dt.date(2026, 2, 1), dt.date(2026, 2, 28)) == "Feb 2026"
    assert b.range_name(dt.date(2026, 2, 3), dt.date(2026, 11, 30)) == "2026-02-03 – 2026-11-30"


@pytest.mark.parametrize(
    ("value", "unit", "text"),
    [(-0.7099, "pp", "−0.710 pp"), (13.86, "pp", "+13.9 pp"), (-5.469, "%", "−5.47%"),
     (0.0, "pp", "0 pp"), (1234.5, "%", "+1,234%"), (999.7, "%", "+1,000%"),
     (2.0, "pp", "+2.00 pp"), (0.0004, "pp", "+0.000400 pp"), (-0.00001, "pp", "−0.0000100 pp")],
)  # fmt: skip
def test_signed_numbers_use_three_significant_figures(value, unit, text):
    assert b._signed(value, unit) == text
