"""Contract tests: fixtures parse with their models, stub routes serve them, trap numbers hold."""

import itertools
import json
import re
from datetime import date, timedelta
from typing import Any

import duckdb
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, TypeAdapter, ValidationError
from scipy import stats

from app import schemas as s
from app.db.database import get_conn, load_csv
from app.main import MOCKS_DIR, app
from app.services import InsufficientDataError
from app.services.comparison import resolve_comparison_window
from app.services.sql_guard import SqlGuardError, count_placeholders, validate_sql

API_MD = MOCKS_DIR.parents[2] / "docs" / "contracts" / "API.md"

# fixture name -> (response model, method, url, JSON request body)
FULL = {"dataset": "novacart"}
DASHBOARD = {"filters": FULL, "lens": "statistical"}
ENDPOINTS: dict[str, tuple[Any, str, str, dict[str, Any] | None]] = {
    "health": (s.HealthResponse, "GET", "/api/health", None),
    "datasets": (list[s.Dataset], "GET", "/api/datasets", None),
    "datasets-upload": (s.DatasetUploadResponse, "POST", "/api/datasets/upload", None),
    "datasets-upload_7f3a9c-overview": (
        s.DatasetOverviewResponse,
        "POST",
        "/api/datasets/upload_7f3a9c/overview",
        {"lens": "statistical"},
    ),
    "statlab-options-novacart": (
        s.StatLabOptionsResponse,
        "GET",
        "/api/statlab/options/novacart",
        None,
    ),
    "statlab-options-upload_7f3a9c": (
        s.StatLabOptionsResponse,
        "GET",
        "/api/statlab/options/upload_7f3a9c",
        None,
    ),
    "dashboard-filter-options": (
        s.FilterOptionsResponse,
        "GET",
        "/api/dashboard/filter-options?dataset=novacart",
        None,
    ),
    "dashboard-kpis": (s.KpisResponse, "POST", "/api/dashboard/kpis", DASHBOARD),
    **{
        f"dashboard-chart-{chart}": (
            s.ChartResponse,
            "POST",
            f"/api/dashboard/chart/{chart}",
            DASHBOARD,
        )
        for chart in ("trend", "channel", "campaigns", "aov", "revenue_bridge")
    },
    "dashboard-blindspots": (
        s.BlindspotsResponse,
        "POST",
        "/api/dashboard/blindspots",
        {"filters": FULL},
    ),
    "dashboard-channel-economics": (
        s.ChannelEconomicsResponse,
        "POST",
        "/api/dashboard/channel-economics",
        DASHBOARD,
    ),
    "insights-explore": (
        s.ExploreResponse,
        "POST",
        "/api/insights/explore",
        {"filters": FULL},
    ),
    "insights-what-changed": (
        s.WhatChangedResponse,
        "POST",
        "/api/insights/what-changed",
        {"filters": FULL},
    ),
    "insights-root-cause": (
        s.RootCauseResponse,
        "POST",
        "/api/insights/root-cause",
        {"filters": FULL},
    ),
    "insights-session-budget": (
        s.SessionBudgetResponse,
        "POST",
        "/api/insights/session-budget",
        {"tests": []},
    ),
    "statlab-hypothesis": (
        s.HypothesisResponse,
        "POST",
        "/api/statlab/hypothesis",
        {"filters": FULL, "metric": "converted", "group_by": "month"},
    ),
    "statlab-regression": (
        s.RegressionResponse,
        "POST",
        "/api/statlab/regression",
        {
            "filters": FULL,
            "outcome": "net_margin",
            "predictors": ["promo"],
            "controls": ["tenure_days", "tier"],
            "family": "ols",
        },
    ),
    "statlab-timeseries": (
        s.TimeseriesResponse,
        "POST",
        "/api/statlab/timeseries",
        {"filters": FULL, "metric": "checkout_latency_ms", "freq": "D"},
    ),
    "statlab-distribution": (
        s.DistributionResponse,
        "POST",
        "/api/statlab/distribution",
        {"filters": FULL, "metric": "gross_revenue", "trim_pct": 5},
    ),
    "statlab-event-impact": (
        s.EventImpactResponse,
        "POST",
        "/api/statlab/event-impact",
        {
            "filters": FULL,
            "metric": "checkout_latency_ms",
            "event_date": "2026-08-12",
            "segment_by": "device",
            "treated": "mobile",
            "control": "desktop",
        },
    ),
    "sql-schema-novacart": (
        s.SqlSchemaResponse,
        "GET",
        "/api/sql/schema/novacart",
        None,
    ),
    "sql-schema-upload_7f3a9c": (
        s.SqlSchemaResponse,
        "GET",
        "/api/sql/schema/upload_7f3a9c",
        None,
    ),
    "sql-query": (
        s.SqlQueryResponse,
        "POST",
        "/api/sql/query",
        {"dataset": "novacart", "sql": "SELECT * FROM vw_monthly_kpis"},
    ),
}
PRESET_REQUESTS: dict[str, type[BaseModel]] = {
    "hypothesis": s.HypothesisRequest,
    "regression": s.RegressionRequest,
    "timeseries": s.TimeseriesRequest,
    "distribution": s.DistributionRequest,
    "event_impact": s.EventImpactRequest,
}

client = TestClient(app)


def load(name: str) -> Any:
    return json.loads((MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8"))


def call(name: str):
    _, method, url, body = ENDPOINTS[name]
    if name == "datasets-upload":
        return client.post(url, files={"file": ("leads.csv", b"a,b\n1,2\n", "text/csv")})
    return client.request(method, url, json=body)


def sql_traces() -> list[tuple[str, dict[str, Any]]]:
    found = []
    for name in ENDPOINTS:
        payload = load(name)
        if isinstance(payload, dict):
            found += [(name, entry) for entry in payload.get("sql", [])]
    return found


# --- Contract shape -------------------------------------------------------------------------


def test_mock_files_match_the_names_in_api_md():
    section = API_MD.read_text(encoding="utf-8").split("## Mock fixture file names")[1]
    section = section.split("\n## ")[0]
    listed = section.split("Each file holds the response body.")[1].split("There is no per-lens")[0]
    expected = set(re.findall(r"`([a-z0-9_-]+)`", listed))
    assert expected == set(ENDPOINTS)
    assert {path.stem for path in MOCKS_DIR.glob("*.json")} == expected


@pytest.mark.parametrize("name", ENDPOINTS)
def test_fixture_parses_with_its_model(name):
    model = ENDPOINTS[name][0]
    text = (MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8")
    TypeAdapter(model).validate_json(text, strict=True)


def test_unknown_keys_are_rejected():
    payload = load("health") | {"datset_version": "typo"}
    with pytest.raises(ValidationError):
        s.HealthResponse.model_validate(payload)


def test_upload_answers_with_its_model(monkeypatch, tmp_path):
    # CCR #5/#9: every route is live; test_api_*.py and test_csv_*.py cover the answers.
    monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path))
    response = call("datasets-upload")
    assert response.status_code == 200, response.text
    s.DatasetUploadResponse.model_validate(response.json())


def test_openapi_lists_exactly_the_contract_operations():
    spec = app.openapi()
    operations = {(method.upper(), path) for path, item in spec["paths"].items() for method in item}
    assert operations == {
        ("GET", "/api/health"),
        ("GET", "/api/datasets"),
        ("POST", "/api/datasets/upload"),
        ("GET", "/api/dashboard/filter-options"),
        ("POST", "/api/dashboard/kpis"),
        ("POST", "/api/dashboard/chart/{chart_id}"),
        ("POST", "/api/dashboard/blindspots"),
        ("POST", "/api/dashboard/channel-economics"),
        ("POST", "/api/insights/explore"),
        ("POST", "/api/insights/what-changed"),
        ("POST", "/api/insights/root-cause"),
        ("POST", "/api/insights/session-budget"),
        ("POST", "/api/statlab/hypothesis"),
        ("POST", "/api/statlab/regression"),
        ("POST", "/api/statlab/timeseries"),
        ("POST", "/api/statlab/distribution"),
        ("POST", "/api/statlab/event-impact"),
        ("POST", "/api/datasets/{dataset_id}/overview"),
        ("GET", "/api/statlab/options/{dataset}"),
        ("GET", "/api/sql/schema/{dataset}"),
        ("POST", "/api/sql/query"),
        ("POST", "/api/sql/export"),
    }
    components = spec["components"]["schemas"]
    assert [name for name in components if name.startswith("Filters")] == ["Filters"]
    assert "ErrorResponse" in components
    assert "HTTPValidationError" not in components


@pytest.mark.parametrize("name", ENDPOINTS)
def test_route_declares_its_contract_models(name):
    model, method, url, body = ENDPOINTS[name]
    path = url.split("?")[0]
    if name.startswith("dashboard-chart-"):
        path = "/api/dashboard/chart/{chart_id}"
    if name.endswith("-overview"):
        path = "/api/datasets/{dataset_id}/overview"
    if name.startswith("statlab-options-"):
        path = "/api/statlab/options/{dataset}"
    if name.startswith("sql-schema-"):
        path = "/api/sql/schema/{dataset}"
    operation = app.openapi()["paths"][path][method.lower()]
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    if name == "datasets":
        assert schema["type"] == "array"
        schema, model = schema["items"], s.Dataset
    assert schema["$ref"] == f"#/components/schemas/{model.__name__}"
    if body is not None:
        content = operation["requestBody"]["content"]["application/json"]["schema"]
        request_name = model.__name__.removesuffix("Response") + "Request"
        assert content["$ref"] == f"#/components/schemas/{request_name}"


@pytest.mark.parametrize(
    ("model", "field"),
    [
        ("HypothesisRequest", "alpha"),
        ("TimeseriesRequest", "horizon"),
        ("ExploreRequest", "alpha"),
        ("ExploreRequest", "min_n"),
        ("ExploreRequest", "max_findings"),
        ("WhatChangedRequest", "limit"),
        ("RootCauseRequest", "metric"),
        ("SessionBudgetRequest", "alpha"),
        ("EventImpactRequest", "pre_weeks"),
        ("EventImpactRequest", "post_weeks"),
        ("EventImpactRequest", "freq"),
        ("EventImpactRequest", "alpha"),
        ("SqlQueryRequest", "limit"),
    ],
)
def test_defaulted_request_fields_stay_optional_in_generated_types(model, field):
    # openapi-typescript marks a property with a `default` as required, so neither may appear.
    schema = app.openapi()["components"]["schemas"][model]
    assert field not in schema["required"]
    assert "default" not in schema["properties"][field]


def test_cors_allows_the_vite_dev_server():
    response = client.options(
        "/api/dashboard/kpis",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
    )
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


@pytest.mark.parametrize(
    ("url", "body"),
    [
        ("/api/dashboard/kpis", {"filters": FULL, "lens": "bayesian"}),
        ("/api/dashboard/chart/pie", DASHBOARD),
        ("/api/dashboard/blindspots", {"filters": {"dataset": "novacart", "chanels": []}}),
        (
            "/api/statlab/hypothesis",
            {"filters": FULL, "metric": "converted", "group_by": "month", "alpha": 1},
        ),
        (
            "/api/statlab/regression",
            {"filters": FULL, "outcome": "y", "predictors": [], "controls": [], "family": "ols"},
        ),
        (
            "/api/statlab/timeseries",
            {"filters": FULL, "metric": "m", "freq": "D", "horizon": 366},
        ),
        ("/api/statlab/distribution", {"filters": FULL, "metric": "m", "trim_pct": 5.5}),
        # Wave 5 pins: typed options and thresholds reject typos and impossible values.
        ("/api/dashboard/chart/aov", DASHBOARD | {"options": {"segmnt": "retail"}}),
        ("/api/dashboard/chart/aov", DASHBOARD | {"options": {"segment": "vip"}}),
        ("/api/dashboard/kpis", DASHBOARD | {"thresholds": {"conversion": 0}}),
        ("/api/dashboard/kpis", DASHBOARD | {"thresholds": {"orders": 5}}),
        (
            "/api/statlab/distribution",
            {"filters": FULL, "metric": "m", "trim_pct": 0, "qq": "weibull"},
        ),
        (
            "/api/statlab/hypothesis",
            {"filters": FULL, "metric": "m", "group_by": "g", "continuous_method": "t"},
        ),
        (
            "/api/statlab/regression",
            {
                "filters": FULL,
                "outcome": "y",
                "predictors": ["x"],
                "controls": ["c"],
                "family": "ols",
                "control_roles": {"c": "during"},
            },
        ),
        (
            "/api/statlab/timeseries",
            {"filters": FULL, "metric": "m", "freq": "D", "statistic": "p99"},
        ),
        # Wave 6 pins: typed requests reject unknown fields and out-of-range parameters.
        ("/api/dashboard/kpis", DASHBOARD | {"comparison_mode": "yoy"}),
        ("/api/dashboard/chart/trend", DASHBOARD | {"options": {"metric": "unknown_metric"}}),
        ("/api/dashboard/chart/trend", DASHBOARD | {"options": {"split_by": "channel"}}),
        ("/api/dashboard/channel-economics", DASHBOARD | {"level": "region"}),
        ("/api/insights/explore", {"filters": FULL, "min_n": 2}),
        ("/api/insights/explore", {"filters": FULL, "max_findings": 101}),
        ("/api/insights/what-changed", {"filters": FULL, "limit": 11}),
        ("/api/insights/session-budget", {"alpha": 1.0, "tests": []}),
        (
            "/api/statlab/event-impact",
            {
                "filters": FULL,
                "metric": "checkout_latency_ms",
                "event_date": "2026-08-12",
                "segment_by": "device",
                "treated": "mobile",
                "control": "desktop",
                "pre_weeks": 1,
            },
        ),
        (
            "/api/statlab/event-impact",
            {
                "filters": FULL,
                "metric": "checkout_latency_ms",
                "event_date": "2026-08-12",
                "segment_by": "device",
                "treated": "mobile",
                "control": "desktop",
                "freq": "M",
            },
        ),
        ("/api/sql/query", {"dataset": "novacart", "sql": "SELECT 1", "limit": 0}),
        ("/api/sql/query", {"dataset": "novacart", "sql": "SELECT 1", "limit": 10001}),
        ("/api/sql/query", {"dataset": "novacart", "sql": ""}),
    ],
)
def test_invalid_request_returns_the_contract_error(url, body):
    response = client.post(url, json=body)
    assert response.status_code == 422
    assert s.ErrorResponse.model_validate(response.json()).error.code == "bad_filter"


def test_upload_without_a_file_is_upload_invalid():
    response = client.post("/api/datasets/upload")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "upload_invalid"


def test_unparseable_upload_is_upload_invalid():
    response = client.post(
        "/api/datasets/upload", content=b"x", headers={"Content-Type": "multipart/form-data"}
    )
    assert response.status_code == 400
    assert s.ErrorResponse.model_validate(response.json()).error.code == "upload_invalid"


def test_request_defaults():
    hypothesis = s.HypothesisRequest(filters=FULL, metric="converted", group_by="month")
    timeseries = s.TimeseriesRequest(filters=FULL, metric="m", freq="D")
    assert (hypothesis.alpha, timeseries.horizon) == (0.05, 30)


def test_every_sql_trace_has_one_param_per_placeholder():
    traces = sql_traces()
    assert traces
    for name, entry in traces:
        assert entry["sql"].count("?") == len(entry["params"]), (name, entry["label"])
        if "upload_" not in name:  # uploaded tables have no governed views
            assert "vw_" in entry["sql"], (name, entry["label"])


def test_blindspots_cover_every_kind_with_a_runnable_preset():
    blindspots = s.BlindspotsResponse.model_validate(load("dashboard-blindspots")).blindspots
    assert sorted(b.kind for b in blindspots) == sorted(s.BlindspotKind.__args__)
    assert len({b.id for b in blindspots}) == len(blindspots)
    for blindspot in blindspots:
        preset = blindspot.investigate
        PRESET_REQUESTS[preset.module].model_validate(
            {"filters": preset.filters.model_dump(mode="json"), **preset.params}
        )


# --- Fixture consistency --------------------------------------------------------------------


def trend_points() -> dict[str, dict[str, Any]]:
    return {p["period"]: p for p in load("dashboard-chart-trend")["data"]["points"]}


def test_totals_agree_across_fixtures():
    points = trend_points()
    counts = load("datasets")[0]["row_counts"]
    assert len(points) == 12
    assert counts["fact_sessions"] == sum(p["sessions"] for p in points.values())
    assert counts["fact_orders"] == sum(p["orders"] for p in points.values())
    assert counts["fact_sessions"] == pytest.approx(60_000, rel=0.05)
    assert counts["fact_orders"] == pytest.approx(7_500, rel=0.05)
    assert counts["dim_customers"] == pytest.approx(4_500, rel=0.05)

    channel = load("dashboard-chart-channel")["data"]
    quarters = load("dashboard-chart-aov")["data"]["quarters"]
    for key, months, quarter in (
        ("q2", ("2026-04", "2026-05", "2026-06"), quarters[0]),
        ("q3", ("2026-07", "2026-08", "2026-09"), quarters[1]),
    ):
        for field in ("sessions", "orders"):
            total = sum(points[m][field] for m in months)
            assert channel["overall"][key][field] == total
            assert sum(row[key][field] for row in channel["rows"]) == total
        assert quarter["orders"] == channel["overall"][key]["orders"]
        assert quarter["revenue"] == pytest.approx(
            sum(points[m]["revenue"] for m in months), abs=0.05
        )


def test_kpis_match_the_trend_fixture():
    points = trend_points()
    kpis = {k["id"]: k for k in load("dashboard-kpis")["kpis"]}
    assert set(kpis) == set(s.KpiId.__args__)
    for kpi_id, field in (
        ("sessions", "sessions"),
        ("conversion", "conversion_pct"),
        ("revenue", "revenue"),
        ("aov", "aov"),
    ):
        assert kpis[kpi_id]["value"] == pytest.approx(points["2026-11"][field], abs=0.01)
        assert kpis[kpi_id]["previous"] == pytest.approx(points["2026-10"][field], abs=0.01)
    for kpi in kpis.values():
        relative = 100 * (kpi["value"] / kpi["previous"] - 1)
        assert kpi["delta_pct"] == pytest.approx(relative, abs=0.01)
        # Wave 5 pin 2: one interval, on the change (no level interval on a census total).
        verdict = kpi["verdict"]
        assert verdict["ci_low"] <= verdict["estimate"] <= verdict["ci_high"]


# --- Planted traps (docs/contracts/DATA_SPEC.md) --------------------------------------------


def test_t1_phantom_crisis():
    october, november = (trend_points()[m] for m in ("2026-10", "2026-11"))
    n = np.array([october["sessions"], november["sessions"]])
    k = np.array([october["orders"], november["orders"]])
    rate = k / n
    pooled = k.sum() / n.sum()
    z = (rate[1] - rate[0]) / np.sqrt(pooled * (1 - pooled) * (1 / n).sum())
    p_value = 2 * stats.norm.sf(abs(z))
    drop = 1 - rate[1] / rate[0]

    assert 0.04 <= drop <= 0.08
    assert p_value == pytest.approx(0.31, abs=0.005)
    kpi = next(k for k in load("dashboard-kpis")["kpis"] if k["id"] == "conversion")
    assert kpi["unit"] == "pct"
    assert kpi["value"] == pytest.approx(100 * rate[1], abs=0.001)
    # Wave 5 pin 2: inconclusive, not "Noise"; clustering by customer can only raise the p.
    assert kpi["verdict"]["state"] == "inconclusive"
    assert kpi["verdict"]["p_value"] == pytest.approx(p_value, abs=5e-3)
    result = load("statlab-hypothesis")["result"]
    assert [g["successes"] for g in result["groups"]] == k.tolist()
    assert [g["n"] for g in result["groups"]] == n.tolist()
    assert result["z"] == pytest.approx(z, abs=1e-3)
    assert result["p_value"] == pytest.approx(p_value, abs=1e-4)


def test_t2_simpsons_paradox():
    chart = load("dashboard-chart-channel")
    rows = chart["data"]["rows"]
    n = {q: np.array([row[q]["sessions"] for row in rows]) for q in ("q2", "q3")}
    k = {q: np.array([row[q]["orders"] for row in rows]) for q in ("q2", "q3")}
    rate = {q: k[q] / n[q] for q in n}
    share = {q: n[q] / n[q].sum() for q in n}
    rate_effect = ((rate["q3"] - rate["q2"]) * (share["q2"] + share["q3"]) / 2).sum()
    mix_effect = ((share["q3"] - share["q2"]) * (rate["q2"] + rate["q3"]) / 2).sum()
    paid_social = [row["channel"] for row in rows].index("Paid Social")

    assert len(rows) == 6
    assert (rate["q3"] > rate["q2"]).all()
    assert k["q3"].sum() / n["q3"].sum() < k["q2"].sum() / n["q2"].sum()
    assert share["q3"][paid_social] - share["q2"][paid_social] >= 0.08
    spend = {q: sum(row[q]["spend"] for row in rows) for q in n}
    assert spend["q3"] > spend["q2"]
    assert mix_effect < 0 < rate_effect
    kitagawa = chart["lens_overlay"]["kitagawa"]
    assert kitagawa["rate_effect_pp"] == pytest.approx(100 * rate_effect, abs=1e-3)
    assert kitagawa["mix_effect_pp"] == pytest.approx(100 * mix_effect, abs=1e-3)


def test_t3_small_sample_mirage():
    chart = load("dashboard-chart-campaigns")
    rows = chart["data"]["rows"]
    overlay = chart["lens_overlay"]
    n = np.array([row["sessions"] for row in rows])
    k = np.array([row["orders"] for row in rows])
    top = int(np.argmax(k / n))
    pooled = k.sum() / n.sum()
    p_values = [stats.binomtest(int(a), int(b), pooled).pvalue for a, b in zip(k, n, strict=True)]
    prior = overlay["prior"]
    shrunk = (prior["alpha"] + k) / (prior["alpha"] + prior["beta"] + n)
    shrunk_rank = int((shrunk > shrunk[top]).sum()) + 1

    assert len(rows) == 18
    assert 14 <= n[top] <= 22
    assert 6 <= shrunk_rank <= 13
    assert (stats.false_discovery_control(p_values, method="bh") >= 0.05).all()
    by_id = {row["campaign_id"]: row for row in overlay["rows"]}
    assert by_id[rows[top]["campaign_id"]]["shrunk_rank"] == shrunk_rank
    assert by_id[rows[top]["campaign_id"]]["raw_rank"] == 1
    assert overlay["n_significant"] == 0
    assert not any(row["significant"] for row in overlay["rows"])
    assert overlay["pooled_rate_pct"] == pytest.approx(100 * pooled, abs=1e-3)
    q_values = stats.false_discovery_control(p_values, method="bh")
    for i, row in enumerate(rows):
        shown = by_id[row["campaign_id"]]
        interval = stats.binomtest(int(k[i]), int(n[i])).proportion_ci(method="wilson")
        assert shown["p_value"] == pytest.approx(p_values[i], rel=1e-3)
        assert shown["q_value"] == pytest.approx(q_values[i], rel=1e-3)
        assert shown["shrunk_pct"] == pytest.approx(100 * shrunk[i], abs=1e-3)
        assert shown["ci_low"] == pytest.approx(100 * interval.low, abs=1e-3)
        assert shown["ci_high"] == pytest.approx(100 * interval.high, abs=1e-3)


def test_t4_whale_skew():
    chart = load("dashboard-chart-aov")
    q2, q3 = (np.array(d["values"]) for d in chart["lens_overlay"]["distributions"])
    wholesale = chart["lens_overlay"]["wholesale_values"]

    assert 0.15 <= q3.mean() / q2.mean() - 1 <= 0.21
    assert -0.06 <= np.median(q3) / np.median(q2) - 1 <= -0.02
    assert len(wholesale) == 6
    assert set(wholesale) <= set(q3.tolist())
    assert stats.skew(q3) > 3
    for values, quarter in zip((q2, q3), chart["data"]["quarters"], strict=True):
        assert len(values) == quarter["orders"]
        assert values.sum() == pytest.approx(quarter["revenue"], abs=0.05)
        assert values.mean() == pytest.approx(quarter["mean_order_value"], abs=0.001)
        assert np.median(values) == pytest.approx(quarter["median_order_value"], abs=0.001)


def test_distribution_fixture_describes_the_q3_orders():
    q3 = np.array(load("dashboard-chart-aov")["lens_overlay"]["distributions"][1]["values"])
    payload = load("statlab-distribution")
    summary = payload["summary"]

    assert summary["n"] == len(q3)
    assert summary["mean"] == pytest.approx(q3.mean(), abs=0.001)
    assert summary["median"] == pytest.approx(np.median(q3), abs=0.001)
    assert summary["skew"] == pytest.approx(stats.skew(q3), abs=0.001)
    assert summary["kurtosis"] == pytest.approx(stats.kurtosis(q3), abs=0.001)
    assert summary["trimmed_mean"] == pytest.approx(stats.trim_mean(q3, 0.05), abs=0.001)
    assert [row["trim_pct"] for row in payload["sensitivity"]] == [0, 1, 2, 3, 4, 5]
    for row in payload["sensitivity"]:
        assert row["mean"] == pytest.approx(stats.trim_mean(q3, row["trim_pct"] / 100), abs=0.001)
    histogram = payload["histogram"]
    assert len(histogram["bin_edges"]) == len(histogram["counts"]) + 1
    assert sum(histogram["counts"]) == len(q3)
    low, high = np.percentile(q3, [25, 75])
    fence = high + 1.5 * (high - low)
    assert sorted(o["value"] for o in payload["outliers"]) == sorted(q3[q3 > fence].tolist())


def test_t5_confounded_promo():
    payload = load("statlab-regression")
    naive = next(c for c in payload["naive"] if c["term"] == "promo")
    adjusted = next(c for c in payload["adjusted"] if c["term"] == "promo")
    share = payload["charts"]["promo_share_pct_by_tier"]
    promo, no_promo = load("dashboard-chart-aov")["data"]["promo"]

    assert (promo["group"], no_promo["group"]) == ("SAVE20", "No promo")
    assert promo["mean_ltv"] > no_promo["mean_ltv"]
    assert naive["estimate"] > 0
    # The naive coefficient on a binary regressor is the difference in group means.
    assert naive["estimate"] == pytest.approx(
        promo["mean_net_margin"] - no_promo["mean_net_margin"], abs=0.01
    )
    assert adjusted["estimate"] < 0
    assert adjusted["p_value"] < 0.05
    assert adjusted["ci_high"] < 0
    assert all(entry["vif"] < 5 for entry in payload["vif"])
    assert share["VIP"] >= 3 * share["Standard"]
    assert payload["fit"]["n"] == load("datasets")[0]["row_counts"]["fact_orders"]


def test_t6_mobile_latency_changepoint():
    payload = load("statlab-timeseries")
    stl = payload["stl"]
    (changepoint,) = payload["changepoints"]
    when = date.fromisoformat(changepoint["date"])
    observed = np.array([row["observed"] for row in stl])
    index = [row["date"] for row in stl].index(changepoint["date"])
    shift = observed[index:].mean() - observed[:index].mean()
    deseasonalized = observed - np.array([row["seasonal"] for row in stl])
    residuals = np.array([row["resid"] for row in stl])

    assert len(stl) == 365
    assert (when.year, when.month) == (2026, 8)
    # DATA_SPEC words T6 as CUSUM on the STL residuals; the level shift itself is clearest on the
    # deseasonalized series. Both must land on the reported date.
    for series in (residuals, deseasonalized):
        cusum = np.cumsum(series - series.mean())
        assert abs(int(np.argmax(np.abs(cusum))) + 1 - index) <= 7
    assert changepoint["magnitude"] == pytest.approx(shift, abs=0.01)
    assert 0.15 <= shift / observed[:index].mean() <= 0.30
    assert changepoint["p_value"] < 0.05
    for row in stl:
        parts = row["trend"] + row["seasonal"] + row["resid"]
        assert parts == pytest.approx(row["observed"], abs=0.02)
    forecast = payload["forecast"]
    first = date.fromisoformat(stl[-1]["date"]) + timedelta(days=1)
    assert [row["date"] for row in forecast] == [
        (first + timedelta(days=i)).isoformat() for i in range(30)
    ]
    for row in forecast:
        assert row["lo95"] < row["lo80"] < row["mean"] < row["hi80"] < row["hi95"]


def test_blindspot_evidence_matches_the_other_fixtures():
    evidence = {b["kind"]: b["evidence"] for b in load("dashboard-blindspots")["blindspots"]}
    kitagawa = load("dashboard-chart-channel")["lens_overlay"]["kitagawa"]
    adjusted = next(c for c in load("statlab-regression")["adjusted"] if c["term"] == "promo")
    (changepoint,) = load("statlab-timeseries")["changepoints"]

    assert evidence["phantom_crisis"]["p_value"] == load("statlab-hypothesis")["result"]["p_value"]
    assert evidence["simpson"]["mix_effect_pp"] == kitagawa["mix_effect_pp"]
    assert evidence["whale_skew"]["skew"] == pytest.approx(
        load("statlab-distribution")["summary"]["skew"], abs=0.001
    )
    assert evidence["confounding"]["adjusted_effect_usd"] == adjusted["estimate"]
    assert evidence["changepoint"]["date"] == changepoint["date"]
    assert evidence["changepoint"]["shift_ms"] == changepoint["magnitude"]
    assert evidence["multiple_testing"]["significant_after_bh"] == 0

    hypothesis = load("statlab-hypothesis")["result"]
    assert evidence["phantom_crisis"]["z"] == pytest.approx(hypothesis["z"], abs=0.001)
    assert evidence["phantom_crisis"]["delta_pct"] == hypothesis["relative_lift_pct"]
    assert evidence["simpson"]["rate_effect_pp"] == kitagawa["rate_effect_pp"]
    channels = load("dashboard-chart-channel")["lens_overlay"]["channels"]
    social = next(c for c in channels if c["channel"] == "Paid Social")
    assert evidence["simpson"]["paid_social_share_change_pp"] == pytest.approx(
        social["q3_share_pct"] - social["q2_share_pct"], abs=0.001
    )

    campaigns = load("dashboard-chart-campaigns")
    top = campaigns["data"]["rows"][0]
    shown = next(
        r for r in campaigns["lens_overlay"]["rows"] if r["campaign_id"] == top["campaign_id"]
    )
    assert evidence["small_sample"] == {
        "campaign": top["campaign_name"],
        "n_sessions": top["sessions"],
        "raw_pct": top["conversion_pct"],
        "shrunk_pct": shown["shrunk_pct"],
        "shrunk_rank": shown["shrunk_rank"],
    }
    assert evidence["multiple_testing"]["min_q_value"] == pytest.approx(
        min(r["q_value"] for r in campaigns["lens_overlay"]["rows"]), rel=1e-3
    )

    q2, q3 = load("dashboard-chart-aov")["data"]["quarters"]
    for key, field in (
        ("mean_change_pct", "mean_order_value"),
        ("median_change_pct", "median_order_value"),
    ):
        assert evidence["whale_skew"][key] == pytest.approx(
            100 * (q3[field] / q2[field] - 1), abs=0.001
        )

    stl = load("statlab-timeseries")["stl"]
    before = [row["observed"] for row in stl if row["date"] < changepoint["date"]]
    assert evidence["changepoint"]["shift_pct"] == pytest.approx(
        100 * changepoint["magnitude"] / np.mean(before), abs=0.01
    )

    trend = load("dashboard-chart-trend")["lens_overlay"]["changepoints"]
    assert [c["date"] for c in trend] == [changepoint["date"]]


# --- Wave 5 pins (API.md "Wave 5 pins"; examples in frontend/src/mocks/w5/) ------------------

W5_DIR = MOCKS_DIR / "w5"
BRIDGE = "dashboard-chart-revenue_bridge"
W5_MODELS: dict[str, Any] = {name: ENDPOINTS[name][0] for name in ENDPOINTS} | {
    BRIDGE: s.ChartResponse
}
W5_REQUESTS: dict[str, type[BaseModel]] = {
    "dashboard-kpis": s.KpisRequest,
    "dashboard-chart-aov": s.ChartRequest,
    BRIDGE: s.ChartRequest,
    "statlab-hypothesis": s.HypothesisRequest,
    "statlab-regression": s.RegressionRequest,
    "statlab-timeseries": s.TimeseriesRequest,
    "statlab-distribution": s.DistributionRequest,
}
CHARTS_V1 = ("trend", "channel", "campaigns", "aov")
W5_EXAMPLES = sorted(p.stem for p in W5_DIR.glob("*.json") if p.stem != "requests")


def merge_patch(target: Any, patch: Any) -> Any:
    """JSON Merge Patch (RFC 7386), except that a null removes a key only where the fixture has
    one; anywhere else it is a null value. Objects merge, anything else replaces."""
    if not isinstance(patch, dict):
        return patch
    merged = dict(target) if isinstance(target, dict) else {}
    for key, value in patch.items():
        if value is None and key in merged:
            merged.pop(key)
        else:
            merged[key] = merge_patch(merged.get(key), value)
    return merged


def w5(name: str) -> Any:
    """The example response: the v1 fixture with its Wave 5 patch applied."""
    patch = json.loads((W5_DIR / f"{name}.json").read_text(encoding="utf-8"))
    return patch if name == BRIDGE else merge_patch(load(name), patch)


def verdicts(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        found = [payload] if {"state", "basis", "ci_level"} <= payload.keys() else []
        return found + [v for value in payload.values() for v in verdicts(value)]
    return [v for item in payload for v in verdicts(item)] if isinstance(payload, list) else []


def test_w5_examples_cover_the_pinned_fixtures_and_are_listed_in_api_md():
    assert set(W5_EXAMPLES) <= set(W5_MODELS)
    assert set(W5_EXAMPLES) >= set(W5_REQUESTS) | {"dashboard-blindspots"}
    section = API_MD.read_text(encoding="utf-8").split("## Wave 5 pins")[1]
    for name in [*W5_EXAMPLES, "requests"]:
        assert f"`w5/{name}.json`" in section, name


@pytest.mark.parametrize("name", W5_EXAMPLES)
def test_w5_example_parses_with_its_model(name):
    TypeAdapter(W5_MODELS[name]).validate_json(json.dumps(w5(name)), strict=True)


@pytest.mark.parametrize("name", W5_EXAMPLES)
def test_w5_example_changes_its_fixture(name):
    # A patch its lane has applied to the main fixture is left empty (Wave 5 pin 0).
    patch = json.loads((W5_DIR / f"{name}.json").read_text(encoding="utf-8"))
    if name != BRIDGE and patch != {}:
        assert w5(name) != load(name)


def test_w5_request_examples_parse():
    examples = json.loads((W5_DIR / "requests.json").read_text(encoding="utf-8"))
    assert set(examples) == set(W5_REQUESTS)
    for name, body in examples.items():
        W5_REQUESTS[name].model_validate_json(json.dumps(body), strict=True)


def test_every_example_verdict_follows_the_three_state_rule():
    found = [v for name in W5_EXAMPLES for v in verdicts(w5(name))]
    assert len(found) >= 8  # five KPIs, the bridge, the channel card, the hypothesis
    for payload in found:
        verdict = s.Verdict.model_validate(payload)
        assert verdict.ci_low is not None and verdict.ci_high is not None
        assert verdict.ci_low <= verdict.estimate <= verdict.ci_high
        excludes_zero = verdict.ci_low > 0 or verdict.ci_high < 0
        inside = verdict.threshold is not None and (
            -verdict.threshold < verdict.ci_low and verdict.ci_high < verdict.threshold
        )
        expected = (
            "no_meaningful_change"
            if inside
            else "clear_change"
            if excludes_zero
            else "inconclusive"
        )
        assert verdict.state == expected, payload
        if verdict.threshold is None:
            assert verdict.tost_p is None
            continue
        # API.md Wave 5 pin 1: the state reads the reported CI, so TOST runs at (1 - ci_level) / 2.
        z = stats.norm.ppf(0.5 + verdict.ci_level / 2)
        se = (verdict.ci_high - verdict.ci_low) / (2 * z)
        tost = max(
            stats.norm.sf((verdict.estimate + verdict.threshold) / se),
            stats.norm.cdf((verdict.estimate - verdict.threshold) / se),
        )
        assert verdict.tost_p == pytest.approx(tost, abs=5e-4), payload
        if abs(verdict.estimate) >= verdict.threshold:
            assert verdict.tost_p >= 0.5
        equivalent = verdict.tost_p < (1 - verdict.ci_level) / 2
        assert equivalent == (verdict.state == "no_meaningful_change"), payload


def test_kpi_example_compares_flows_per_day():
    kpis = {k["id"]: k for k in w5("dashboard-kpis")["kpis"]}
    days = {"previous": 31, "value": 30}  # Oct and Nov 2026
    assert kpis["net_margin"]["label"] == "Net profit"
    assert all("lens" not in k for k in kpis.values())
    for kpi_id in ("sessions", "revenue", "net_margin"):
        kpi = kpis[kpi_id]
        assert kpi["basis"] == kpi["verdict"]["basis"] == "per_day"
        assert kpi["per_day_value"] == pytest.approx(kpi["value"] / days["value"], abs=1e-3)
        previous = kpi["previous"] / days["previous"]
        assert kpi["per_day_previous"] == pytest.approx(previous, abs=1e-3)
        change = 100 * (kpi["per_day_value"] / kpi["per_day_previous"] - 1)
        assert kpi["verdict"]["estimate"] == pytest.approx(change, abs=1e-2)
    conversion = kpis["conversion"]["verdict"]
    assert (conversion["unit"], conversion["threshold"]) == ("pp", 0.5)
    assert conversion["estimate"] == pytest.approx(
        kpis["conversion"]["value"] - kpis["conversion"]["previous"], abs=1e-3
    )
    assert kpis["aov"]["verdict"]["unit"] == "usd"
    assert kpis["aov"]["median"] is not None and kpis["aov"]["segment_note"]


def test_revenue_bridge_example_adds_up():
    payload = w5(BRIDGE)
    data = s.RevenueBridgeData.model_validate(payload["data"])
    overlay = s.RevenueBridgeOverlay.model_validate(payload["lens_overlay"])
    assert [step.id for step in data.steps] == [
        "calendar_days",
        "traffic_per_day",
        "conversion",
        "aov",
    ]
    assert data.total_usd == pytest.approx(data.current_total - data.previous_total, abs=0.01)
    assert sum(step.log_change for step in data.steps) == pytest.approx(
        np.log(data.current_total / data.previous_total), abs=1e-5
    )
    assert sum(step.effect_usd for step in data.steps) == pytest.approx(data.total_usd, abs=0.01)
    log_mean = data.total_usd / np.log(data.current_total / data.previous_total)
    for step in data.steps:
        assert step.effect_usd == pytest.approx(log_mean * step.log_change, abs=0.02)
        assert step.log_change == pytest.approx(np.log(step.current / step.previous), abs=1e-5)
        assert step.effect_pct == pytest.approx(100 * np.expm1(step.log_change), abs=1e-3)
    by_id = {step.id: step for step in overlay.steps}
    assert by_id["calendar_days"].ci_low_usd is None  # the calendar is exact
    for step in data.steps[1:]:
        interval = by_id[step.id]
        assert interval.ci_low_usd <= step.effect_usd <= interval.ci_high_usd


def test_lens_card_examples_carry_the_pinned_additions():
    channel = w5("dashboard-chart-channel")
    additions = s.ChannelLensAdditions.model_validate(channel["lens_overlay"])
    rows = channel["data"]["rows"]
    assert additions.channels_up == sum(row.change_pp > 0 for row in additions.channels)
    assert additions.sign_test_p == pytest.approx(
        stats.binomtest(additions.channels_up, len(rows)).pvalue, abs=1e-4
    )
    for row, lens in zip(rows, additions.channels, strict=True):
        rates = [row[q]["orders"] / row[q]["sessions"] for q in ("q2", "q3")]
        assert lens.change_pp == pytest.approx(100 * (rates[1] - rates[0]), abs=1e-3)

    campaigns = s.CampaignsLensAdditions.model_validate(
        w5("dashboard-chart-campaigns")["lens_overlay"]
    )
    assert len(campaigns.rows) == 18
    for row in campaigns.rows:
        assert row.cred_low_pct <= row.adjusted_pct <= row.cred_high_pct
        assert 1 <= row.rank_low <= row.rank_high <= 18

    trend = s.TrendLensAdditions.model_validate(w5("dashboard-chart-trend")["lens_overlay"])
    assert [c.kind for c in trend.changepoints] == ["related_event"]


def test_every_dashboard_card_example_prints_its_comparison_window():
    for name in ("dashboard-kpis", BRIDGE, *(f"dashboard-chart-{c}" for c in CHARTS_V1)):
        assert w5(name)["comparison_window"], name


def test_every_example_insight_carries_an_evidence_level():
    for spot in w5("dashboard-blindspots")["blindspots"]:
        assert spot["evidence_level"] in s.EvidenceLevel.__args__
    for check in w5("datasets-upload_7f3a9c-overview")["checks"]:
        assert check["evidence_level"] in s.EvidenceLevel.__args__
    for name in ("statlab-hypothesis", "statlab-regression", "statlab-timeseries"):
        assert w5(name)["interpretation"]["evidence_level"] in s.EvidenceLevel.__args__
    assert w5("statlab-distribution")["interpretation"]["evidence_level"] == "descriptive"


def test_hypothesis_example_drops_observed_power():
    payload = w5("statlab-hypothesis")
    assert "power" not in payload["result"]
    assert "power" not in payload["interpretation"]["details"]["statistics"]
    assert payload["design"] == "before_after"  # months are not randomized arms
    assert 0 < payload["power_at_target"]["power"] < 0.8
    impact = payload["dollar_impact"]
    assert impact["ci_low"] <= impact["per_month"] <= impact["ci_high"]


def test_distribution_example_describes_the_q3_orders():
    q3 = np.sort(load("dashboard-chart-aov")["lens_overlay"]["distributions"][1]["values"])
    payload = w5("statlab-distribution")
    top_1pct = q3[-int(np.ceil(0.01 * q3.size)) :]
    assert payload["concentration"]["top_1_pct_share"] == pytest.approx(
        100 * top_1pct.sum() / q3.sum(), abs=1e-3
    )
    lorenz = payload["lorenz"]
    assert (lorenz[0]["value_pct"], lorenz[-1]["value_pct"]) == (0.0, 100.0)
    assert all(a["value_pct"] <= b["value_pct"] for a, b in itertools.pairwise(lorenz))
    first = payload["tail_sensitivity"][0]
    assert (first["n_removed"], first["mean"]) == (0, pytest.approx(q3.mean(), abs=1e-3))


def test_w5_example_sql_traces_bind_their_placeholders():
    for name in W5_EXAMPLES:
        payload = w5(name)
        for entry in payload.get("sql", []) if isinstance(payload, dict) else []:
            assert entry["sql"].count("?") == len(entry["params"]), (name, entry["label"])


def test_revenue_bridge_answers_with_the_pinned_models(api_client):
    # L-KPI serves real numbers (Wave 5 pin 3); test_api_kpis.py checks them.
    response = api_client.post("/api/dashboard/chart/revenue_bridge", json=DASHBOARD)
    assert response.status_code == 200, response.text
    body = s.ChartResponse.model_validate(response.json())
    TypeAdapter(s.RevenueBridgeData).validate_python(response.json()["data"], strict=True)
    TypeAdapter(s.RevenueBridgeOverlay).validate_python(
        response.json()["lens_overlay"], strict=True
    )
    assert isinstance(body.data, s.RevenueBridgeData) and body.data.steps
    # The request's options reach the builder (Wave 5 pins 3 and 8).
    options = DASHBOARD | {"options": {"target": "net_profit"}}
    response = api_client.post("/api/dashboard/chart/revenue_bridge", json=options)
    assert response.json()["data"]["target"] == "net_profit"


# --- Wave 6 pins (API.md "Wave 6 pins") -----------------------------------------------------

W6_STUB_ENDPOINTS = (
    "dashboard-channel-economics",
    "insights-explore",
    "insights-what-changed",
    "insights-root-cause",
    "insights-session-budget",
    "statlab-event-impact",
    "sql-schema-novacart",
    "sql-schema-upload_7f3a9c",
    "sql-query",
)


@pytest.mark.parametrize("name", W6_STUB_ENDPOINTS)
def test_w6_stub_routes_serve_their_fixtures(name):
    response = call(name)
    assert response.status_code == 200, response.text
    assert response.json() == load(name)


def test_w6_sql_export_stub_and_error_routes():
    response = client.post(
        "/api/sql/export",
        json={"dataset": "novacart", "sql": "SELECT * FROM vw_monthly_kpis"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment;" in response.headers["content-disposition"]
    assert int(response.headers["x-statlens-row-count"]) == load("sql-query")["row_count"]
    assert response.headers["x-statlens-truncated"] == "false"

    missing = client.get("/api/sql/schema/does_not_exist")
    assert missing.status_code == 404
    assert s.ErrorResponse.model_validate(missing.json()).error.code == "dataset_not_found"

    same_arm = client.post(
        "/api/statlab/event-impact",
        json={
            "filters": FULL,
            "metric": "checkout_latency_ms",
            "event_date": "2026-08-12",
            "segment_by": "device",
            "treated": "mobile",
            "control": "mobile",
        },
    )
    assert same_arm.status_code == 400
    assert s.ErrorResponse.model_validate(same_arm.json()).error.code == "bad_filter"


def test_w6_additive_fields_round_trip():
    kpi_req = s.KpisRequest.model_validate(
        {
            "filters": FULL,
            "lens": "statistical",
            "comparison_mode": "custom",
            "comparison_window": {
                "current_from": "2026-08-12",
                "current_to": "2026-11-30",
                "previous_from": "2026-04-23",
                "previous_to": "2026-08-11",
            },
            "include_sparklines": True,
        }
    )
    assert kpi_req.include_sparklines is True

    kpi_sample = load("dashboard-kpis")["kpis"][0] | {
        "sparkline": [
            {"period": "2026-10", "value": 4620.0},
            {"period": "2026-11", "value": 4480.0},
        ]
    }
    assert len(s.Kpi.model_validate(kpi_sample).sparkline or []) == 2

    chart_req = s.ChartRequest.model_validate(
        {
            "filters": FULL,
            "lens": "statistical",
            "options": {"metric": "revenue", "split_by": "device", "comparison_mode": "qoq"},
        }
    )
    assert chart_req.options is not None and chart_req.options.split_by == "device"

    trend_add = s.TrendDataAdditions.model_validate(
        {
            "small_multiples": [
                {"group": "mobile", "points": [{"period": "2026-11", "revenue": 1.0}]}
            ]
        }
    )
    assert trend_add.small_multiples is not None and len(trend_add.small_multiples) == 1

    # Wave 5 carry-over closed: Mann-Whitney rank basis validates on Verdict.
    rank_verdict = s.Verdict.model_validate(
        {
            "state": "inconclusive",
            "estimate": -0.045,
            "ci_low": -0.11,
            "ci_high": 0.02,
            "ci_level": 0.95,
            "unit": "units",
            "threshold": None,
            "p_value": 0.18,
            "tost_p": None,
            "method": "Mann-Whitney U (rank-biserial r)",
            "basis": "rank",
        }
    )
    assert rank_verdict.basis == "rank"

    # Optional event_impact options on StatLabOptionsResponse.
    opts_payload = load("statlab-options-novacart") | {
        "event_impact": {
            "metrics": [
                {
                    "name": "checkout_latency_ms",
                    "label": "Checkout latency (ms)",
                    "kind": "continuous",
                    "grain": "session",
                }
            ],
            "segment_by": [
                {"name": "device", "grains": ["session"], "values": ["mobile", "desktop", "tablet"]}
            ],
            "date_min": "2025-12-01",
            "date_max": "2026-11-30",
            "default_preset": {
                "module": "event_impact",
                "params": {
                    "metric": "checkout_latency_ms",
                    "event_date": "2026-08-12",
                    "segment_by": "device",
                    "treated": "mobile",
                    "control": "desktop",
                },
                "filters": FULL,
            },
        }
    }
    parsed_opts = s.StatLabOptionsResponse.model_validate(opts_payload)
    assert parsed_opts.event_impact is not None
    assert parsed_opts.event_impact.default_preset is not None
    assert parsed_opts.event_impact.default_preset.module == "event_impact"

    # CCR #18: clustered two-proportion t-variant is registered.
    assert "two_proportion_t_clustered" in s.HypothesisTestName.__args__

    # B4: SessionTestRecord supports multi-test scan metadata.
    scan_rec = s.SessionTestRecord.model_validate(
        {
            "id": "scan-1",
            "ran_at": "2026-12-08T17:00:00Z",
            "source": "explore",
            "label": "Explore scan",
            "metric": "converted",
            "p_value": 0.001,
            "verdict_state": "clear_change",
            "sql": [{"label": "scan", "sql": "SELECT 1", "params": []}],
            "family_size": 18,
            "scan_id": "explore-001",
            "scan_p_values": [0.001, 0.25],
        }
    )
    assert scan_rec.family_size == 18

    # S6: ExploreRequest accepts comparison_mode / comparison_window.
    exp_req = s.ExploreRequest.model_validate({"filters": FULL, "comparison_mode": "qoq"})
    assert exp_req.comparison_mode == "qoq"


def test_w6_channel_economics_fixture_arithmetic():
    payload = s.ChannelEconomicsResponse.model_validate(load("dashboard-channel-economics"))
    assert payload.level == "channel"
    assert payload.evidence_level == "descriptive"
    assert len(payload.rows) == 6
    assert payload.overall.paid_only_ratios is True
    for row in payload.rows:
        assert row.margin_per_session == pytest.approx(row.net_margin / row.sessions, abs=0.01)
        if row.spend and row.spend > 0:
            assert row.cost_per_order == pytest.approx(row.spend / row.orders, abs=0.01)
            assert row.roas == pytest.approx(row.revenue / row.spend, abs=0.01)
            assert row.ci is not None
            assert row.ci.cost_per_order_ci is not None
            assert row.ci.cost_per_order_ci[0] <= row.cost_per_order <= row.ci.cost_per_order_ci[1]
            assert row.ci.roas_ci is not None
            assert row.ci.roas_ci[0] <= row.roas <= row.ci.roas_ci[1]
        else:
            assert row.cost_per_order is None and row.roas is None
    assert payload.overall.sessions == sum(r.sessions for r in payload.rows)
    assert payload.overall.orders == sum(r.orders for r in payload.rows)
    assert payload.overall.revenue == pytest.approx(sum(r.revenue for r in payload.rows), abs=0.05)
    # S8: overall CPO and ROAS cover paid channels (spend > 0) only.
    paid = [r for r in payload.rows if r.spend and r.spend > 0]
    paid_spend = sum(r.spend for r in paid if r.spend is not None)
    paid_orders = sum(r.orders for r in paid)
    paid_revenue = sum(r.revenue for r in paid)
    assert payload.overall.cost_per_order == pytest.approx(paid_spend / paid_orders, abs=0.01)
    assert payload.overall.roas == pytest.approx(paid_revenue / paid_spend, abs=0.01)


def test_w6_event_impact_fixture_matches_novacart_t6():
    payload = s.EventImpactResponse.model_validate(load("statlab-event-impact"))
    assert payload.event_date == date(2026, 8, 12)
    assert (payload.segment_by, payload.treated, payload.control) == (
        "device",
        "mobile",
        "desktop",
    )
    assert payload.cluster_unit == "week"
    assert payload.interpretation.evidence_level == "quasi_experimental"
    assert payload.pre_trend.passed is True
    assert payload.pre_trend.test == "slope_t"
    assert payload.pre_trend.slope is not None and payload.pre_trend.slope_se is not None
    assert payload.pre_trend.joint_p_value is not None and payload.pre_trend.joint_p_value > 0.05
    expected_att = payload.group_means.treated_diff - payload.group_means.control_diff
    assert payload.att == pytest.approx(expected_att, abs=0.05)
    assert payload.ci_low == pytest.approx(165.17, abs=0.02)
    assert payload.ci_high == pytest.approx(178.09, abs=0.02)
    # N4: analytic p-value is never rounded to 0.0.
    assert (
        payload.p_value > 0.0
        and payload.verdict.p_value is not None
        and payload.verdict.p_value > 0.0
    )
    assert payload.verdict.state == "clear_change"
    refs = [pt for pt in payload.event_study if pt.is_reference]
    assert len(refs) == 1 and refs[0].rel_period == -1 and refs[0].estimate == 0.0
    assert len(payload.event_study) == len(payload.parallel_trends) == 16
    assumption_names = {a.name for a in payload.interpretation.details.assumptions}
    assert "No serial correlation across relative weeks" in assumption_names


def test_w6_insights_fixtures_follow_fdr_kitagawa_and_verdict_rules():
    explore = s.ExploreResponse.model_validate(load("insights-explore"))
    assert explore.fdr_method == "bh"
    assert explore.n_tests >= len(explore.findings)
    # S7: exact BH-FDR count (Q3 wholesale AOV q=0.072 is not significant at 0.05).
    assert explore.n_significant == 3
    assert sum(1 for f in explore.findings if f.significant_after_fdr) == 3
    assert {f.family for f in explore.findings} == set(s.ExploreFamily.__args__)
    small_cells = [f for f in explore.findings if f.small_cell]
    assert small_cells and all(f.adjusted_estimate is not None for f in small_cells)
    for finding in explore.findings:
        assert finding.sql, finding.id
        for entry in finding.sql:
            assert entry.sql.count("?") == len(entry.params)
            assert "vw_" in entry.sql
        PRESET_REQUESTS[finding.investigate.module].model_validate(
            {
                "filters": finding.investigate.filters.model_dump(mode="json"),
                **finding.investigate.params,
            }
        )

    brief = s.WhatChangedResponse.model_validate(load("insights-what-changed"))
    assert brief.comparison_window == "Nov 2026 vs Oct 2026"
    assert [f.rank for f in brief.findings] == [1, 2, 3]
    for item in brief.findings:
        assert item.sql
        # S6: every finding in the MoM brief strictly reflects the Oct/Nov 2026 window.
        assert "Nov" in item.title and "Oct" in item.title
        PRESET_REQUESTS[item.investigate.module].model_validate(
            {"filters": item.investigate.filters.model_dump(mode="json"), **item.investigate.params}
        )

    rc = s.RootCauseResponse.model_validate(load("insights-root-cause"))
    by_dim = {d.dimension: d for d in rc.dimensions}
    assert by_dim["channel"].simpson_detected is True
    for dim in rc.dimensions:
        assert dim.rate_effect + dim.mix_effect == pytest.approx(dim.total_change, abs=1e-3)
        assert sum(d.rate_effect for d in dim.drivers) == pytest.approx(dim.rate_effect, abs=1e-3)
        assert sum(d.mix_effect for d in dim.drivers) == pytest.approx(dim.mix_effect, abs=1e-3)
        assert dim.sign_test_p == pytest.approx(
            stats.binomtest(dim.segments_up, dim.segments_total).pvalue, abs=1e-4
        )

    budget = s.SessionBudgetResponse.model_validate(load("insights-session-budget"))
    ps = [e.p_value for e in budget.entries if e.p_value is not None]
    qs = stats.false_discovery_control(ps, method="bh")
    for entry, expected_q in zip(budget.entries, qs, strict=True):
        assert entry.q_value == pytest.approx(float(expected_q), abs=1e-4)
        assert entry.raw_significant == (entry.p_value < budget.alpha)
        assert entry.fdr_significant == (entry.q_value < budget.alpha)
        assert entry.flipped_by_fdr == (entry.raw_significant and not entry.fdr_significant)
    assert budget.n_tests == len(budget.entries) == 7
    assert budget.n_raw_significant > budget.n_fdr_significant
    assert budget.warning is not None
    assert len(budget.sql) == sum(len(e.sql) for e in budget.entries)


def test_w6_sql_schema_fixtures_put_views_first():
    nova = s.SqlSchemaResponse.model_validate(load("sql-schema-novacart"))
    kinds = [obj.kind for obj in nova.objects]
    first_table = kinds.index("table")
    assert all(k == "view" for k in kinds[:first_table])
    assert all(k == "table" for k in kinds[first_table:])
    assert sum(1 for k in kinds if k == "view") == 9
    assert sum(1 for k in kinds if k == "table") == 5
    assert nova.total_rows == sum(o.row_count for o in nova.objects if o.kind == "table")

    upload = s.SqlSchemaResponse.model_validate(load("sql-schema-upload_7f3a9c"))
    assert upload.source == "upload"
    assert upload.objects[0].name == "marketing_leads"
    assert upload.objects[0].row_count == load("datasets-upload_7f3a9c-overview")["n_rows"]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "SELECT channel, SUM(sessions) FROM vw_channel_funnel GROUP BY channel",
        "WITH m AS (SELECT * FROM vw_monthly_kpis) SELECT * FROM m WHERE sessions > ?",
        "DESCRIBE vw_sessions",
        "SHOW TABLES",
        "EXPLAIN SELECT * FROM vw_monthly_kpis",
        "EXPLAIN ANALYZE SELECT * FROM vw_monthly_kpis",
        "EXPLAIN (FORMAT JSON) SELECT 1",
        "EXPLAIN WITH a AS (SELECT 1 AS x) SELECT * FROM a",
        "SELECT * FROM pragma_table_info('vw_sessions')",
        "SELECT * FROM range(10)",
        "SELECT * FROM generate_series(1, 5)",
        "SELECT * FROM unnest(['a', 'b'])",
        "-- leading comment\nSELECT /* inline */ 'http://example.com' AS url, 'read_csv' AS label",
        "SELECT '?' AS q",
        "SELECT query, \"glob\" FROM my_uploaded_table WHERE query = 'abc'",
        "SELECT * FROM vw_sessions WHERE date BETWEEN ? AND ?;",
    ],
)
def test_sql_guard_allows_read_only_statements(sql):
    assert validate_sql(sql) == sql.strip()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; SELECT 2",
        "SELECT 1; DROP TABLE fact_sessions",
        "INSERT INTO dim_customers VALUES (9999, DATE '2026-01-01', 'West', 'VIP', FALSE)",
        "UPDATE dim_customers SET tier = 'VIP'",
        "DELETE FROM fact_orders",
        "CREATE TABLE evil (x INT)",
        "DROP VIEW vw_monthly_kpis",
        "ALTER TABLE dim_customers ADD COLUMN x INT",
        "COPY (SELECT 1) TO 'out.csv'",
        "ATTACH 'other.duckdb' AS other",
        "DETACH memory",
        "INSTALL httpfs",
        "LOAD httpfs",
        "SET threads = 1",
        "CALL duckdb_settings()",
        # S10: NO PRAGMA statements (DESCRIBE and pragma_table_info() cover metadata).
        "PRAGMA table_info(vw_sessions)",
        "PRAGMA table_info('dim_customers')",
        "PRAGMA database_list",
        "PRAGMA version",
        "PRAGMA memory_limit = '1GB'",
        "PRAGMA table_info('/etc/passwd')",
        # N1: unknown StatementType ValueError -> sql_forbidden.
        "UPDATE EXTENSIONS",
        "EXPLAIN COPY (SELECT 1) TO 'out.csv'",
        "EXPLAIN INSERT INTO dim_customers VALUES (1, DATE '2026-01-01', 'West', 'VIP', FALSE)",
        "EXPLAIN ANALYZE DELETE FROM fact_orders",
        "EXPLAIN PRAGMA table_info(vw_sessions)",
        "SHOW DATABASES",
        "SHOW ALL TABLES",
        # B1: quoted-identifier & string-literal replacement scans.
        'SELECT * FROM "C:/x/secret.csv"',
        'SELECT * FROM orders JOIN "secret.csv" ON true',
        'SELECT * FROM orders, "secret.csv"',
        'DESCRIBE "secret.csv"',
        'SHOW "secret.csv"',
        "SELECT * FROM 'secret.csv'",
        "FROM 'secret.csv'",
        "DESCRIBE 'secret.csv'",
        "SHOW 'secret.csv'",
        "SUMMARIZE 'secret.csv'",
        "TABLE 'secret.csv'",
        # B2: nested subquery / comma-join replacement scans.
        "SELECT * FROM (SELECT * FROM orders), 'secret.csv'",
        "SELECT * FROM (SELECT 1) s, 'secret.csv'",
        "SELECT * FROM (FROM orders) t, 'secret.csv'",
        "SELECT * FROM orders JOIN (SELECT * FROM orders) s ON true, 'secret.csv'",
        "SELECT * FROM range(3) r(x), 'secret.csv'",
        "SELECT * FROM vw_sessions JOIN 'https://evil.example/x.parquet' ON 1=1",
        "SELECT * FROM vw_sessions, 'secret.csv'",
        # External / file / HTTP / extension / catalog table & scalar functions.
        "SELECT * FROM read_csv('secret.csv')",
        "SELECT * FROM read_csv_auto('secret.csv')",
        "SELECT * FROM /* bypass */ READ_CSV('a.csv')",
        "SELECT * FROM read_parquet('https://evil.example/data.parquet')",
        "SELECT * FROM parquet_scan('a.parquet')",
        "SELECT * FROM parquet_kv_metadata('a.parquet')",
        "SELECT * FROM parquet_bloom_probe('a.parquet', 'c', 1)",
        "SELECT * FROM read_json('a.json')",
        "SELECT * FROM read_json_objects_auto('a.json')",
        "SELECT * FROM read_ndjson_auto('a.ndjson')",
        "SELECT * FROM read_text('/etc/passwd')",
        "SELECT * FROM read_blob('/etc/passwd')",
        "SELECT * FROM sniff_csv('a.csv')",
        "SELECT * FROM glob('*')",
        "SELECT * FROM iceberg_metadata('x')",
        "SELECT * FROM postgres_query('x', 'y')",
        "SELECT * FROM mysql_query('x', 'y')",
        "SELECT * FROM sqlite_query('x', 'y')",
        "SELECT * FROM st_read('x')",
        "SELECT * FROM load_aws_credentials()",
        "SELECT * FROM sql_auto_complete('SEL')",
        "SELECT * FROM duckdb_secrets()",
        "SELECT * FROM duckdb_databases()",
        "SELECT * FROM duckdb_extensions()",
        "SELECT * FROM duckdb_settings()",
        "SELECT * FROM duckdb_functions()",
        "SELECT * FROM pragma_database_list()",
        "SELECT * FROM pragma_database_size()",
        "SELECT * FROM sqlite_scan('a.db', 't')",
        "SELECT * FROM postgres_scan('dbname=x', 'public', 't')",
        "SELECT * FROM query('SELECT 1')",
        "SELECT * FROM query_table('vw_sessions')",
        "SELECT current_setting('threads')",
        "SELECT getenv('PATH')",
        "SELECT \"getenv\"('HOME')",
    ],
)
def test_sql_guard_rejects_forbidden_constructs(sql):
    with pytest.raises(SqlGuardError) as exc:
        validate_sql(sql)
    assert exc.value.code == "sql_forbidden"


def test_sql_guard_catalog_allow_list_and_placeholder_counting():
    catalog = {"vw_sessions", "dim_customers"}
    assert validate_sql("SELECT * FROM vw_sessions", allowed_tables=catalog)
    assert (
        validate_sql(
            "WITH c AS (SELECT * FROM dim_customers) SELECT * FROM c",
            allowed_tables=catalog,
        )
        == "WITH c AS (SELECT * FROM dim_customers) SELECT * FROM c"
    )
    with pytest.raises(SqlGuardError) as exc:
        validate_sql("SELECT * FROM not_in_catalog", allowed_tables=catalog)
    assert exc.value.code == "sql_forbidden"

    # N2: `?` inside strings and comments are not placeholders.
    assert count_placeholders("SELECT '?' AS q") == 0
    assert count_placeholders("SELECT '?' AS q FROM t WHERE a = ? -- ?\n/* ? */ AND b = ?") == 2


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "   \n\t  ",
        "-- only a comment\n/* and a block comment */",
        "SELECT FROM WHERE",
    ],
)
def test_sql_guard_rejects_empty_and_syntax_errors(sql):
    with pytest.raises(SqlGuardError) as exc:
        validate_sql(sql)
    assert exc.value.code == "sql_syntax_error"


def test_sql_query_and_export_endpoints_enforce_sql_guard():
    for path in ("/api/sql/query", "/api/sql/export"):
        forbidden = client.post(
            path, json={"dataset": "novacart", "sql": "SELECT * FROM read_csv('a.csv')"}
        )
        assert forbidden.status_code == 400
        assert s.ErrorResponse.model_validate(forbidden.json()).error.code == "sql_forbidden"

        syntax = client.post(path, json={"dataset": "novacart", "sql": "SELECT FROM WHERE"})
        assert syntax.status_code == 400
        err = s.ErrorResponse.model_validate(syntax.json()).error
        assert err.code == "sql_syntax_error"
        assert err.line == 1 and err.column is not None

        bad_params = client.post(
            path,
            json={
                "dataset": "novacart",
                "sql": "SELECT * FROM vw_monthly_kpis WHERE sessions > ?",
                "params": [],
            },
        )
        assert bad_params.status_code == 400
        assert s.ErrorResponse.model_validate(bad_params.json()).error.code == "bad_filter"

        # N2: literal '?' in string does not require a bound param.
        literal_q = client.post(
            path, json={"dataset": "novacart", "sql": "SELECT '?' AS q", "params": []}
        )
        assert literal_q.status_code == 200, literal_q.text


def test_hardened_read_only_connection_blocks_mutation_extensions_and_file_reads(
    monkeypatch, tmp_path
):
    # B5: verify READ_ONLY_CONFIG hardens both built-in and uploaded read-only connections.
    monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path))
    csv_file = tmp_path / "sample.csv"
    csv_file.write_text("id,val\n1,10\n2,20\n", encoding="utf-8")
    load_csv(csv_file, "sample", dataset="upload_abc123")

    ro1 = get_conn("upload_abc123", read_only=True)
    ro2 = get_conn("upload_abc123", read_only=True)
    try:
        assert ro1.execute("SELECT COUNT(*) FROM sample").fetchone() == (2,)
        assert ro2.execute("SELECT SUM(val) FROM sample").fetchone() == (30,)
        for blocked_sql in (
            "SET memory_limit = '2GB'",
            "SET threads = 4",
            "INSTALL httpfs",
            "LOAD httpfs",
            f"SELECT * FROM read_csv('{csv_file.as_posix()}')",
            f"SELECT * FROM '{csv_file.as_posix()}'",
            "SELECT * FROM sql_auto_complete('SEL')",
        ):
            with pytest.raises(duckdb.Error):
                ro1.execute(blocked_sql).fetchall()
    finally:
        ro2.close()
        ro1.close()


def test_comparison_window_resolver():
    # S9: shared mom / qoq / custom window resolver and error contract.
    d_min, d_max = date(2025, 12, 1), date(2026, 11, 30)

    mom = resolve_comparison_window("mom", None, d_min, d_max)
    assert (mom.previous_from, mom.previous_to) == (date(2026, 10, 1), date(2026, 10, 31))
    assert (mom.current_from, mom.current_to) == (date(2026, 11, 1), date(2026, 11, 30))
    assert mom.label == "Nov 2026 vs Oct 2026"
    assert mom.per_day_label == "Nov 2026 vs Oct 2026 · per day"

    qoq = resolve_comparison_window("qoq", None, d_min, d_max)
    assert (qoq.previous_from, qoq.previous_to) == (date(2026, 4, 1), date(2026, 6, 30))
    assert (qoq.current_from, qoq.current_to) == (date(2026, 7, 1), date(2026, 9, 30))
    assert qoq.label == "2026-Q3 vs 2026-Q2"

    custom_spec = s.ComparisonWindowSpec(
        current_from=date(2026, 8, 12),
        current_to=date(2026, 11, 30),
        previous_from=date(2026, 4, 23),
        previous_to=date(2026, 8, 11),
    )
    custom = resolve_comparison_window("custom", custom_spec, d_min, d_max)
    assert custom.label == "Aug 12 – Nov 30, 2026 vs Apr 23 – Aug 11, 2026"

    with pytest.raises(ValueError):
        resolve_comparison_window("custom", None, d_min, d_max)
    with pytest.raises(ValueError):
        resolve_comparison_window("mom", custom_spec, d_min, d_max)
    with pytest.raises(ValueError):
        resolve_comparison_window(
            "custom",
            s.ComparisonWindowSpec(
                current_from=date(2026, 11, 30),
                current_to=date(2026, 11, 1),
                previous_from=date(2026, 10, 1),
                previous_to=date(2026, 10, 31),
            ),
            d_min,
            d_max,
        )
    with pytest.raises(InsufficientDataError):
        resolve_comparison_window("mom", None, date(2026, 11, 1), date(2026, 11, 30))
    with pytest.raises(InsufficientDataError):
        resolve_comparison_window("qoq", None, date(2026, 7, 1), date(2026, 11, 30))
