"""Contract tests: fixtures parse with their models, stub routes serve them, trap numbers hold."""

import itertools
import json
import re
from datetime import date, timedelta
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, TypeAdapter, ValidationError
from scipy import stats

from app import schemas as s
from app.main import MOCKS_DIR, app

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
}
PRESET_REQUESTS: dict[str, type[BaseModel]] = {
    "hypothesis": s.HypothesisRequest,
    "regression": s.RegressionRequest,
    "timeseries": s.TimeseriesRequest,
    "distribution": s.DistributionRequest,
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
        ("POST", "/api/statlab/hypothesis"),
        ("POST", "/api/statlab/regression"),
        ("POST", "/api/statlab/timeseries"),
        ("POST", "/api/statlab/distribution"),
        ("POST", "/api/datasets/{dataset_id}/overview"),
        ("GET", "/api/statlab/options/{dataset}"),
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
    ("model", "field"), [("HypothesisRequest", "alpha"), ("TimeseriesRequest", "horizon")]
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
