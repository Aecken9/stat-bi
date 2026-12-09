"""Live API & statistical tests for Channel Economics, KPI sparklines, and comparison modes."""

from __future__ import annotations

import pytest

from app import schemas as s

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
