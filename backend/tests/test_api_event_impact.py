"""`POST /api/statlab/event-impact` on NovaCart and on an uploaded CSV (API.md Wave 6 pin 3)."""

import datetime as dt

import numpy as np
import pytest
from scipy import stats

from app.schemas import EventImpactOptions, EventImpactResponse
from app.services import SEED

URL = "/api/statlab/event-impact"
FLAGSHIP = {
    "filters": {"dataset": "novacart"},
    "metric": "checkout_latency_ms",
    "event_date": "2026-08-12",
    "segment_by": "device",
    "treated": "mobile",
    "control": "desktop",
    "pre_weeks": 8,
    "post_weeks": 8,
}
POST_FROM, POST_TO = "2026-08-12", "2026-10-06"  # 8 relative weeks from the event


@pytest.fixture(scope="module")
def flagship(api_client):
    response = api_client.post(URL, json=FLAGSHIP)
    assert response.status_code == 200, response.text
    return response.json()


def assumptions(payload: dict) -> dict[str, dict]:
    return {a["name"]: a for a in payload["interpretation"]["details"]["assumptions"]}


def test_flagship_mobile_latency_step_matches_the_pinned_numbers(flagship):
    EventImpactResponse.model_validate(flagship)
    assert flagship["att"] == pytest.approx(171.63, abs=0.01)
    assert flagship["ci_low"] == pytest.approx(165.17, abs=0.01)
    assert flagship["ci_high"] == pytest.approx(178.09, abs=0.01)
    assert flagship["se"] == pytest.approx(3.03, abs=0.01)
    assert 0 < flagship["p_value"] < 1e-15
    assert flagship["p_value"] == pytest.approx(6.5636e-19, rel=1e-3)
    assert flagship["verdict"]["state"] == "clear_change"
    assert flagship["verdict"]["threshold"] == 25.0 and flagship["verdict"]["basis"] == "mean"
    assert flagship["verdict"]["relative_pct"] == pytest.approx(20.97, abs=0.01)
    assert flagship["pre_trend"]["passed"] is True
    assert flagship["pre_trend"]["joint_p_value"] == pytest.approx(0.9905, abs=1e-4)
    assert flagship["pre_trend"]["slope"] == pytest.approx(0.012, abs=1e-3)
    assert flagship["pre_trend"]["lead_periods"] == 7
    assert (flagship["cluster_unit"], flagship["n_clusters"], flagship["df"]) == ("week", 16, 15)
    assert flagship["unit"] == "ms"
    assert flagship["interpretation"]["evidence_level"] == "quasi_experimental"
    assert flagship["dollar_impact"] is None  # no latency-to-revenue elasticity is invented
    # Lag-1 r = -0.57: one-sided rule, passes with a conservative-SE note (API.md, 2026-12-09).
    serial = assumptions(flagship)["No serial correlation across relative weeks"]
    assert serial["passed"] is True
    assert "-0.57" in serial["note"] and "conservative" in serial["note"]
    assert flagship["interpretation"]["details"]["statistics"]["gap_lag1_autocorr"] == (
        pytest.approx(-0.5703, abs=1e-4)
    )


def test_flagship_group_means_and_event_study(flagship):
    means = flagship["group_means"]
    assert means["treated_pre"] == pytest.approx(818.42, abs=0.01)
    assert means["control_diff"] == pytest.approx(-1.20, abs=0.01)
    assert means["treated_diff"] - means["control_diff"] == pytest.approx(flagship["att"])
    assert (means["n_treated_pre"], means["n_treated_post"]) == (4856, 4824)
    assert (means["n_control_pre"], means["n_control_post"]) == (3501, 3554)
    study = {p["rel_period"]: p for p in flagship["event_study"]}
    assert sorted(study) == list(range(-8, 8))
    assert study[-1]["is_reference"] and study[-1]["estimate"] == 0.0
    assert study[-1]["ci_low"] is None and study[-1]["p_value"] is None
    assert study[0]["estimate"] == pytest.approx(164.03, abs=0.01)
    assert study[-8]["ci_low"] == pytest.approx(-11.72, abs=0.01)
    assert study[0]["period_start"] == "2026-08-12" and study[-8]["period_start"] == "2026-06-17"
    trends = flagship["parallel_trends"]
    assert len(trends) == 16 and trends[0]["treated_n"] == 618


def test_flagship_numbers_match_an_independent_query(flagship, novacart):
    frame = novacart.execute(
        "SELECT date, device, checkout_latency_ms AS y FROM vw_sessions "
        "WHERE device IN ('mobile', 'desktop') "
        "AND date BETWEEN DATE '2026-06-17' AND DATE '2026-10-06'"
    ).df()
    days = (frame["date"] - np.datetime64("2026-08-12")).dt.days
    frame["w"] = days // 7
    weekly = frame.groupby(["w", "device"])["y"].mean().unstack()
    gap = weekly["mobile"] - weekly["desktop"]
    assert flagship["att"] == pytest.approx(gap[gap.index >= 0].mean() - gap[gap.index < 0].mean())


def test_global_segment_filter_is_dropped_and_recorded(api_client, flagship):
    body = FLAGSHIP | {"filters": {"dataset": "novacart", "devices": ["mobile"]}}
    response = api_client.post(URL, json=body)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["att"] == pytest.approx(flagship["att"])
    assert payload["group_means"]["n_control_pre"] == 3501  # desktop was still fetched
    dropped = assumptions(payload)["Global device filter dropped"]
    assert dropped["passed"] is True and "mobile" in dropped["note"]
    daily = next(e for e in payload["sql"] if "by day around" in e["label"])
    assert "devices filter [mobile] dropped" in daily["label"]
    assert daily["params"][-2:] == ["mobile", "desktop"]
    assert "device IN (?, ?)" in daily["sql"]
    # The un-filtered request records no drop.
    assert "Global device filter dropped" not in assumptions(flagship)


def test_other_global_filters_still_apply_to_both_arms(api_client, flagship):
    body = FLAGSHIP | {"filters": {"dataset": "novacart", "channels": ["Email"]}}
    payload = api_client.post(URL, json=body).json()
    assert payload["group_means"]["n_control_pre"] < flagship["group_means"]["n_control_pre"]
    daily = next(e for e in payload["sql"] if "by day around" in e["label"])
    assert "Email" in daily["params"]


def test_global_date_range_is_replaced_by_the_event_window(api_client, flagship):
    body = FLAGSHIP | {"filters": {"dataset": "novacart", "date_from": "2026-11-01"}}
    payload = api_client.post(URL, json=body).json()
    assert payload["att"] == pytest.approx(flagship["att"])
    assert assumptions(payload)["Study window replaces the global date range"]["passed"]


def test_a_short_window_reports_the_wild_cluster_bootstrap(api_client, novacart):
    """4 + 4 weeks is 8 relative-week clusters: the p-value and interval are bootstrap ones.

    Before W7a they were t(7): p = 1.7e-8 and the interval [157.21, 185.74] (171.48 +/- 2.365 *
    6.03). The bootstrap interval is the set of effects its null-imposed wild test does not
    reject, so p and the interval agree; p cannot go below its 1 / (B + 1) floor.
    """
    response = api_client.post(URL, json={**FLAGSHIP, "pre_weeks": 4, "post_weeks": 4})
    assert response.status_code == 200, response.text
    body = response.json()
    EventImpactResponse.model_validate(body)
    assert (body["n_clusters"], body["df"]) == (8, 7)
    t_half = stats.t.isf(0.025, 7) * body["se"]
    assert body["att"] == pytest.approx(171.48, abs=0.01)
    assert body["se"] == pytest.approx(6.03, abs=0.01)  # the analytic Welch SE is unchanged
    assert body["ci_high"] - body["att"] != pytest.approx(t_half, rel=1e-3)  # not the t interval
    assert (body["ci_low"], body["ci_high"]) == pytest.approx((158.38, 186.12), abs=0.01)
    assert body["p_value"] == pytest.approx(1 / 10000)  # floor: no draw is as extreme as the data
    assert "wild cluster bootstrap-t" in body["verdict"]["method"]
    note = assumptions(body)["Enough clusters for relative-week inference"]
    assert note["passed"] is False and "not yet available" not in note["note"]


def test_conversion_dollar_impact_is_att_times_sessions_times_aov(api_client, novacart):
    response = api_client.post(URL, json=FLAGSHIP | {"metric": "converted"})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["unit"] == "pp" and payload["verdict"]["basis"] == "rate"
    assert payload["verdict"]["threshold"] == 0.5
    sessions, orders, revenue = novacart.execute(
        "SELECT COUNT(session_id), COUNT(order_id), SUM(gross_revenue) FROM vw_sessions "
        "WHERE device = 'mobile' AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)",
        [POST_FROM, POST_TO],
    ).fetchone()
    per_month = sessions / 56 * 365.25 / 12
    aov = float(revenue) / orders
    impact = payload["dollar_impact"]
    assert impact is not None
    assert impact["per_month"] == pytest.approx(payload["att"] / 100 * per_month * aov, rel=1e-9)
    assert impact["ci_low"] == pytest.approx(payload["ci_low"] / 100 * per_month * aov, rel=1e-9)
    assert any("revenue at stake" in e["label"] for e in payload["sql"])
    # The arm rates are percentages of sessions converting.
    means = payload["group_means"]
    assert 0 < means["treated_pre"] < 100


@pytest.mark.parametrize("metric", ["gross_revenue", "net_margin"])
def test_order_value_dollar_impact_is_att_times_orders(api_client, novacart, metric):
    payload = api_client.post(URL, json=FLAGSHIP | {"metric": metric}).json()
    (orders,) = novacart.execute(
        "SELECT COUNT(order_id) FROM vw_sessions "
        "WHERE device = 'mobile' AND date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)",
        [POST_FROM, POST_TO],
    ).fetchone()
    expected = payload["att"] * orders / 56 * 365.25 / 12
    assert payload["dollar_impact"]["per_month"] == pytest.approx(expected, rel=1e-9)
    assert payload["unit"] == "usd"


@pytest.mark.parametrize("metric", ["sessions", "orders"])
def test_flow_metrics_compare_per_day_counts(api_client, novacart, metric):
    payload = api_client.post(URL, json=FLAGSHIP | {"metric": metric}).json()
    assert payload["unit"] == "count" and payload["verdict"]["basis"] == "per_day"
    assert payload["dollar_impact"] is None and payload["verdict"]["threshold"] is None
    column = "session_id" if metric == "sessions" else "order_id"
    frame = novacart.execute(
        f"SELECT device, floor(date_diff('day', DATE '2026-08-12', date) / 7) AS w, "
        f"COUNT({column}) AS k FROM vw_sessions WHERE device IN ('mobile', 'desktop') "
        "AND date BETWEEN DATE '2026-06-17' AND DATE '2026-10-06' GROUP BY 1, 2"
    ).df()
    per_day = frame.pivot(index="w", columns="device", values="k").fillna(0) / 7
    gap = per_day["mobile"] - per_day["desktop"]
    expected = gap[gap.index >= 0].mean() - gap[gap.index < 0].mean()
    assert payload["att"] == pytest.approx(expected, rel=1e-9)


@pytest.mark.parametrize(
    "change",
    [
        # Tablets have days (and weeks, once filtered) without orders.
        {"metric": "gross_revenue", "treated": "tablet", "freq": "D"},
        {
            "metric": "orders",
            "treated": "tablet",
            "filters": {"dataset": "novacart", "channels": ["Referral"], "regions": ["Southwest"]},
        },
    ],
)
def test_an_arm_without_rows_in_a_week_or_day_is_not_an_error(api_client, change):
    response = api_client.post(URL, json=FLAGSHIP | change)
    assert response.status_code == 200, response.text
    EventImpactResponse.model_validate(response.json())


def test_group_means_counts_cover_only_the_weeks_that_survive(api_client):
    # Southwest tablets have weeks without orders: 7 of the 16 bins drop out of the estimate.
    change = {
        "metric": "gross_revenue",
        "treated": "tablet",
        "filters": {"dataset": "novacart", "regions": ["Southwest"]},
    }
    payload = api_client.post(URL, json=FLAGSHIP | change).json()
    weeks = payload["parallel_trends"]
    assert payload["n_clusters"] == len(weeks) < 16
    means = payload["group_means"]
    for arm in ("treated", "control"):
        pre = sum(w[f"{arm}_n"] for w in weeks if w["rel_period"] < 0)
        post = sum(w[f"{arm}_n"] for w in weeks if w["rel_period"] >= 0)
        assert (means[f"n_{arm}_pre"], means[f"n_{arm}_post"]) == (pre, post)
    assert means["n_treated_pre"] + means["n_treated_post"] == 18  # not the window's row count


def test_daily_display_returns_one_point_per_day(api_client, flagship):
    payload = api_client.post(URL, json=FLAGSHIP | {"freq": "D"}).json()
    assert payload["freq"] == "D"
    assert len(payload["parallel_trends"]) == 112
    first = payload["parallel_trends"][0]
    assert (first["rel_period"], first["period_start"]) == (-56, "2026-06-17")
    assert payload["att"] == pytest.approx(flagship["att"])  # inference stays weekly
    assert len(payload["event_study"]) == 16


@pytest.mark.parametrize(
    "change",
    [
        {"control": "mobile"},
        {"metric": "bounce_rate"},
        {"segment_by": "campaign_name"},
    ],
)
def test_bad_requests_are_400_bad_filter(api_client, change):
    response = api_client.post(URL, json=FLAGSHIP | change)
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "bad_filter"


@pytest.mark.parametrize(
    "change",
    [
        {"event_date": "2025-12-03"},  # one pre-event week in the data (from Dec 1)
        {"event_date": "2026-11-25"},  # one post-event week in the data
        {"treated": "smart_tv"},  # no rows in the treated arm
    ],
)
def test_too_few_bins_is_422_insufficient_data(api_client, change):
    response = api_client.post(URL, json=FLAGSHIP | change)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "insufficient_data"


def test_novacart_options_list_the_event_impact_vocabulary(api_client):
    options = api_client.get("/api/statlab/options/novacart").json()["event_impact"]
    parsed = EventImpactOptions.model_validate(options)
    assert [m.name for m in parsed.metrics] == [
        "checkout_latency_ms", "converted", "gross_revenue", "net_margin", "sessions", "orders",
    ]  # fmt: skip
    assert [g.name for g in parsed.segment_by] == ["device", "channel", "region", "tier"]
    assert parsed.default_preset is not None and parsed.default_preset.module == "event_impact"
    params = parsed.default_preset.params
    assert (params["event_date"], params["treated"], params["control"]) == (
        "2026-08-12", "mobile", "desktop",
    )  # fmt: skip
    assert parsed.date_min == dt.date(2025, 12, 1) and parsed.date_max == dt.date(2026, 11, 30)


# --- Uploaded CSV ---------------------------------------------------------------------------

START = dt.date(2026, 1, 5)
DAYS = 112  # 16 weeks
STEP_DAY = 56


def upload_csv() -> str:
    """Two stores with parallel trends and shared daily shocks; store B gains +8 from day 56."""
    rng = np.random.default_rng(SEED)
    lines = ["day,store,basket,returned"]
    for d in range(DAYS):
        shared = rng.normal(0, 1.5)
        for store in ("A", "B", "C"):
            for _ in range(int(rng.integers(3, 6))):
                value = 40 + 0.05 * d + shared + rng.normal(0, 3)
                if store == "B" and d >= STEP_DAY:
                    value += 8
                returned = int(rng.random() < 0.1)
                lines.append(f"{START + dt.timedelta(days=d)},{store},{value:.3f},{returned}")
    return "\n".join(lines) + "\n"


@pytest.fixture(scope="module")
def upload(shared_csv_api):
    return shared_csv_api.upload(upload_csv(), "stores.csv")["dataset_id"]


def upload_body(dataset: str, **change) -> dict:
    return {
        "filters": {"dataset": dataset},
        "metric": "basket",
        "event_date": (START + dt.timedelta(days=STEP_DAY)).isoformat(),
        "segment_by": "store",
        "treated": "B",
        "control": "A",
    } | change


def test_upload_runs_end_to_end_and_recovers_the_step(shared_csv_api, upload):
    response = shared_csv_api.client.post(URL, json=upload_body(upload))
    assert response.status_code == 200, response.text
    payload = EventImpactResponse.model_validate(response.json())
    assert payload.unit == "units" and payload.n_clusters == 16
    assert payload.ci_low < 8 < payload.ci_high
    assert payload.verdict.state == "clear_change" and payload.verdict.threshold is None
    assert payload.dollar_impact is None
    assert payload.pre_trend.passed
    assert payload.interpretation.evidence_level == "quasi_experimental"
    assert payload.sql and all("?" in e.sql for e in payload.sql if "Event Impact" in e.label)


def test_upload_binary_metric_reads_in_points_and_rows_per_day(shared_csv_api, upload):
    binary = shared_csv_api.client.post(URL, json=upload_body(upload, metric="returned")).json()
    assert binary["unit"] == "pp" and binary["verdict"]["basis"] == "rate"
    rows = shared_csv_api.client.post(URL, json=upload_body(upload, metric="rows")).json()
    assert rows["unit"] == "count" and rows["verdict"]["basis"] == "per_day"
    assert rows["group_means"]["treated_pre"] == pytest.approx(4, abs=0.3)


def test_upload_options_offer_event_impact(shared_csv_api, upload):
    options = shared_csv_api.client.get(f"/api/statlab/options/{upload}").json()["event_impact"]
    parsed = EventImpactOptions.model_validate(options)
    assert [m.name for m in parsed.metrics] == ["rows", "basket", "returned"]
    assert [g.name for g in parsed.segment_by] == ["store"]
    assert parsed.default_preset is not None
    preset = parsed.default_preset.params
    response = shared_csv_api.client.post(
        URL, json=preset | {"filters": parsed.default_preset.filters.model_dump(exclude_none=True)}
    )
    assert response.status_code == 200, response.text


def test_upload_rejects_unknown_columns(shared_csv_api, upload):
    for change in ({"metric": "nope"}, {"segment_by": "day"}):
        response = shared_csv_api.client.post(URL, json=upload_body(upload, **change))
        assert response.status_code == 400, response.text
