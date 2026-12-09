"""Live API & statistical tests for Channel Economics, KPI sparklines, and comparison modes."""

from __future__ import annotations

import numpy as np
import pytest

from app import schemas as s
from app.services.viz_economics import VERDICT_FLOOR_USD, economics_period_verdict

NOVACART = {"dataset": "novacart"}


def _post(client, url: str, body: dict) -> dict:
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    return response.json()


# --- Channel Economics (API.md Wave 6 pin 1e) -----------------------------------------------


def test_channel_economics_exact_novacart_full_year_numbers(api_client, novacart):
    body = _post(
        api_client,
        "/api/dashboard/channel-economics",
        {"filters": NOVACART, "lens": "statistical"},
    )
    parsed = s.ChannelEconomicsResponse.model_validate(body)
    assert parsed.level == "channel"
    assert parsed.comparison_window == "Dec 2025 – Nov 2026 · whole range"
    assert parsed.evidence_level == "descriptive"
    assert parsed.verdict is None
    assert parsed.overall.paid_only_ratios is True
    assert parsed.spend_note and "paid channels" in parsed.spend_note.lower()

    by_name = {r.name: r for r in parsed.rows}
    assert len(by_name) == 6

    # Exact DoD assertions on seeded NovaCart (SEED = 20261203).
    ps = by_name["Paid Social"]
    assert ps.cost_per_order == pytest.approx(22.28, abs=0.01)
    assert ps.roas == pytest.approx(5.59, abs=0.01)
    assert ps.margin_per_session == pytest.approx(4.95, abs=0.01)
    assert ps.net_contribution_per_session == pytest.approx(3.31, abs=0.01)
    assert ps.small_cell is False
    assert ps.ci is not None
    assert ps.ci.cost_per_order_ci is not None
    assert ps.ci.cost_per_order_ci[0] < ps.cost_per_order < ps.ci.cost_per_order_ci[1]
    assert ps.ci.roas_ci is not None
    assert ps.ci.roas_ci[0] < ps.roas < ps.ci.roas_ci[1]
    assert ps.ci.margin_per_session_ci is not None
    assert ps.ci.margin_per_session_ci[0] < ps.margin_per_session < ps.ci.margin_per_session_ci[1]
    assert ps.ci.net_contribution_per_session_ci is not None
    assert (
        ps.ci.net_contribution_per_session_ci[0]
        < ps.net_contribution_per_session
        < ps.ci.net_contribution_per_session_ci[1]
    )

    email = by_name["Email"]
    assert email.roas == pytest.approx(35.75, abs=0.01)
    assert email.cost_per_order == pytest.approx(3.60, abs=0.01)

    for unpaid in ("Organic Search", "Direct"):
        row = by_name[unpaid]
        assert row.spend == 0.0
        assert row.cost_per_order is None
        assert row.roas is None
        assert row.ci is not None
        assert row.ci.cost_per_order_ci is None
        assert row.ci.roas_ci is None
        assert row.ci.margin_per_session_ci is not None
        assert row.ci.net_contribution_per_session_ci is not None

    # Paid-only overall CPO and ROAS.
    assert parsed.overall.cost_per_order == pytest.approx(12.23, abs=0.01)
    assert parsed.overall.roas == pytest.approx(10.71, abs=0.01)
    assert parsed.overall.sessions == 59_000
    assert parsed.overall.orders == 7_634

    # Determinism: repeating the request produces identical bootstrap CIs.
    again = _post(
        api_client,
        "/api/dashboard/channel-economics",
        {"filters": NOVACART, "lens": "statistical"},
    )
    assert again["rows"] == body["rows"]

    # Traditional lens omits CIs while preserving all point estimates.
    trad = _post(
        api_client,
        "/api/dashboard/channel-economics",
        {"filters": NOVACART, "lens": "traditional"},
    )
    assert all("ci" not in r for r in trad["rows"])
    assert trad["overall"] == body["overall"]

    # Every SQL trace binds all placeholders and runs against vw_*.
    for entry in body["sql"]:
        assert entry["sql"].count("?") == len(entry["params"])
        assert "vw_" in entry["sql"]
        assert novacart.execute(entry["sql"], entry["params"]).fetchall()


def test_channel_economics_campaign_level_flags_small_cells(api_client):
    body = _post(
        api_client,
        "/api/dashboard/channel-economics",
        {"filters": NOVACART, "lens": "statistical", "level": "campaign"},
    )
    parsed = s.ChannelEconomicsResponse.model_validate(body)
    assert parsed.level == "campaign"
    assert len(parsed.rows) == 18

    alumni = next(r for r in parsed.rows if r.name == "Alumni Pilot")
    assert alumni.sessions == 18
    assert alumni.small_cell is True
    assert alumni.ci is None
    assert alumni.channel == "Referral"

    # Small-cell rule holds for every row (sessions < 30 or orders < 5); larger campaigns get CIs.
    for row in parsed.rows:
        expected_small = row.sessions < 30 or row.orders < 5
        assert row.small_cell is expected_small
        if expected_small:
            assert row.ci is None
        else:
            assert row.ci is not None and row.ci.margin_per_session_ci is not None
    big = [r for r in parsed.rows if not r.small_cell]
    assert len(big) == 15


@pytest.mark.parametrize(
    "extra_filter",
    [{"devices": ["mobile"]}, {"regions": ["West"]}, {"tiers": ["VIP"]}],
)
def test_channel_economics_spend_scope_guard(api_client, extra_filter):
    body = _post(
        api_client,
        "/api/dashboard/channel-economics",
        {"filters": NOVACART | extra_filter, "lens": "statistical"},
    )
    parsed = s.ChannelEconomicsResponse.model_validate(body)
    assert parsed.spend_note is not None
    assert "region" in parsed.spend_note.lower() or "device" in parsed.spend_note.lower()

    assert parsed.overall.spend is None
    assert parsed.overall.cost_per_order is None
    assert parsed.overall.roas is None
    assert parsed.overall.net_contribution_per_session is None
    assert parsed.overall.margin_per_session is not None

    for row in parsed.rows:
        assert row.spend is None
        assert row.cost_per_order is None
        assert row.roas is None
        assert row.net_contribution_per_session is None
        assert row.margin_per_session is not None
        if not row.small_cell and row.ci is not None:
            assert row.ci.cost_per_order_ci is None
            assert row.ci.roas_ci is None
            assert row.ci.net_contribution_per_session_ci is None
            assert row.ci.margin_per_session_ci is not None


def test_channel_economics_comparison_mode_emits_verdict(api_client):
    body = _post(
        api_client,
        "/api/dashboard/channel-economics",
        {"filters": NOVACART, "lens": "statistical", "comparison_mode": "qoq"},
    )
    parsed = s.ChannelEconomicsResponse.model_validate(body)
    assert parsed.comparison_window == "2026-Q3 vs 2026-Q2"
    assert parsed.verdict is not None
    assert parsed.verdict.unit == "usd"
    assert parsed.verdict.basis == "mean"
    assert "net contribution per session" in parsed.verdict.method.lower()

    # When spend is hidden, the verdict judges margin per session instead.
    hidden = _post(
        api_client,
        "/api/dashboard/channel-economics",
        {
            "filters": NOVACART | {"devices": ["mobile"]},
            "lens": "statistical",
            "comparison_mode": "qoq",
        },
    )
    parsed_hidden = s.ChannelEconomicsResponse.model_validate(hidden)
    assert parsed_hidden.verdict is not None
    assert "margin per session" in parsed_hidden.verdict.method.lower()


def _econ(client, **body) -> s.ChannelEconomicsResponse:
    payload = {"filters": NOVACART, "lens": "statistical"} | body
    return s.ChannelEconomicsResponse.model_validate(
        _post(client, "/api/dashboard/channel-economics", payload)
    )


@pytest.mark.parametrize("level", ["channel", "campaign"])
def test_economics_spend_is_prorated_by_days_inside_the_window(api_client, level):
    """Nov 1-15 and Nov 16-30 each carry half of November's spend, not the full month twice."""
    whole_nov = _econ(
        api_client,
        level=level,
        filters=NOVACART | {"date_from": "2026-11-01", "date_to": "2026-11-30"},
    )
    first = _econ(
        api_client,
        level=level,
        filters=NOVACART | {"date_from": "2026-11-01", "date_to": "2026-11-15"},
    )
    second = _econ(
        api_client,
        level=level,
        filters=NOVACART | {"date_from": "2026-11-16", "date_to": "2026-11-30"},
    )
    nov_spend = whole_nov.overall.spend
    assert nov_spend == pytest.approx(5257.0)  # a whole month keeps its full monthly spend
    # Campaign level too: a campaign with no sessions in one half keeps its spend there (W7a).
    assert first.overall.spend == pytest.approx(nov_spend * 15 / 30)
    assert second.overall.spend == pytest.approx(nov_spend * 15 / 30)

    # Whole months: no pro-rating note; partial months: the note explains the pro-rating.
    assert "pro-rated" not in (whole_nov.spend_note or "")
    for half in (first, second):
        assert half.spend_note is not None and "pro-rated" in half.spend_note

    # Per-row: every channel/campaign spends exactly half of its whole-November spend.
    whole_by_name = {r.name: r.spend for r in whole_nov.rows}
    for half in (first, second):
        for row in half.rows:
            assert row.spend == pytest.approx(whole_by_name[row.name] / 2)


def test_economics_full_year_spend_is_unchanged_by_prorating(api_client):
    by_level = {
        level: _econ(api_client, level=level, lens="traditional").overall.spend
        for level in ("channel", "campaign")
    }
    assert by_level == {"channel": pytest.approx(56_498.0), "campaign": pytest.approx(56_498.0)}
    # A mid-month start only removes the days before it from that month's spend.
    mid = _econ(
        api_client, filters=NOVACART | {"date_from": "2026-11-16"}, lens="traditional"
    ).overall.spend
    assert mid == pytest.approx(5257.0 / 2)


def test_economics_verdict_threshold_is_five_percent_of_previous_value(api_client):
    window = _econ(api_client, comparison_mode="mom")
    assert window.comparison_window == "Nov 2026 vs Oct 2026"
    assert window.verdict is not None
    oct_view = _econ(
        api_client,
        filters=NOVACART | {"date_from": "2026-10-01", "date_to": "2026-10-31"},
        lens="traditional",
    )
    prev = oct_view.overall.net_contribution_per_session
    assert prev is not None
    assert 0.05 * abs(prev) > VERDICT_FLOOR_USD  # the live window is far above break-even
    assert window.verdict.threshold == pytest.approx(0.05 * abs(prev), rel=1e-9)
    assert window.verdict.tost_p is not None
    assert "threshold" in window.verdict.method and "5%" in window.verdict.method


def _orders(n_orders: int, margin: float) -> np.ndarray:
    return np.full(n_orders, margin, dtype=float)


def test_economics_verdict_reaches_no_meaningful_and_clear_change():
    common = {"prev_sessions": 20_000, "prev_spend": 0.0, "curr_sessions": 20_000}
    # Half the sessions order, a constant $10 margin each: $5.00 / session in both periods.
    same = economics_period_verdict(
        **common,
        curr_spend=0.0,
        prev_margins=_orders(10_000, 10.0),
        curr_margins=_orders(10_000, 10.0),
        spend_hidden=False,
        n_boot=499,
    )
    assert same["state"] == "no_meaningful_change"
    assert same["threshold"] == pytest.approx(0.25)  # 5% of |$5.00|
    assert same["estimate"] == pytest.approx(0.0)
    assert same["tost_p"] is not None and same["tost_p"] < 0.025

    # +$0.50 / session (10%) is above the 5% threshold and the interval excludes zero.
    clear = economics_period_verdict(
        **common,
        curr_spend=0.0,
        prev_margins=_orders(10_000, 10.0),
        curr_margins=_orders(10_000, 11.0),
        spend_hidden=False,
        n_boot=499,
    )
    assert clear["state"] == "clear_change"
    assert clear["estimate"] == pytest.approx(0.5)
    assert clear["threshold"] == pytest.approx(0.25)

    # Spend enters the metric: $5.00 - $1.00 = $4.00 / session; threshold follows the net value.
    net = economics_period_verdict(
        **common,
        curr_spend=20_000.0,
        prev_margins=_orders(10_000, 10.0),
        curr_margins=_orders(10_000, 10.0),
        spend_hidden=False,
        n_boot=499,
    )
    assert net["estimate"] == pytest.approx(-1.0)
    assert net["threshold"] == pytest.approx(0.25)


def test_economics_verdict_small_cell_and_zero_baseline_guards():
    # Fewer than 5 orders in either period -> insufficient_data, even with plenty of sessions.
    few = economics_period_verdict(
        prev_sessions=5_000,
        prev_spend=0.0,
        prev_margins=_orders(4, 10.0),
        curr_sessions=5_000,
        curr_spend=0.0,
        curr_margins=_orders(500, 10.0),
        spend_hidden=False,
        n_boot=199,
    )
    assert few["state"] == "insufficient_data"
    assert "orders" in few["method"]

    # A previous value of exactly zero has no relative scale: the floor is the threshold (W7a;
    # this used to drop the equivalence test altogether).
    zero = economics_period_verdict(
        prev_sessions=2_000,
        prev_spend=1_000.0,
        prev_margins=_orders(100, 10.0),
        curr_sessions=2_000,
        curr_spend=0.0,
        curr_margins=_orders(100, 10.0),
        spend_hidden=False,
        n_boot=199,
    )
    assert zero["threshold"] == VERDICT_FLOOR_USD and zero["tost_p"] is not None
    assert zero["state"] != "no_meaningful_change"  # +$0.50 / session is above the floor


def test_economics_verdict_threshold_has_an_absolute_floor_near_break_even():
    """Previous net contribution $0.04 / session, current $0.08: a +100% change worth four
    cents. 5% of $0.04 is $0.002, so the old threshold called it a clear change if the interval
    cleared zero; with the $0.25 floor it is no meaningful change."""
    verdict = economics_period_verdict(
        prev_sessions=20_000,
        prev_spend=19_200.0,
        prev_margins=_orders(2_000, 10.0),
        curr_sessions=20_000,
        curr_spend=18_400.0,
        curr_margins=_orders(2_000, 10.0),
        spend_hidden=False,
        n_boot=999,
    )
    assert verdict["estimate"] == pytest.approx(0.04)
    assert verdict["relative_pct"] == pytest.approx(100.0)
    assert verdict["threshold"] == VERDICT_FLOOR_USD == 0.25
    assert verdict["state"] == "no_meaningful_change"
    assert "per session floor" in verdict["method"]
    # Where 5% of the previous value is above the floor, the percentage still rules.
    above = economics_period_verdict(
        prev_sessions=20_000,
        prev_spend=0.0,
        prev_margins=_orders(10_000, 20.0),  # $10.00 / session
        curr_sessions=20_000,
        curr_spend=0.0,
        curr_margins=_orders(10_000, 20.0),
        spend_hidden=False,
        n_boot=199,
    )
    assert above["threshold"] == pytest.approx(0.5)
    assert "per session floor" not in above["method"]


def test_row_ci_is_identical_in_filtered_and_full_views(api_client):
    full = _econ(api_client)
    only_ps = _econ(api_client, filters=NOVACART | {"channels": ["Paid Social"]})
    ps_full = next(r for r in full.rows if r.name == "Paid Social")
    (ps_only,) = only_ps.rows
    assert ps_full.ci is not None and ps_only.ci is not None
    assert ps_only.ci == ps_full.ci
    assert ps_only.net_contribution_per_session == ps_full.net_contribution_per_session


def test_channel_economics_rejects_uploads_and_unknown_datasets(api_client, monkeypatch, tmp_path):
    unknown = api_client.post(
        "/api/dashboard/channel-economics",
        json={"filters": {"dataset": "nope"}, "lens": "traditional"},
    )
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "dataset_not_found"

    monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path))
    up = api_client.post(
        "/api/datasets/upload",
        files={"file": ("sample.csv", b"a,b\n1,2\n3,4\n", "text/csv")},
    )
    ds_id = up.json()["dataset_id"]
    bad = api_client.post(
        "/api/dashboard/channel-economics",
        json={"filters": {"dataset": ds_id}, "lens": "traditional"},
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "bad_filter"


# --- Global comparison mode & KPI sparklines (API.md Wave 6 pins 1b, 1c) --------------------


def test_kpi_comparison_mode_qoq_and_custom_errors(api_client, novacart):
    qoq = _post(
        api_client,
        "/api/dashboard/kpis",
        {"filters": NOVACART, "lens": "statistical", "comparison_mode": "qoq"},
    )
    assert qoq["comparison_window"] == "2026-Q3 vs 2026-Q2"
    by_id = {k["id"]: k for k in qoq["kpis"]}
    assert by_id["sessions"]["comparison_window"] == "2026-Q3 vs 2026-Q2 · per day"
    assert by_id["conversion"]["comparison_window"] == "2026-Q3 vs 2026-Q2"

    # Verify Q2 and Q3 session totals match DuckDB directly.
    q_totals = dict(
        novacart.execute(
            "SELECT quarter, COUNT(session_id) FROM vw_sessions "
            "WHERE quarter IN ('2026-Q2', '2026-Q3') GROUP BY quarter"
        ).fetchall()
    )
    assert by_id["sessions"]["previous"] == pytest.approx(q_totals["2026-Q2"])
    assert by_id["sessions"]["value"] == pytest.approx(q_totals["2026-Q3"])
    # Q3 holds all 6 wholesale orders -> noted on retail AOV tile.
    assert "6 wholesale orders" in by_id["aov"]["segment_note"]

    # Custom mode with inverted dates returns 400 bad_filter.
    inverted = api_client.post(
        "/api/dashboard/kpis",
        json={
            "filters": NOVACART,
            "lens": "statistical",
            "comparison_mode": "custom",
            "comparison_window": {
                "current_from": "2026-11-30",
                "current_to": "2026-11-01",
                "previous_from": "2026-10-01",
                "previous_to": "2026-10-31",
            },
        },
    )
    assert inverted.status_code == 400
    assert inverted.json()["error"]["code"] == "bad_filter"

    # Custom mode with missing comparison_window returns 400 bad_filter.
    missing = api_client.post(
        "/api/dashboard/kpis",
        json={"filters": NOVACART, "lens": "statistical", "comparison_mode": "custom"},
    )
    assert missing.status_code == 400
    assert missing.json()["error"]["code"] == "bad_filter"

    # Valid custom window works across KPIs, Revenue Bridge, Channel, and AOV.
    custom_spec = {
        "current_from": "2026-08-12",
        "current_to": "2026-11-30",
        "previous_from": "2026-04-23",
        "previous_to": "2026-08-11",
    }
    custom_kpi = _post(
        api_client,
        "/api/dashboard/kpis",
        {
            "filters": NOVACART,
            "lens": "statistical",
            "comparison_mode": "custom",
            "comparison_window": custom_spec,
        },
    )
    assert custom_kpi["comparison_window"] == "Aug 12 – Nov 30, 2026 vs Apr 23 – Aug 11, 2026"

    custom_bridge = _post(
        api_client,
        "/api/dashboard/chart/revenue_bridge",
        {
            "filters": NOVACART,
            "lens": "statistical",
            "options": {"comparison_mode": "custom", "comparison_window": custom_spec},
        },
    )
    assert custom_bridge["comparison_window"] == "Aug 12 – Nov 30, 2026 vs Apr 23 – Aug 11, 2026"

    mom_channel = _post(
        api_client,
        "/api/dashboard/chart/channel",
        {"filters": NOVACART, "lens": "statistical", "options": {"comparison_mode": "mom"}},
    )
    assert mom_channel["comparison_window"] == "Nov 2026 vs Oct 2026"
    assert mom_channel["data"]["periods"] == ["Oct 2026", "Nov 2026"]

    mom_aov = _post(
        api_client,
        "/api/dashboard/chart/aov",
        {"filters": NOVACART, "lens": "statistical", "options": {"comparison_mode": "mom"}},
    )
    assert mom_aov["comparison_window"] == "Nov 2026 vs Oct 2026"


def test_kpi_sparklines_include_monthly_points_with_retail_aov(api_client, novacart):
    without = _post(
        api_client,
        "/api/dashboard/kpis",
        {"filters": NOVACART, "lens": "traditional"},
    )
    assert all("sparkline" not in k for k in without["kpis"])

    with_sparks = _post(
        api_client,
        "/api/dashboard/kpis",
        {"filters": NOVACART, "lens": "traditional", "include_sparklines": True},
    )
    parsed = s.KpisResponse.model_validate(with_sparks)
    by_id = {k.id: k for k in parsed.kpis}
    for kpi in parsed.kpis:
        assert kpi.sparkline is not None
        assert len(kpi.sparkline) == 12
        assert kpi.sparkline[0].period == "2025-12"
        assert kpi.sparkline[-1].period == "2026-11"
        assert kpi.sparkline[-1].value == pytest.approx(kpi.value, abs=1e-4)

    # Verify Sep 2026 AOV sparkline uses retail AOV (excluding Q3 wholesale whales).
    sep_retail = novacart.execute(
        "SELECT AVG(CAST(gross_revenue AS DOUBLE)) FROM vw_sessions "
        "WHERE order_id IS NOT NULL AND NOT is_wholesale AND month = DATE '2026-09-01'"
    ).fetchone()[0]
    sep_spark = next(p for p in by_id["aov"].sparkline or [] if p.period == "2026-09")
    assert sep_spark.value == pytest.approx(sep_retail, abs=1e-3)


def test_campaign_level_keeps_the_spend_of_campaigns_without_sessions_in_a_one_day_window(
    api_client,
):
    one_day = _econ(
        api_client,
        level="campaign",
        lens="traditional",
        filters=NOVACART | {"date_from": "2026-08-01", "date_to": "2026-08-01"},
    )
    assert one_day.overall.spend == pytest.approx(5257.0 / 31.0)  # was 87.65: 9 of 18 campaigns
    assert len(one_day.rows) == 18
    idle = [r for r in one_day.rows if r.sessions == 0]
    assert len(idle) == 9 and all(r.spend and r.spend > 0 for r in idle)
    assert all(r.roas == 0.0 for r in idle)  # spent and earned nothing: a real zero, not missing
