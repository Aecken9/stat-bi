"""Live API against a seeded NovaCart: shapes, lenses, filters, SQL traces and errors."""

import json
import re
from typing import Any

import numpy as np
import pytest
from scipy import stats
from statsmodels.stats.proportion import proportion_confint

from app.main import MOCKS_DIR
from app.routers.kpis import _kpi
from app.schemas import Kpi
from app.services import InsufficientDataError, bi_queries

NOVACART = {"dataset": "novacart"}
DEFAULT = {"filters": NOVACART, "lens": "statistical"}
CHARTS = ("trend", "channel", "campaigns", "aov")
HYPOTHESIS = {
    "filters": NOVACART,
    "metric": "converted",
    "group_by": "month",
    "groups": ["2026-10", "2026-11"],
}
REGRESSION = {
    "filters": NOVACART,
    "outcome": "net_margin",
    "predictors": ["promo"],
    "controls": ["tenure_days", "tier"],
    "family": "ols",
}
MOBILE = {"dataset": "novacart", "devices": ["mobile"]}
TIMESERIES = {"filters": MOBILE, "metric": "checkout_latency_ms", "freq": "D"}
DISTRIBUTION = {"filters": NOVACART, "metric": "gross_revenue", "trim_pct": 5}

# fixture name -> (method, url, body)
ENDPOINTS: dict[str, tuple[str, str, dict[str, Any] | None]] = {
    "health": ("GET", "/api/health", None),
    "datasets": ("GET", "/api/datasets", None),
    "datasets-upload": ("POST", "/api/datasets/upload", None),
    "dashboard-filter-options": ("GET", "/api/dashboard/filter-options?dataset=novacart", None),
    "dashboard-kpis": ("POST", "/api/dashboard/kpis", DEFAULT),
    **{f"dashboard-chart-{c}": ("POST", f"/api/dashboard/chart/{c}", DEFAULT) for c in CHARTS},
    "dashboard-blindspots": ("POST", "/api/dashboard/blindspots", {"filters": NOVACART}),
    "statlab-hypothesis": ("POST", "/api/statlab/hypothesis", HYPOTHESIS),
    "statlab-regression": ("POST", "/api/statlab/regression", REGRESSION),
    "statlab-timeseries": ("POST", "/api/statlab/timeseries", TIMESERIES),
    "statlab-distribution": ("POST", "/api/statlab/distribution", DISTRIBUTION),
}
WITH_SQL = [name for name in ENDPOINTS if name.startswith(("dashboard-", "statlab-"))]
WITH_SQL.remove("dashboard-filter-options")


def fixture(name: str) -> Any:
    return json.loads((MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8"))


def call(client, name: str) -> Any:
    method, url, body = ENDPOINTS[name]
    if name == "datasets-upload":
        response = client.post(url, files={"file": ("leads.csv", b"a,b\n1,2\n", "text/csv")})
    else:
        response = client.request(method, url, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def rounded(value: Any) -> Any:
    """Floats to 9 places: DuckDB's parallel averages can differ in the last bits between runs."""
    if isinstance(value, float):
        return round(value, 9)
    if isinstance(value, dict):
        return {k: rounded(v) for k, v in value.items()}
    return [rounded(v) for v in value] if isinstance(value, list) else value


def post(client, url: str, body: dict[str, Any]) -> Any:
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture(scope="module")
def responses(api_client) -> dict[str, Any]:
    return {name: call(api_client, name) for name in ENDPOINTS}


# --- Shape (API.md Wave 2 pin 1) ------------------------------------------------------------


def json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    return {str: "string", list: "array", dict: "object"}[type(value)]


def assert_shape(expected: Any, actual: Any, path: str) -> None:
    """Every fixture key is present, at the same nesting, with the same JSON type."""
    assert json_type(actual) == json_type(expected), f"{path}: {actual!r:.80}"
    if isinstance(expected, dict):
        for key, value in expected.items():
            assert key in actual, f"{path}.{key} is missing"
            assert_shape(value, actual[key], f"{path}.{key}")
    elif isinstance(expected, list) and expected:
        # A query without filters binds no parameters, so `params` may be empty.
        assert actual or path.endswith(".params"), f"{path} is empty"
        for i, item in enumerate(actual):
            assert_shape(expected[0], item, f"{path}[{i}]")


@pytest.mark.parametrize("name", ENDPOINTS)
def test_response_has_every_key_of_its_fixture(responses, name):
    expected, actual = fixture(name), responses[name]
    if name == "dashboard-blindspots":  # evidence and presets differ by kind
        by_kind = {spot["kind"]: spot for spot in expected["blindspots"]}
        for spot in actual["blindspots"]:
            assert_shape(by_kind[spot["kind"]], spot, spot["kind"])
        assert_shape(expected["sql"], actual["sql"], "sql")
    elif name == "datasets":  # the fixture also lists an upload, which Wave 2 does not serve
        assert_shape(expected[:1], actual, name)
    else:
        assert_shape(expected, actual, name)


@pytest.mark.parametrize("name", WITH_SQL)
def test_every_sql_trace_re_executes(responses, novacart, name):
    traces = responses[name]["sql"]
    assert traces
    for entry in traces:
        assert entry["sql"].count("?") == len(entry["params"]), entry["label"]
        assert "vw_" in entry["sql"], entry["label"]
        assert novacart.execute(entry["sql"], entry["params"]).fetchall(), entry["label"]


def test_filtered_sql_traces_re_execute_with_their_params(api_client, novacart):
    filters = {"dataset": "novacart", "date_from": "2026-02-01", "channels": ["Email", "Direct"]}
    body = post(api_client, "/api/dashboard/blindspots", {"filters": filters})
    assert any("Email" in entry["params"] for entry in body["sql"])
    for entry in body["sql"]:
        assert entry["sql"].count("?") == len(entry["params"]), entry["label"]
        novacart.execute(entry["sql"], entry["params"]).fetchall()


# --- Metadata -------------------------------------------------------------------------------


def test_health_version_comes_from_the_seed_and_the_build(api_client, responses):
    version = responses["health"]["dataset_version"]
    assert re.fullmatch(r"novacart-20261203-[0-9a-f]{10}", version)
    assert call(api_client, "health")["dataset_version"] == version


def test_datasets_and_filter_options_describe_the_database(responses, novacart):
    (dataset,) = responses["datasets"]
    sessions = novacart.execute("SELECT COUNT(*) FROM fact_sessions").fetchone()[0]
    assert dataset["id"] == "novacart"
    assert dataset["row_counts"]["fact_sessions"] == sessions
    options = responses["dashboard-filter-options"]
    assert (options["date_min"], options["date_max"]) == ("2025-12-01", "2026-11-30")
    assert options["devices"] == ["desktop", "mobile", "tablet"]
    assert sorted(options["tiers"]) == ["Plus", "Standard", "VIP"]


# --- Lenses and filters ---------------------------------------------------------------------


def test_traditional_lens_omits_the_statistics(api_client, responses):
    traditional = {"filters": NOVACART, "lens": "traditional"}
    kpis = post(api_client, "/api/dashboard/kpis", traditional)["kpis"]
    assert all("lens" not in kpi for kpi in kpis)
    statistical = responses["dashboard-kpis"]["kpis"]
    assert rounded([k["value"] for k in kpis]) == rounded([k["value"] for k in statistical])
    for chart in CHARTS:
        body = post(api_client, f"/api/dashboard/chart/{chart}", traditional)
        assert "lens_overlay" not in body
        assert rounded(body["data"]) == rounded(responses[f"dashboard-chart-{chart}"]["data"])


def test_optional_statistics_are_omitted_not_null(responses):
    kpis = {k["id"]: k for k in responses["dashboard-kpis"]["kpis"]}
    assert [k for k, kpi in kpis.items() if "median" in kpi["lens"]] == ["aov"]
    assert set(responses["statlab-regression"]["fit"]) == {"r2", "n"}


def test_filters_change_the_numbers(api_client, responses):
    body = {"filters": {"dataset": "novacart", "regions": ["West"]}, "lens": "statistical"}
    west = post(api_client, "/api/dashboard/kpis", body)["kpis"]
    everyone = responses["dashboard-kpis"]["kpis"]
    assert 0 < west[0]["value"] < everyone[0]["value"]
    points = post(api_client, "/api/dashboard/chart/trend", body)["data"]["points"]
    assert points[-1]["sessions"] == west[0]["value"]
    distribution = post(
        api_client,
        "/api/statlab/distribution",
        DISTRIBUTION | {"filters": {"dataset": "novacart", "tiers": ["VIP"]}},
    )
    assert distribution["summary"]["n"] < responses["statlab-distribution"]["summary"]["n"]


def test_campaign_spend_ignores_segment_filters_and_roi_is_null(api_client, responses):
    everyone = {r["campaign_id"]: r for r in responses["dashboard-chart-campaigns"]["data"]["rows"]}
    for key, values in (("regions", ["West"]), ("devices", ["mobile"]), ("tiers", ["VIP"])):
        body = {"filters": {"dataset": "novacart", key: values}, "lens": "traditional"}
        rows = post(api_client, "/api/dashboard/chart/campaigns", body)["data"]["rows"]
        assert rows and all(r["roi"] is None for r in rows)
        assert all(r["spend"] == everyone[r["campaign_id"]]["spend"] for r in rows)
        assert sum(r["revenue"] for r in rows) < sum(r["revenue"] for r in everyone.values())
    body = {"filters": {"dataset": "novacart", "channels": ["Email"]}, "lens": "traditional"}
    rows = post(api_client, "/api/dashboard/chart/campaigns", body)["data"]["rows"]
    for row in rows:
        assert row["roi"] == pytest.approx(row["revenue"] / row["spend"] - 1)


def test_quarter_charts_use_the_last_two_full_quarters_in_range(api_client):
    filters = {"dataset": "novacart", "date_from": "2025-12-15", "date_to": "2026-07-31"}
    body = {"filters": filters, "lens": "statistical"}
    channel = post(api_client, "/api/dashboard/chart/channel", body)
    assert channel["data"]["periods"] == ["2026-Q1", "2026-Q2"]
    aov = post(api_client, "/api/dashboard/chart/aov", body)
    assert [q["period"] for q in aov["data"]["quarters"]] == ["2026-Q1", "2026-Q2"]
    assert [d["period"] for d in aov["lens_overlay"]["distributions"]] == ["2026-Q1", "2026-Q2"]


def test_kpis_compare_the_last_two_full_months_in_range(api_client, novacart):
    filters = {"dataset": "novacart", "date_from": "2026-03-01", "date_to": "2026-06-15"}
    kpis = post(api_client, "/api/dashboard/kpis", {"filters": filters, "lens": "traditional"})
    expected = novacart.execute(
        "SELECT sessions FROM vw_monthly_kpis WHERE month IN (DATE '2026-04-01', "
        "DATE '2026-05-01') ORDER BY month"
    ).fetchall()
    sessions = kpis["kpis"][0]
    assert [sessions["previous"], sessions["value"]] == [row[0] for row in expected]


def test_unmatched_filter_values_are_not_errors(api_client):
    filters = {"dataset": "novacart", "channels": ["Carrier Pigeon"]}
    body = {"filters": filters, "lens": "statistical"}
    kpis = post(api_client, "/api/dashboard/kpis", body)["kpis"]
    assert all(k["value"] == 0 and k["lens"]["badge"] == "warning" for k in kpis)
    assert all(k["lens"]["p_value"] == 1.0 for k in kpis)
    assert all(k["delta_pct"] is None for k in kpis)  # nothing to compare with, not "no change"
    assert post(api_client, "/api/dashboard/chart/trend", body)["data"]["points"] == []
    assert post(api_client, "/api/dashboard/blindspots", {"filters": filters})["blindspots"] == []


@pytest.mark.parametrize(
    "previous, value, delta",
    [
        (0.0, 5.0, None),
        (0.0, 0.0, None),
        (4.0, 5.0, 25.0),
        (4.0, 4.0, 0.0),
        (-4.0, -3.0, 25.0),
        (4.0, 0.0, -100.0),
    ],
)
def test_a_kpi_change_needs_a_previous_value(previous, value, delta):
    kpi = _kpi("net_margin", "Net margin", "usd", previous, value, None)
    assert kpi["delta_pct"] == delta
    assert Kpi.model_validate(kpi).delta_pct == delta


def test_a_kpi_with_too_few_observations_is_a_warning(api_client):
    # Alumni Pilot's channel, one device and one region still leave plenty of sessions but few
    # orders in a single month.
    filters = {
        "dataset": "novacart",
        "channels": ["Direct"],
        "regions": ["West"],
        "devices": ["tablet"],
    }
    body = {"filters": filters, "lens": "statistical"}
    kpis = {k["id"]: k for k in post(api_client, "/api/dashboard/kpis", body)["kpis"]}
    assert kpis["aov"]["lens"]["badge"] == "warning"
    assert kpis["aov"]["lens"]["p_value"] == 1.0


# --- KPI statistics, re-derived from the views ----------------------------------------------


def test_kpi_tests_match_scipy_on_the_views(responses, novacart):
    kpis = {k["id"]: k for k in responses["dashboard-kpis"]["kpis"]}
    for kpi_id in ("sessions", "revenue", "net_margin"):
        daily = novacart.execute(
            f"SELECT date, {kpi_id} FROM vw_daily_kpis WHERE date >= DATE '2026-10-01'"
        ).df()
        october = daily.loc[daily["date"].dt.month == 10, kpi_id].to_numpy(dtype=float)
        november = daily.loc[daily["date"].dt.month == 11, kpi_id].to_numpy(dtype=float)
        assert (october.size, november.size) == (31, 30)
        welch = stats.ttest_ind(november, october, equal_var=False)
        interval = stats.t.interval(0.95, 29, loc=november.mean(), scale=stats.sem(november))
        kpi = kpis[kpi_id]
        assert kpi["value"] == pytest.approx(november.sum())
        assert kpi["previous"] == pytest.approx(october.sum())
        assert kpi["lens"]["p_value"] == pytest.approx(welch.pvalue)
        assert kpi["lens"]["ci_low"] == pytest.approx(30 * interval[0])
        assert kpi["lens"]["ci_high"] == pytest.approx(30 * interval[1])
    orders = novacart.execute(
        "SELECT month(order_ts) AS m, CAST(gross_revenue AS DOUBLE) AS v FROM vw_order_values "
        "WHERE order_ts >= TIMESTAMP '2026-10-01'"
    ).df()
    october, november = (orders.loc[orders["m"] == m, "v"].to_numpy() for m in (10, 11))
    lens = kpis["aov"]["lens"]
    assert lens["p_value"] == pytest.approx(
        stats.ttest_ind(november, october, equal_var=False).pvalue
    )
    assert lens["median"] == pytest.approx(np.median(november))


# --- Stat Lab behaviour ---------------------------------------------------------------------


def test_continuous_hypothesis_uses_the_pinned_shape(api_client):
    body = HYPOTHESIS | {"metric": "gross_revenue", "group_by": "quarter"}
    body["groups"] = ["2026-Q2", "2026-Q3"]
    response = post(api_client, "/api/statlab/hypothesis", body)
    result = response["result"]
    assert result["test"] == "welch_t"
    assert response["continuous_method"] == "welch_bca"
    assert {"estimand", "diff", "t", "df", "cohens_d", "mde", "mde_units"} <= set(result)
    assert "power" not in result
    assert set(result["groups"][0]) == {"name", "n", "mean", "median", "sd", "ci_low", "ci_high"}
    assert [g["n"] for g in result["groups"]] == [1940, 1964]
    assert result["diff"] == pytest.approx(22.545, abs=0.01)
    assert set(response["charts"]) == {"group_summaries", "bootstrap_diff"}


def test_hypothesis_without_groups_tests_each_against_the_pool(api_client):
    body = {"filters": NOVACART, "metric": "converted", "group_by": "campaign_name"}
    response = post(api_client, "/api/statlab/hypothesis", body)
    result = response["result"]
    assert result["test"] == "bh_fdr_vs_pooled"
    assert (len(result["groups"]), result["n_significant"], result["alpha"]) == (18, 0, 0.05)
    rates = [g["rate_pct"] for g in result["groups"]]
    assert rates == sorted(rates, reverse=True)
    p_values = [g["p_value"] for g in result["groups"]]
    q_values = stats.false_discovery_control(p_values, method="bh")
    assert [g["q_value"] for g in result["groups"]] == pytest.approx(list(q_values))
    assert set(response["charts"]) == {"funnel"}


def test_group_intervals_follow_the_requested_alpha(api_client):
    body = {"filters": NOVACART, "metric": "converted", "group_by": "device", "alpha": 0.3}
    for group in post(api_client, "/api/statlab/hypothesis", body)["result"]["groups"]:
        low, high = proportion_confint(group["successes"], group["n"], alpha=0.3, method="wilson")
        assert (group["ci_low"], group["ci_high"]) == pytest.approx((100 * low, 100 * high))


def test_an_order_value_interval_is_never_negative(api_client):
    filters = {"dataset": "novacart", "channels": ["Paid Search"], "devices": ["tablet"]}
    body = {"filters": filters, "lens": "statistical"}
    kpis = {k["id"]: k for k in post(api_client, "/api/dashboard/kpis", body)["kpis"]}
    assert kpis["aov"]["lens"]["ci_low"] >= 0


def test_logit_regression_reports_auc(api_client):
    body = {
        "filters": NOVACART,
        "outcome": "converted",
        "predictors": ["tier"],
        "controls": ["tenure_days"],
        "family": "logit",
    }
    response = post(api_client, "/api/statlab/regression", body)
    assert set(response["fit"]) == {"auc", "n"}
    assert 0.5 <= response["fit"]["auc"] <= 1
    assert {"tier[Plus]", "tier[VIP]", "tenure_days"} <= {c["term"] for c in response["adjusted"]}


@pytest.mark.parametrize(
    "metric",
    ["sessions", "orders", "conversion_pct", "revenue", "net_margin", "aov", "checkout_latency_ms"],
)
@pytest.mark.parametrize("freq", ["D", "W"])
def test_every_timeseries_metric_runs(api_client, metric, freq):
    body = {"filters": NOVACART, "metric": metric, "freq": freq, "horizon": 4}
    response = post(api_client, "/api/statlab/timeseries", body)
    assert len(response["stl"]) == (365 if freq == "D" else 52)
    assert len(response["forecast"]) == 4


def test_weekly_series_sum_days_and_re_derive_ratios(api_client, novacart):
    week = novacart.execute(
        "SELECT SUM(revenue), SUM(orders), SUM(sessions) FROM vw_daily_kpis "
        "WHERE date BETWEEN DATE '2026-03-02' AND DATE '2026-03-08'"
    ).fetchone()
    revenue, orders, sessions = (float(v) for v in week)
    # 2026-03-01 is a Sunday: the first complete week starts on the 2nd.
    filters = {"dataset": "novacart", "date_from": "2026-03-01"}
    for metric, expected in (
        ("revenue", revenue),
        ("aov", revenue / orders),
        ("conversion_pct", 100 * orders / sessions),
    ):
        body = {"filters": filters, "metric": metric, "freq": "W"}
        first = post(api_client, "/api/statlab/timeseries", body)["stl"][0]
        assert first["date"] == "2026-03-02"
        assert first["observed"] == pytest.approx(expected)
    latency = novacart.execute(
        "SELECT AVG(checkout_latency_ms) FROM vw_sessions "
        "WHERE date BETWEEN DATE '2026-03-02' AND DATE '2026-03-08'"
    ).fetchone()[0]
    body = {"filters": filters, "metric": "checkout_latency_ms", "freq": "W"}
    first = post(api_client, "/api/statlab/timeseries", body)["stl"][0]
    assert first["observed"] == pytest.approx(latency)


@pytest.mark.parametrize(("statistic", "col", "q"), [
    ("p75", "p75_checkout_latency_ms", 0.75),
    ("p95", "p95_checkout_latency_ms", 0.95),
])
def test_latency_percentiles_match_view_and_weekly_quantiles(
    api_client, novacart, statistic, col, q
):
    body = {"filters": MOBILE, "metric": "checkout_latency_ms", "freq": "D", "statistic": statistic}
    response = post(api_client, "/api/statlab/timeseries", body)
    assert response["statistic"] == statistic
    assert any("vw_mobile_latency_daily" in entry["sql"] for entry in response["sql"])
    expected_day = novacart.execute(
        f"SELECT {col} FROM vw_mobile_latency_daily "
        "WHERE device = 'mobile' AND date = DATE '2026-08-12'"
    ).fetchone()[0]
    aug12 = next(pt for pt in response["stl"] if pt["date"] == "2026-08-12")
    assert aug12["observed"] == pytest.approx(expected_day)
    assert response["level_shift"]["date"] == "2026-08-12"
    assert response["level_shift"]["removed_from_stl"] is True
    assert response["cusum_p"]["floor_hit"] is True
    assert response["forecast_fit_from"] == "2026-08-12"
    assert response["backtest"]["windows"] >= 1
    assert response["interpretation"]["evidence_level"] == "descriptive"
    assert "pricing" not in response["interpretation"]["executive"]["action"].lower()

    # Weekly percentile computes true weekly quantile over complete Mon-Sun weeks.
    filters = {"dataset": "novacart", "devices": ["mobile"], "date_from": "2026-03-01"}
    weekly = post(
        api_client,
        "/api/statlab/timeseries",
        {"filters": filters, "metric": "checkout_latency_ms", "freq": "W", "statistic": statistic},
    )
    expected_week = novacart.execute(
        f"SELECT QUANTILE_CONT(CAST(checkout_latency_ms AS DOUBLE), {q}) FROM vw_sessions "
        "WHERE device = 'mobile' AND date BETWEEN DATE '2026-03-02' AND DATE '2026-03-08'"
    ).fetchone()[0]
    assert weekly["stl"][0]["date"] == "2026-03-02"
    assert weekly["stl"][0]["observed"] == pytest.approx(expected_week)


def test_latency_percentiles_are_ordered_and_rejected_on_other_metrics(api_client):
    means = post(api_client, "/api/statlab/timeseries", TIMESERIES | {"statistic": "mean"})
    p75s = post(api_client, "/api/statlab/timeseries", TIMESERIES | {"statistic": "p75"})
    p95s = post(api_client, "/api/statlab/timeseries", TIMESERIES | {"statistic": "p95"})
    mean_aug = next(p["observed"] for p in means["stl"] if p["date"] == "2026-08-12")
    p75_aug = next(p["observed"] for p in p75s["stl"] if p["date"] == "2026-08-12")
    p95_aug = next(p["observed"] for p in p95s["stl"] if p["date"] == "2026-08-12")
    assert mean_aug < p75_aug < p95_aug

    # Drift- and weekday-adjusted level shift aligns with T6's t6_step_ms (~168.85 ms).
    assert means["level_shift"]["size"] == pytest.approx(168.85, abs=0.1)
    assert means["level_shift"]["ci_low"] == pytest.approx(164.24, abs=0.1)
    assert means["level_shift"]["ci_high"] == pytest.approx(173.45, abs=0.1)
    assert means["backtest"]["windows"] == 6
    assert means["backtest"]["coverage_80"] == pytest.approx(0.7167, abs=0.01)
    assert means["backtest"]["coverage_95"] == pytest.approx(0.9056, abs=0.01)

    bad = api_client.post(
        "/api/statlab/timeseries",
        json={"filters": NOVACART, "metric": "revenue", "freq": "D", "statistic": "p95"},
    )
    assert_error(bad, 400, "bad_filter")


# --- Errors ---------------------------------------------------------------------------------


def assert_error(response, status: int, code: str) -> str:
    assert response.status_code == status, response.text
    assert set(response.json()) == {"error"}
    error = response.json()["error"]
    assert error["code"] == code
    for leak in ("Traceback", ".duckdb", "site-packages", ":\\", "/backend/"):
        assert leak not in error["message"]
    return error["message"]


@pytest.mark.parametrize(
    ("url", "body"),
    [
        (
            "/api/dashboard/kpis",
            {
                "filters": {
                    "dataset": "novacart",
                    "date_from": "2026-05-02",
                    "date_to": "2026-05-01",
                },
                "lens": "traditional",
            },
        ),
        ("/api/statlab/hypothesis", HYPOTHESIS | {"metric": "profit"}),
        ("/api/statlab/hypothesis", HYPOTHESIS | {"group_by": "weekday"}),
        ("/api/statlab/hypothesis", HYPOTHESIS | {"group_by": "promo", "groups": None}),
        ("/api/statlab/hypothesis", HYPOTHESIS | {"groups": ["2026-10", "2026-10"]}),
        ("/api/statlab/hypothesis", HYPOTHESIS | {"metric": "gross_revenue", "groups": None}),
        ("/api/statlab/regression", REGRESSION | {"family": "logit"}),
        ("/api/statlab/regression", REGRESSION | {"predictors": ["weather"]}),
        ("/api/statlab/regression", REGRESSION | {"controls": ["promo"]}),
        ("/api/statlab/timeseries", TIMESERIES | {"metric": "profit"}),
        ("/api/statlab/timeseries", TIMESERIES | {"metric": "profit", "freq": "W"}),
        ("/api/statlab/distribution", DISTRIBUTION | {"metric": "sessions"}),
    ],
)
def test_bad_filters_are_400(api_client, url, body):
    assert_error(api_client.post(url, json=body), 400, "bad_filter")


NOTHING = {"dataset": "novacart", "channels": ["Carrier Pigeon"]}
ONE_MONTH = {"dataset": "novacart", "date_from": "2026-11-01"}


@pytest.mark.parametrize(
    ("url", "body"),
    [
        ("/api/dashboard/kpis", {"filters": ONE_MONTH, "lens": "traditional"}),
        ("/api/dashboard/chart/channel", {"filters": ONE_MONTH, "lens": "traditional"}),
        ("/api/dashboard/chart/aov", {"filters": ONE_MONTH, "lens": "traditional"}),
        ("/api/dashboard/chart/channel", {"filters": NOTHING, "lens": "traditional"}),
        ("/api/dashboard/chart/aov", {"filters": NOTHING, "lens": "traditional"}),
        ("/api/statlab/hypothesis", HYPOTHESIS | {"groups": ["2026-10", "2031-01"]}),
        (
            "/api/statlab/hypothesis",  # 18 sessions: fewer than the 30 a test needs
            HYPOTHESIS | {"group_by": "campaign_name", "groups": ["Alumni Pilot", "Nope"]},
        ),
        ("/api/statlab/regression", REGRESSION | {"filters": NOTHING}),
        ("/api/statlab/timeseries", TIMESERIES | {"filters": NOTHING}),
        ("/api/statlab/timeseries", TIMESERIES | {"filters": NOTHING, "freq": "W"}),
        (
            "/api/statlab/timeseries",
            TIMESERIES | {"filters": {"dataset": "novacart", "date_from": "2026-11-20"}},
        ),
        ("/api/statlab/distribution", DISTRIBUTION | {"filters": NOTHING}),
    ],
)
def test_too_little_data_is_422(api_client, url, body):
    assert_error(api_client.post(url, json=body), 422, "insufficient_data")


@pytest.mark.parametrize("name", [n for n in ENDPOINTS if ENDPOINTS[n][2] is not None])
def test_unknown_dataset_is_404(api_client, name):
    method, url, body = ENDPOINTS[name]
    other = body | {"filters": body["filters"] | {"dataset": "upload_7f3a9c"}}
    assert_error(api_client.request(method, url, json=other), 404, "dataset_not_found")


def test_unknown_dataset_in_a_query_string_is_404(api_client):
    response = api_client.get("/api/dashboard/filter-options?dataset=..%2Fsecrets")
    assert_error(response, 404, "dataset_not_found")


def test_a_missing_database_does_not_leak_its_path(api_client, monkeypatch, tmp_path):
    monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path))
    message = assert_error(api_client.get("/api/health"), 404, "dataset_not_found")
    assert str(tmp_path) not in message


def test_invalid_requests_stay_422_without_a_database(api_client, monkeypatch, tmp_path):
    monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path))
    response = api_client.post("/api/dashboard/kpis", json={"filters": NOVACART, "lens": "x"})
    assert_error(response, 422, "bad_filter")


@pytest.mark.parametrize(
    ("url", "raw", "status"),
    [
        (
            "/api/dashboard/kpis",
            r'{"filters":{"dataset":"novacart","channels":["\ud800"]},"lens":"traditional"}',
            400,
        ),
        ("/api/dashboard/blindspots", r'{"filters":{"dataset":"\ud800"}}', 400),
        (
            "/api/statlab/hypothesis",
            r'{"filters":{"dataset":"novacart"},"metric":"converted","group_by":"channel",'
            r'"groups":["Email","\ud800"]}',
            400,
        ),
        ("/api/dashboard/kpis", r'{"filters":{"dataset":"novacart"},"lens":"\ud800"}', 422),
    ],
)
def test_unpaired_surrogates_are_bad_filters(api_client, url, raw, status):
    response = api_client.post(url, content=raw, headers={"content-type": "application/json"})
    assert_error(response, status, "bad_filter")


def test_an_oversized_filter_list_is_a_bad_filter(api_client):
    filters = {"dataset": "novacart", "channels": ["x"] * 1001}
    response = api_client.post("/api/dashboard/blindspots", json={"filters": filters})
    assert_error(response, 400, "bad_filter")


@pytest.mark.parametrize(
    ("chart_id", "extra"),
    [
        ("campaigns", {"channels": ["Organic Search"]}),  # one campaign
        ("campaigns", {"channels": ["Carrier Pigeon"]}),  # none
        (
            "aov",  # a quarter with a single order
            {
                "channels": ["Email"],
                "tiers": ["Standard"],
                "regions": ["West"],
                "devices": ["tablet"],
            },
        ),
    ],
)
def test_a_cohort_too_small_for_an_overlay_keeps_its_data(api_client, chart_id, extra):
    url = f"/api/dashboard/chart/{chart_id}"
    filters = {"dataset": "novacart"} | extra
    traditional = post(api_client, url, {"filters": filters, "lens": "traditional"})
    statistical = post(api_client, url, {"filters": filters, "lens": "statistical"})
    assert "lens_overlay" not in statistical
    assert rounded(statistical["data"]) == rounded(traditional["data"])


def test_aov_without_a_promo_comparison_omits_the_overlay(api_client, monkeypatch):
    def no_comparison(frame):
        raise InsufficientDataError("promo is constant")

    monkeypatch.setattr("app.routers.charts.promo_models", no_comparison)
    response = post(api_client, "/api/dashboard/chart/aov", DEFAULT)
    assert "lens_overlay" not in response
    assert [q["period"] for q in response["data"]["quarters"]] == ["2026-Q2", "2026-Q3"]


def test_the_order_value_interval_is_the_latest_months_own(api_client, novacart):
    # One order in October, three in November: no test, but November has an interval.
    filters = {
        "dataset": "novacart",
        "channels": ["Direct"],
        "regions": ["Midwest"],
        "devices": ["desktop"],
        "tiers": ["Plus"],
    }
    body = {"filters": filters, "lens": "statistical"}
    kpi = next(k for k in post(api_client, "/api/dashboard/kpis", body)["kpis"] if k["id"] == "aov")
    november = np.array(
        [
            float(row[0])
            for row in novacart.execute(
                "SELECT gross_revenue FROM vw_sessions WHERE converted AND channel = 'Direct' "
                "AND region = 'Midwest' AND device = 'desktop' AND tier = 'Plus' "
                "AND date >= DATE '2026-11-01'"
            ).fetchall()
        ]
    )
    low, high = stats.t.interval(0.95, november.size - 1, november.mean(), stats.sem(november))
    assert (november.size, kpi["lens"]["badge"], kpi["lens"]["p_value"]) == (3, "warning", 1.0)
    assert (kpi["lens"]["ci_low"], kpi["lens"]["ci_high"]) == pytest.approx((max(low, 0.0), high))


@pytest.mark.parametrize("metric", ["revenue", "aov", "conversion_pct"])
def test_a_weekly_series_traces_only_the_queries_it_reads(api_client, metric):
    body = {"filters": NOVACART, "metric": metric, "freq": "W"}
    response = post(api_client, "/api/statlab/timeseries", body)
    traced = [json.dumps(entry) for entry in response["sql"]]
    expected = {"revenue": 1, "aov": 2, "conversion_pct": 2}[metric]
    assert len(traced) == 1 + expected  # the date bounds, then one daily query per sum


def test_date_bounds_are_queried_once_per_request(api_client, monkeypatch):
    calls = []
    real = bi_queries.get_filter_options

    def counted(conn):
        calls.append(1)
        return real(conn)

    monkeypatch.setattr(bi_queries, "get_filter_options", counted)
    post(api_client, "/api/dashboard/blindspots", {"filters": NOVACART})
    assert len(calls) == 1


def test_a_continuous_metric_without_groups_is_rejected_before_any_query(api_client, monkeypatch):
    def unreachable(*args, **kwargs):
        raise AssertionError("queried")

    monkeypatch.setattr(bi_queries, "get_hypothesis_frame", unreachable)
    body = HYPOTHESIS | {"metric": "gross_revenue", "groups": None}
    assert_error(api_client.post("/api/statlab/hypothesis", json=body), 400, "bad_filter")


def test_an_upload_without_a_file_is_upload_invalid(api_client):
    assert_error(api_client.post("/api/datasets/upload"), 422, "upload_invalid")


def test_unknown_routes_and_methods_keep_fastapis_body(api_client):
    assert api_client.get("/api/nope").json() == {"detail": "Not Found"}
    response = api_client.get("/api/dashboard/kpis")
    assert (response.status_code, response.json()) == (405, {"detail": "Method Not Allowed"})


# --- Wave 5: Distribution studio and Order value segments (L-LAB-DIST) ----------------------


def test_distribution_segments_fences_qq_concentration_and_tail(api_client, novacart):
    all_res = post(api_client, "/api/statlab/distribution", DISTRIBUTION)
    retail_res = post(api_client, "/api/statlab/distribution", DISTRIBUTION | {"segment": "retail"})
    wholesale_res = post(
        api_client, "/api/statlab/distribution", DISTRIBUTION | {"segment": "wholesale"}
    )

    assert (all_res["segment"], retail_res["segment"], wholesale_res["segment"]) == (
        "all",
        "retail",
        "wholesale",
    )
    assert retail_res["summary"]["n"] + wholesale_res["summary"]["n"] == all_res["summary"]["n"]
    assert all_res["summary"]["n"] == 7634
    assert wholesale_res["summary"]["n"] == 6
    assert all_res["interpretation"]["evidence_level"] == "descriptive"

    # Medcouple fences default for skewed positive data and stop flagging 533 normal orders.
    assert all_res["fence_method"] == "medcouple"
    assert retail_res["fence_method"] == "medcouple"
    assert wholesale_res["fence_method"] == "iqr"
    stats_all = all_res["interpretation"]["details"]["statistics"]
    assert stats_all["n_iqr_outliers"] == 533
    assert stats_all["n_medcouple_outliers"] == len(all_res["outliers"]) == 86
    assert stats_all["tail_dominated"] == 1.0
    assert retail_res["interpretation"]["details"]["statistics"]["tail_dominated"] == 0.0

    # Log-normal Q-Q is default for positive money with zero clipping; normal Q-Q annotates whales.
    assert all_res["qq_kind"] == "lognormal"
    assert all_res["clipped_points"] == []
    assert all_res["qq"]["sample"][-1] == pytest.approx(np.log(12599.84), abs=1e-4)

    normal_res = post(api_client, "/api/statlab/distribution", DISTRIBUTION | {"qq": "normal"})
    assert normal_res["qq_kind"] == "normal"
    assert len(normal_res["clipped_points"]) == 6
    assert max(pt["sample"] for pt in normal_res["clipped_points"]) == pytest.approx(12599.84)

    # Concentration, Lorenz curve, and top-tail robustness check.
    assert all_res["concentration"]["top_0_1_pct_share"] == pytest.approx(6.02, abs=0.05)
    assert all_res["concentration"]["top_1_pct_share"] == pytest.approx(10.33, abs=0.05)
    assert len(all_res["lorenz"]) == 21
    assert (all_res["lorenz"][0]["value_pct"], all_res["lorenz"][-1]["value_pct"]) == (0.0, 100.0)
    assert [p["top_pct"] for p in all_res["tail_sensitivity"]] == [0.0, 0.1, 0.5, 1.0, 2.0, 5.0]
    assert all_res["tail_sensitivity"][0]["n_removed"] == 0
    assert all_res["tail_sensitivity"][0]["mean"] == pytest.approx(all_res["summary"]["mean"])

    # Non-money metric defaults to normal Q-Q and classic IQR when symmetric.
    latency_res = post(
        api_client,
        "/api/statlab/distribution",
        {"filters": NOVACART, "metric": "checkout_latency_ms", "trim_pct": 0},
    )
    assert latency_res["qq_kind"] == "normal"
    assert latency_res["fence_method"] == "iqr"

    # Segment SQL traces re-execute cleanly on DuckDB.
    for body in (retail_res, wholesale_res):
        assert any("is_wholesale = ?" in entry["sql"] for entry in body["sql"])
        for entry in body["sql"]:
            assert entry["sql"].count("?") == len(entry["params"])
            assert novacart.execute(entry["sql"], entry["params"]).fetchall()


def test_distribution_rejects_segment_on_upload_and_nonpositive_lognormal(
    api_client, monkeypatch, tmp_path
):
    monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path))
    csv_bytes = b"id,val\n" + b"\n".join(f"{i},{i - 5}".encode() for i in range(40))
    upload = api_client.post(
        "/api/datasets/upload", files={"file": ("signed.csv", csv_bytes, "text/csv")}
    )
    assert upload.status_code == 200, upload.text
    ds_id = upload.json()["dataset_id"]

    # Segment != all is bad_filter on uploads.
    bad_seg = api_client.post(
        "/api/statlab/distribution",
        json={"filters": {"dataset": ds_id}, "metric": "val", "trim_pct": 0, "segment": "retail"},
    )
    assert_error(bad_seg, 400, "bad_filter")

    # Log-normal Q-Q rejects non-positive values.
    bad_qq = api_client.post(
        "/api/statlab/distribution",
        json={"filters": {"dataset": ds_id}, "metric": "val", "trim_pct": 0, "qq": "lognormal"},
    )
    assert_error(bad_qq, 400, "bad_filter")


def test_aov_chart_segment_option_filters_orders_and_sets_card_metadata(api_client, novacart):
    all_aov = post(api_client, "/api/dashboard/chart/aov", DEFAULT)
    retail_aov = post(
        api_client, "/api/dashboard/chart/aov", DEFAULT | {"options": {"segment": "retail"}}
    )
    wholesale_aov = post(
        api_client, "/api/dashboard/chart/aov", DEFAULT | {"options": {"segment": "wholesale"}}
    )

    for res in (all_aov, retail_aov):
        assert res["comparison_window"] == "2026-Q3 vs 2026-Q2"
        assert res["evidence_level"] == "descriptive"
    assert "comparison_window" not in wholesale_aov
    assert wholesale_aov["evidence_level"] == "descriptive"

    # Retail removes the 6 Q3 wholesale orders without deleting legitimate retail orders.
    q2_r, q3_r = retail_aov["data"]["quarters"]
    assert (q2_r["orders"], q3_r["orders"]) == (1940, 1958)
    assert q3_r["mean_order_value"] == pytest.approx(120.68, abs=0.05)
    assert q3_r["median_order_value"] == pytest.approx(89.60, abs=0.05)
    assert retail_aov["lens_overlay"]["wholesale_values"] == []
    assert retail_aov["lens_overlay"]["segment"] == "retail"

    # Wholesale isolates the 6 Q3 wholesale orders cleanly.
    (q3_w,) = wholesale_aov["data"]["quarters"]
    assert q3_w["period"] == "2026-Q3"
    assert q3_w["orders"] == 6
    assert q3_w["mean_order_value"] == pytest.approx(9819.02, abs=0.05)
    assert len(wholesale_aov["lens_overlay"]["wholesale_values"]) == 6
    assert wholesale_aov["lens_overlay"]["segment"] == "wholesale"

    # Segment SQL traces re-execute cleanly.
    for body in (retail_aov, wholesale_aov):
        assert any("is_wholesale = ?" in entry["sql"] for entry in body["sql"])
        for entry in body["sql"]:
            assert entry["sql"].count("?") == len(entry["params"])
            novacart.execute(entry["sql"], entry["params"]).fetchall()
