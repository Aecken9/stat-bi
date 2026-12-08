"""Stat Lab options and the four modules on uploaded tables, checked against independent numbers."""

import datetime as dt
import json

import numpy as np
import pytest
import statsmodels.api as sm
from scipy import stats
from test_api_endpoints import assert_shape

from app.db.database import db_session
from app.main import MOCKS_DIR
from app.services import SEED

START = dt.date(2026, 1, 1)  # a Thursday
N = 400  # four rows a day for 100 days
STEP = START + dt.timedelta(days=60)  # 2026-03-02


def table() -> dict[str, list]:
    rng = np.random.default_rng(SEED)
    noise, x = rng.normal(0, 1, N), np.round(rng.uniform(0, 10, N), 4)
    segment = [["a", "b", "c", "d"][i % 4] for i in range(N)]
    return {
        "order_id": [f"o{i:04d}" for i in range(N)],
        "day": [START + dt.timedelta(days=i // 4) for i in range(N)],
        "level": np.round(np.where(np.arange(N) < 240, 10, 20) + noise, 4).tolist(),
        "won": [int((i // 4) % 10 < (6 if segment[i] == "d" else 2)) for i in range(N)],
        "x": x.tolist(),
        "y": np.round(
            3 + 2 * x + 5 * np.array([s == "b" for s in segment]) + rng.normal(0, 1, N), 4
        ).tolist(),
        "segment": segment,
        "constant": ["only"] * N,
        "note": [f"free text {i % 90}" for i in range(N)],
    }


TABLE = table()


def to_csv(columns: dict[str, list]) -> str:
    rows = zip(*columns.values(), strict=True)
    return "\n".join([",".join(columns), *(",".join(map(str, row)) for row in rows)]) + "\n"


def column(name: str, keep=None) -> np.ndarray:
    values = np.array(TABLE[name])
    return values if keep is None else values[keep]


@pytest.fixture(scope="module")
def dataset(shared_csv_api):
    return shared_csv_api.upload(to_csv(TABLE), "orders.csv")["dataset_id"]


@pytest.fixture(scope="module")
def lab(shared_csv_api, dataset):
    def call(module: str, status: int = 200, filters: dict | None = None, **params):
        body = params | {"filters": {"dataset": dataset} | (filters or {})}
        response = shared_csv_api.client.post(f"/api/statlab/{module}", json=body)
        assert response.status_code == status, response.text
        return response.json()

    return call


def fixture(name: str):
    return json.loads((MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8"))


# --- Options --------------------------------------------------------------------------------


def test_novacart_options_are_the_pinned_vocabulary(api_client):
    response = api_client.get("/api/statlab/options/novacart")
    assert response.status_code == 200
    assert response.json() == fixture("statlab-options-novacart")


def test_novacart_group_values_are_the_whole_datasets_groups(api_client, novacart):
    options = api_client.get("/api/statlab/options/novacart").json()
    assert all(p["values"] is None for p in options["regression"]["predictors"])
    values = {g["name"]: g["values"] for g in options["hypothesis"]["group_by"]}
    sessions = novacart.execute("SELECT * FROM vw_sessions").df()
    for name in ("channel", "region", "device", "tier", "campaign_name"):
        counts = sessions[name].dropna().value_counts()
        expected = sorted(counts.index, key=lambda v: (-counts[v], v))
        assert values[name] == expected[:50], name
    months = sorted(sessions["month"].dt.strftime("%Y-%m").unique())
    assert values["month"] == months and len(months) == 12
    assert values["quarter"] == sorted(sessions["quarter"].unique())
    orders = sessions[sessions["order_id"].notna()]
    n_promo = int((orders["promo_code"] == "SAVE20").sum())
    assert n_promo < len(orders) - n_promo
    assert values["promo"] == ["none", "SAVE20"]


@pytest.mark.parametrize(
    "group_by", ["month", "quarter", "channel", "region", "device", "tier", "campaign_name"]
)
def test_novacart_group_values_are_named_as_the_comparison_names_them(api_client, group_by):
    options = api_client.get("/api/statlab/options/novacart").json()
    values = next(g for g in options["hypothesis"]["group_by"] if g["name"] == group_by)["values"]
    body = {"filters": {"dataset": "novacart"}, "metric": "converted", "group_by": group_by}
    response = api_client.post("/api/statlab/hypothesis", json=body)
    assert response.status_code == 200, response.text
    assert {g["name"] for g in response.json()["result"]["groups"]} == set(values)


def test_novacart_promo_values_are_the_comparisons_groups(api_client):
    body = {"filters": {"dataset": "novacart"}, "metric": "net_margin", "group_by": "promo"}
    response = api_client.post(
        "/api/statlab/hypothesis", json=body | {"groups": ["none", "SAVE20"]}
    )
    assert response.status_code == 200, response.text


def test_options_for_an_upload_with_a_date_column(shared_csv_api, dataset):
    options = shared_csv_api.client.get(f"/api/statlab/options/{dataset}").json()
    assert_shape(fixture("statlab-options-upload_7f3a9c"), options, "options")
    numeric = ["level", "won", "x", "y"]
    assert options["dataset"] == dataset and options["filters"] == ["date"]
    metrics = options["hypothesis"]["metrics"]
    assert [(m["name"], m["kind"], m["grain"]) for m in metrics] == [
        (name, "binary" if name == "won" else "continuous", "row") for name in numeric
    ]
    # `constant` has one value and `note` has 90: neither can group.
    assert {g["name"]: g["values"] for g in options["hypothesis"]["group_by"]} == {
        "segment": ["a", "b", "c", "d"],
        "day:month": ["2026-01", "2026-02", "2026-03", "2026-04"],
        "day:quarter": ["2026-Q1", "2026-Q2"],
    }
    assert all(p["values"] is None for p in options["regression"]["predictors"])
    assert [(o["name"], o["family"]) for o in options["regression"]["outcomes"]] == [
        (name, "logit" if name == "won" else "ols") for name in numeric
    ]
    assert [p["name"] for p in options["regression"]["predictors"]] == ["segment", *numeric]
    assert options["timeseries"] == {"metrics": ["rows", *numeric]}
    assert options["distribution"] == {"metrics": numeric}


def test_options_without_a_date_column(csv_api):
    dataset = csv_api.upload("size,colour\n" + "".join(f"{i % 5},c{i % 3}\n" for i in range(40)))[
        "dataset_id"
    ]
    options = csv_api.client.get(f"/api/statlab/options/{dataset}").json()
    assert options["filters"] == [] and options["timeseries"] == {"metrics": []}
    assert [g["name"] for g in options["hypothesis"]["group_by"]] == ["colour"]
    body = {"filters": {"dataset": dataset}, "metric": "rows", "freq": "D"}
    response = csv_api.client.post("/api/statlab/timeseries", json=body)
    assert response.status_code == 400 and "no date column" in response.text
    # Date filters don't apply without a date column.
    filters = {"dataset": dataset, "date_from": "2030-01-01"}
    body = {"filters": filters, "metric": "size", "trim_pct": 0}
    assert csv_api.client.post("/api/statlab/distribution", json=body).json()["summary"]["n"] == 40


def test_group_values_are_ordered_by_rows_and_by_time(csv_api):
    # Teams by row count (not by name); months by date (not by file order or count), with the
    # months that have no rows left out.
    teams = ["zulu"] * 45 + ["alpha"] * 15 + ["mike"] * 30
    months = ["2027-02"] * 35 + ["2026-11"] * 40 + ["2026-12"] * 15
    columns = {
        "day": [f"{m}-{1 + i % 28:02d}" for i, m in enumerate(months)],
        "team": teams,
        "score": [i % 7 for i in range(90)],
    }
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    options = csv_api.client.get(f"/api/statlab/options/{dataset}").json()
    values = {g["name"]: g["values"] for g in options["hypothesis"]["group_by"]}
    assert values == {
        "team": ["zulu", "mike", "alpha"],
        "day:month": ["2026-11", "2026-12", "2027-02"],
        "day:quarter": ["2026-Q4", "2027-Q1"],
    }
    body = {"filters": {"dataset": dataset}, "metric": "score", "group_by": "day:quarter"}
    response = csv_api.client.post(
        "/api/statlab/hypothesis", json=body | {"groups": values["day:quarter"]}
    )
    assert response.status_code == 200, response.text


def test_every_offered_metric_and_outcome_runs(shared_csv_api, lab, dataset):
    options = shared_csv_api.client.get(f"/api/statlab/options/{dataset}").json()
    for metric in options["distribution"]["metrics"]:
        lab("distribution", metric=metric, trim_pct=1)
    for metric in options["timeseries"]["metrics"]:
        lab("timeseries", metric=metric, freq="D")
    for group in options["hypothesis"]["group_by"]:
        lab("hypothesis", metric="won", group_by=group["name"])
    for outcome in options["regression"]["outcomes"]:
        other = "x" if outcome["name"] != "x" else "level"
        lab(
            "regression",
            outcome=outcome["name"],
            predictors=[other],
            controls=["segment"],
            family=outcome["family"],
        )


# --- Hypothesis -----------------------------------------------------------------------------


def test_two_named_groups_of_a_continuous_column(lab):
    body = lab("hypothesis", metric="y", group_by="segment", groups=["a", "b"])
    a, b = (column("y", column("segment") == s) for s in "ab")
    result = body["result"]
    assert result["test"] == "welch_t"
    assert [(g["name"], g["n"]) for g in result["groups"]] == [("a", 100), ("b", 100)]
    assert result["diff"] == pytest.approx(b.mean() - a.mean())
    # BCa matched p-value is floored at 1 / n_boot; parametric Welch p stays in details.statistics.
    assert result["p_value"] <= 1 / 5000
    assert body["interpretation"]["details"]["statistics"]["welch_p_value"] == pytest.approx(
        stats.ttest_ind(b, a, equal_var=False).pvalue
    )
    assert sum(body["charts"]["bootstrap_diff"]["counts"]) == 5000


def test_a_binary_column_without_groups_is_tested_against_the_pool(lab):
    body = lab("hypothesis", metric="won", group_by="segment")
    won, segment = column("won"), column("segment")
    result = body["result"]
    assert result["pooled_rate_pct"] == pytest.approx(100 * won.mean())
    groups = {g["name"]: g for g in result["groups"]}
    assert {name: g["successes"] for name, g in groups.items()} == {
        name: int(won[segment == name].sum()) for name in "abcd"
    }
    assert groups["d"]["rate_pct"] == 60.0 and groups["d"]["significant"]
    assert "funnel" in body["charts"]


def test_months_and_quarters_of_the_date_column(lab):
    months = lab("hypothesis", metric="level", group_by="day:month", groups=["2026-01", "2026-02"])
    assert [g["n"] for g in months["result"]["groups"]] == [124, 112]
    quarters = lab(
        "hypothesis", metric="level", group_by="day:quarter", groups=["2026-Q1", "2026-Q2"]
    )
    assert [g["n"] for g in quarters["result"]["groups"]] == [360, 40]
    pooled = lab("hypothesis", metric="won", group_by="day:month")
    assert sorted(g["name"] for g in pooled["result"]["groups"]) == [
        "2026-01",
        "2026-02",
        "2026-03",
        "2026-04",
    ]


def test_date_filters_cut_the_rows(lab):
    february = {"date_from": "2026-02-01", "date_to": "2026-02-28"}
    body = lab("distribution", metric="level", trim_pct=0, filters=february)
    assert body["summary"]["n"] == 112
    assert body["summary"]["mean"] == pytest.approx(column("level")[124:236].mean())
    traced = body["sql"][-1]
    assert traced["params"] == ["2026-02-01", "2026-02-28"]
    # Filters that don't apply to uploads are ignored.
    other = lab("distribution", metric="level", trim_pct=0, filters={"channels": ["Email"]})
    assert other["summary"]["n"] == N


@pytest.mark.parametrize(
    ("params", "status"),
    [
        ({"metric": "y", "group_by": "segment"}, 400),  # continuous needs two groups
        ({"metric": "y", "group_by": "segment", "groups": ["a", "a"]}, 400),
        ({"metric": "nope", "group_by": "segment", "groups": ["a", "b"]}, 400),
        ({"metric": "order_id", "group_by": "segment", "groups": ["a", "b"]}, 400),
        ({"metric": "segment", "group_by": "segment", "groups": ["a", "b"]}, 400),
        ({"metric": "y", "group_by": "constant", "groups": ["a", "b"]}, 400),
        ({"metric": "y", "group_by": "note", "groups": ["a", "b"]}, 400),
        ({"metric": "y", "group_by": "day", "groups": ["a", "b"]}, 400),
        ({"metric": "y", "group_by": "segment", "groups": ["a", "zz"]}, 422),
        ({"metric": "y", "group_by": "day:month", "groups": ["2026-01", "2031-01"]}, 422),
    ],
)
def test_hypothesis_errors(lab, params, status):
    body = lab("hypothesis", status=status, **params)
    assert body["error"]["code"] == ("bad_filter" if status == 400 else "insufficient_data")


def test_an_inverted_date_range_is_a_bad_filter(lab):
    filters = {"date_from": "2026-03-01", "date_to": "2026-02-01"}
    lab("distribution", status=400, metric="y", trim_pct=0, filters=filters)


# --- Regression -----------------------------------------------------------------------------


def test_ols_matches_least_squares(lab):
    body = lab("regression", outcome="y", predictors=["x"], controls=["segment"], family="ols")
    segment = column("segment")
    design = np.column_stack(
        [np.ones(N), column("x"), *(segment == s for s in "bcd")]  # "a" is the reference
    ).astype(float)
    expected = np.linalg.lstsq(design, column("y"), rcond=None)[0]
    terms = {c["term"]: c["estimate"] for c in body["adjusted"]}
    assert list(terms) == ["Intercept", "x", "segment[b]", "segment[c]", "segment[d]"]
    assert list(terms.values()) == pytest.approx(expected.tolist())
    assert terms["x"] == pytest.approx(2, abs=0.1)
    assert terms["segment[b]"] == pytest.approx(5, abs=0.4)
    assert body["fit"]["n"] == N and 0.9 < body["fit"]["r2"] < 1
    assert body["charts"]["promo_share_pct_by_tier"] == {}
    assert body["charts"]["residuals"]["resid"]
    statistics = body["interpretation"]["details"]["statistics"]
    assert statistics["adjusted_x"] == pytest.approx(terms["x"])


def test_logit_for_a_binary_outcome(lab):
    body = lab("regression", outcome="won", predictors=["segment"], controls=["x"], family="logit")
    terms = {c["term"]: c for c in body["adjusted"]}
    assert terms["segment[d]"]["estimate"] > 1 and terms["segment[d]"]["p_value"] < 0.001
    assert 0.5 < body["fit"]["auc"] <= 1


@pytest.mark.parametrize(
    "params",
    [
        {"outcome": "won", "predictors": ["x"], "family": "ols"},
        {"outcome": "y", "predictors": ["x"], "family": "logit"},
        {"outcome": "segment", "predictors": ["x"], "family": "ols"},
        {"outcome": "y", "predictors": ["y"], "family": "ols"},
        {"outcome": "y", "predictors": ["x", "x"], "family": "ols"},
        {"outcome": "y", "predictors": ["day"], "family": "ols"},
        {"outcome": "y", "predictors": ["note"], "family": "ols"},
        {"outcome": "y", "predictors": ["order_id"], "family": "ols"},
    ],
)
def test_regression_errors(lab, params):
    body = lab("regression", status=400, controls=[], **params)
    assert body["error"]["code"] == "bad_filter"


# --- Time series ----------------------------------------------------------------------------


def test_daily_means_and_the_planted_step(lab):
    body = lab("timeseries", metric="level", freq="D")
    daily = column("level").reshape(100, 4).mean(axis=1)
    assert [p["observed"] for p in body["stl"]] == pytest.approx(daily.tolist())
    assert (body["stl"][0]["date"], body["stl"][-1]["date"]) == ("2026-01-01", "2026-04-10")
    (change,) = body["changepoints"]
    assert change["date"] == STEP.isoformat()
    assert change["magnitude"] == pytest.approx(10, abs=0.5)
    assert len(body["forecast"]) == 30
    assert "mean of level" in body["interpretation"]["details"]["notes"]


def test_the_row_count(lab):
    body = lab("timeseries", metric="rows", freq="D", horizon=7)
    assert {p["observed"] for p in body["stl"]} == {4.0} and len(body["forecast"]) == 7


def test_whole_weeks_only(lab):
    rows = lab("timeseries", metric="rows", freq="W")["stl"]
    assert rows[0]["date"] == "2026-01-05" and {p["observed"] for p in rows} == {28.0}
    assert len(rows) == 13  # 5 January to 5 April
    level = lab("timeseries", metric="level", freq="W")["stl"]
    first = column("level")[16:44]  # 5 to 11 January: days 4 to 10
    assert level[0]["observed"] == pytest.approx(first.mean())


def test_days_without_rows_are_zero_counts_and_missing_means(csv_api):
    days = [START + dt.timedelta(days=i) for i in range(60) if i % 10 != 3]
    text = to_csv({"day": [d for d in days for _ in range(2)], "v": [5, 7] * len(days)})
    dataset = csv_api.upload(text)["dataset_id"]
    series = {}
    for metric in ("rows", "v"):
        body = {"filters": {"dataset": dataset}, "metric": metric, "freq": "D"}
        response = csv_api.client.post("/api/statlab/timeseries", json=body)
        assert response.status_code == 200, response.text
        series[metric] = response.json()
    assert series["rows"]["stl"][3]["observed"] == 0.0
    assert series["v"]["stl"][3]["observed"] == pytest.approx(6.0)  # interpolated, not zero
    assert any("gaps" in a["note"] for a in series["v"]["interpretation"]["details"]["assumptions"])


@pytest.mark.parametrize(
    ("filters", "freq"),
    [
        ({"date_from": "2030-01-01"}, "D"),
        ({"date_from": "2026-04-01"}, "D"),  # ten days: less than two cycles
        ({"date_from": "2026-04-07"}, "W"),
    ],
)
def test_too_short_a_series_is_422(lab, filters, freq):
    body = lab("timeseries", status=422, metric="rows", freq=freq, filters=filters)
    assert body["error"]["code"] == "insufficient_data"


def test_a_series_spanning_decades_is_refused_until_narrowed(csv_api):
    dates = [dt.date(1990, 1, 1), *(START + dt.timedelta(days=i) for i in range(40))]
    dataset = csv_api.upload(to_csv({"day": dates, "v": range(41)}))["dataset_id"]
    body = {"filters": {"dataset": dataset}, "metric": "rows", "freq": "D"}
    response = csv_api.client.post("/api/statlab/timeseries", json=body)
    assert response.status_code == 400 and "narrow" in response.text
    weekly = body | {"freq": "W"}  # 1,900 weeks are fine, and mostly empty ones are zero counts
    assert csv_api.client.post("/api/statlab/timeseries", json=weekly).status_code == 200
    body["filters"]["date_from"] = "2026-01-01"
    assert csv_api.client.post("/api/statlab/timeseries", json=body).status_code == 200


def test_a_series_at_the_end_of_the_calendar_is_refused(csv_api):
    dates = [dt.date(9999, 11, 1) + dt.timedelta(days=i) for i in range(40)]
    dataset = csv_api.upload(to_csv({"day": dates, "v": [i % 5 + 0.5 for i in range(40)]}))
    body = {"filters": {"dataset": dataset["dataset_id"]}, "metric": "v", "freq": "D"}
    response = csv_api.client.post("/api/statlab/timeseries", json=body)
    assert response.status_code == 400 and "9900" in response.text


def test_timestamps_group_by_day(csv_api):
    stamps = [f"2026-01-{d:02d} {h:02d}:30:00" for d in range(1, 22) for h in (1, 13, 23)]
    dataset = csv_api.upload(to_csv({"at": stamps, "v": [i + 0.5 for i in range(63)]}))[
        "dataset_id"
    ]
    body = {"filters": {"dataset": dataset, "date_to": "2026-01-20"}, "metric": "v", "freq": "D"}
    response = csv_api.client.post("/api/statlab/timeseries", json=body)
    assert response.status_code == 200, response.text
    points = response.json()["stl"]
    assert len(points) == 20 and points[0]["observed"] == 1.5 and points[-1]["observed"] == 58.5


# --- Distribution ---------------------------------------------------------------------------


def distribution(api, text: str, metric: str, trim: float = 5) -> dict:
    dataset = api.upload(text)["dataset_id"]
    body = {"filters": {"dataset": dataset}, "metric": metric, "trim_pct": trim}
    response = api.client.post("/api/statlab/distribution", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_distribution_numbers_and_outliers_by_id(csv_api):
    values = [float(v) for v in (*range(1, 100), 1000)]  # distinct integers would be an id
    keys = [f"k{i}" for i in range(100)]
    body = distribution(csv_api, to_csv({"sku_id": keys, "v": values}), "v")
    summary = body["summary"]
    assert (summary["n"], summary["median"]) == (100, 50.5)
    assert summary["mean"] == pytest.approx(np.mean(values))
    assert summary["trimmed_mean"] == pytest.approx(stats.trim_mean(values, 0.05))
    assert body["outliers"] == [{"id": "k99", "value": 1000.0}]


@pytest.mark.parametrize("name", ["label", "rowid", "row_no"])
def test_outliers_fall_back_to_the_row_number(csv_api, name):
    values = [1, 2] * 20 + [500] + [1, 2] * 5
    text = to_csv({name: ["z"] * len(values), "v": values})
    assert distribution(csv_api, text, "v")["outliers"] == [{"id": 41, "value": 500.0}]


def test_row_numbers_count_the_files_rows_despite_blanks_and_filters(csv_api):
    values = [""] * 10 + [1, 2] * 20 + [500]
    days = ["2025-12-01"] * 10 + ["2026-01-01"] * 41
    dataset = csv_api.upload(to_csv({"rowid": ["z"] * 51, "d": days, "v": values}))["dataset_id"]
    filters = {"dataset": dataset, "date_from": "2026-01-01"}
    body = {"filters": filters, "metric": "v", "trim_pct": 0}
    response = csv_api.client.post("/api/statlab/distribution", json=body)
    assert response.json()["outliers"] == [{"id": 51, "value": 500.0}]


def test_ids_a_browser_would_round_are_text(csv_api):
    values = [1, 2] * 20 + [500]
    keys = [9007199254740993 + i for i in range(41)]
    body = distribution(csv_api, to_csv({"k_id": keys, "v": values}), "v")
    assert body["outliers"] == [{"id": "9007199254741033", "value": 500.0}]


def test_a_long_outlier_list_keeps_the_largest(csv_api, monkeypatch):
    monkeypatch.setattr("app.routers.statlab.MAX_OUTLIERS", 3)
    values = [1, 2] * 40 + [500, 900, 700, 800, 600]
    body = distribution(csv_api, to_csv({"v": values}), "v")
    assert [o["value"] for o in body["outliers"]] == [900.0, 800.0, 700.0]
    assert "5 outliers" in body["interpretation"]["details"]["notes"]


def test_large_continuous_comparisons_use_fewer_resamples_and_say_so(lab, monkeypatch):
    monkeypatch.setattr("app.routers.statlab.BOOTSTRAP_BUDGET", 200_000)
    body = lab("hypothesis", metric="y", group_by="segment", groups=["a", "b"])
    assert sum(body["charts"]["bootstrap_diff"]["counts"]) == 1000
    assert "1,000 resamples" in body["interpretation"]["details"]["notes"]
    binary = lab("hypothesis", metric="won", group_by="segment", groups=["a", "d"])
    assert sum(binary["charts"]["bootstrap_diff_pp"]["counts"]) == 5000


def test_a_two_proportion_comparison_matches_the_pooled_z(lab):
    body = lab("hypothesis", metric="won", group_by="segment", groups=["a", "d"])
    result = body["result"]
    won, segment = column("won"), column("segment")
    k = np.array([won[segment == s].sum() for s in "ad"])
    pooled = k.sum() / 200
    z = (k[1] - k[0]) / 100 / np.sqrt(pooled * (1 - pooled) * (2 / 100))
    assert result["test"] == "two_proportion_z"
    assert result["z"] == pytest.approx(z)
    assert body["interpretation"]["details"]["statistics"]["score_p_value"] == pytest.approx(
        2 * stats.norm.sf(abs(z))
    )
    assert (result["p_value"] < 0.05) == (result["ci_low"] > 0 or result["ci_high"] < 0)


def test_an_oversized_model_is_refused(lab, monkeypatch):
    monkeypatch.setattr("app.services.profiler.DESIGN_BUDGET", N * 5**3 - 1)
    params = {"outcome": "y", "predictors": ["segment"], "controls": [], "family": "ols"}
    small = lab("regression", status=200, **params | {"predictors": ["x"]})
    assert small["fit"]["n"] == N
    body = lab("regression", status=400, **params | {"controls": ["x"]})
    assert "too large" in body["error"]["message"]


def test_a_column_that_reads_like_a_level_is_refused(csv_api):
    text = to_csv(
        {
            "y": [i % 7 + 0.5 for i in range(40)],
            "g": ["a", "b"] * 20,
            "g[b]": [i % 3 + 0.5 for i in range(40)],
        }
    )
    dataset = csv_api.upload(text)["dataset_id"]
    body = {
        "filters": {"dataset": dataset},
        "outcome": "y",
        "predictors": ["g", "g[b]"],
        "controls": [],
        "family": "ols",
    }
    response = csv_api.client.post("/api/statlab/regression", json=body)
    assert response.status_code == 400 and "level" in response.text


def test_integer_ids_stay_numbers(csv_api):
    values = [1, 2] * 20 + [500]
    body = distribution(csv_api, to_csv({"n_id": range(100, 141), "v": values}), "v")
    assert body["outliers"] == [{"id": 140, "value": 500.0}]


def test_every_lab_trace_re_executes(lab, dataset):
    bodies = [
        lab("hypothesis", metric="y", group_by="day:quarter", groups=["2026-Q1", "2026-Q2"]),
        lab("regression", outcome="y", predictors=["x"], controls=["segment"], family="ols"),
        lab("timeseries", metric="level", freq="W", filters={"date_from": "2026-01-05"}),
        lab("distribution", metric="x", trim_pct=2),
    ]
    with db_session(dataset) as conn:
        for body in bodies:
            assert body["sql"]
            for entry in body["sql"]:
                assert entry["sql"].count("?") == len(entry["params"]), entry["label"]
                assert conn.execute(entry["sql"], entry["params"]).fetchall(), entry["label"]


def test_lab_responses_carry_the_fixture_keys(lab):
    responses = {
        "statlab-hypothesis": lab(
            "hypothesis", metric="won", group_by="segment", groups=["a", "d"]
        ),
        "statlab-regression": lab(
            "regression", outcome="y", predictors=["x"], controls=["segment"], family="ols"
        ),
        "statlab-distribution": lab("distribution", metric="y", trim_pct=5),
        "statlab-timeseries": lab("timeseries", metric="level", freq="D"),
    }
    for name, body in responses.items():
        assert set(fixture(name)) <= set(body), name


# --- Regression inputs far from zero --------------------------------------------------------


def regress(api, columns: dict, status: int = 200, **params) -> dict:
    dataset = api.upload(to_csv(columns))["dataset_id"]
    body = {"filters": {"dataset": dataset}, "controls": [], "family": "ols"} | params
    response = api.client.post("/api/statlab/regression", json=body)
    assert response.status_code == status, response.text
    return response.json()


def terms(body: dict, which: str = "adjusted") -> dict[str, dict]:
    return {c["term"]: c for c in body[which]}


def test_a_millisecond_timestamp_control_is_not_silently_dropped(csv_api):
    rng = np.random.default_rng(SEED)
    n = 500
    elapsed = rng.random(n)  # the share of one week
    stamp = 1_764_000_000_000 + (elapsed * 7 * 86_400_000).astype(np.int64)
    promo = (rng.random(n) < elapsed).astype(int)  # later orders carry the promo more often
    margin = np.round(100 * elapsed - 10 * promo + rng.normal(0, 5, n), 4)
    columns = {"margin": margin.tolist(), "promo": promo.tolist(), "ts_ms": stamp.tolist()}
    body = regress(csv_api, columns, outcome="margin", predictors=["promo"], controls=["ts_ms"])
    days = (stamp - stamp.mean()) / 86_400_000
    design = np.column_stack([np.ones(n), promo, days])
    reference, residual = np.linalg.lstsq(design, margin, rcond=None)[:2]
    assert terms(body, "naive")["promo"]["estimate"] > 15 and reference[1] < -8
    assert terms(body)["promo"]["estimate"] == pytest.approx(reference[1], rel=1e-6)
    assert terms(body)["ts_ms"]["estimate"] == pytest.approx(reference[2] / 86_400_000, rel=1e-6)
    r2 = 1 - residual[0] / ((margin - margin.mean()) ** 2).sum()
    assert body["fit"]["r2"] == pytest.approx(r2, rel=1e-9)
    assert "ts_ms from 1,764," in body["interpretation"]["details"]["notes"]


def test_a_long_serial_predictor_keeps_its_slope(csv_api):
    k = np.arange(300)
    y = np.round(0.02 * k + np.random.default_rng(SEED).normal(0, 1, k.size), 4)
    columns = {"y": y.tolist(), "serial": (5_000_000_000 + k).tolist()}
    body = regress(csv_api, columns, outcome="y", predictors=["serial"])
    slope, at_middle = np.polyfit(k - 150, y, 1)
    assert terms(body)["serial"]["estimate"] == pytest.approx(slope, rel=1e-6)
    assert body["fit"]["r2"] > 0.7
    assert "serial from 5,000,000,150" in body["interpretation"]["details"]["notes"]
    assert terms(body)["Intercept"]["estimate"] == pytest.approx(at_middle, rel=1e-6)


def test_a_logit_predictor_far_from_zero_is_fitted(csv_api):
    rng = np.random.default_rng(SEED)
    z = rng.standard_normal(400)
    won = (rng.random(400) < 1 / (1 + np.exp(-z))).astype(int)
    columns = {"won": won.tolist(), "x": np.round(1_000_000 + z, 6).tolist()}
    body = regress(csv_api, columns, outcome="won", predictors=["x"], family="logit")
    reference = sm.Logit(won, sm.add_constant(np.round(1_000_000 + z, 6) - 1_000_000)).fit(disp=0)
    assert terms(body)["x"]["estimate"] == pytest.approx(reference.params[1], rel=1e-6)
    assert terms(body)["x"]["p_value"] == pytest.approx(reference.pvalues[1], rel=1e-5)


def test_an_ordinary_year_column_is_left_as_it_is(csv_api):
    years = [2000 + i % 27 for i in range(100)]
    columns = {"y": [i % 13 + 0.5 for i in range(100)], "year": years}
    body = regress(csv_api, columns, outcome="y", predictors=["year"])
    assert "origin" not in body["interpretation"]["details"]["notes"]


@pytest.mark.parametrize("scale", [1e15, 1e-15])
def test_a_predictor_on_an_extreme_scale_is_refused(csv_api, scale):
    columns = {
        "y": [i % 13 + 0.5 for i in range(100)],
        "x": [scale * (i % 7 - 3.2) for i in range(100)],
    }
    body = regress(csv_api, columns, status=400, outcome="y", predictors=["x"])
    assert "scale" in body["error"]["message"]


def test_separation_is_refused_even_when_its_warning_is_lost(csv_api, monkeypatch):
    class NeverRaised(Warning):
        pass

    # what a concurrent request that swaps the warning filters does to the engine's detection
    monkeypatch.setattr("app.services.modeling.PerfectSeparationWarning", NeverRaised)
    x = [-1e7] * 100 + [1.01e7] * 100
    columns = {"won": [0] * 100 + [1] * 100, "x": x}
    body = regress(csv_api, columns, status=422, outcome="won", predictors=["x"], family="logit")
    assert "separates" in body["error"]["message"]


# --- A column that is itself called `rows` --------------------------------------------------


def test_a_numeric_column_called_rows_can_still_be_charted(csv_api):
    days = [START + dt.timedelta(days=i // 2) for i in range(120)]
    values = [10.0 * (i // 2 % 7) + i % 2 for i in range(120)]  # two rows a day
    dataset = csv_api.upload(to_csv({"day": days, "rows": values}))["dataset_id"]
    options = csv_api.client.get(f"/api/statlab/options/{dataset}").json()
    assert options["timeseries"]["metrics"] == ["rows", "rows:mean"]
    assert options["distribution"]["metrics"] == ["rows"]

    def series(metric: str) -> dict:
        body = {"filters": {"dataset": dataset}, "metric": metric, "freq": "D"}
        response = csv_api.client.post("/api/statlab/timeseries", json=body)
        assert response.status_code == 200, response.text
        return response.json()

    counted, averaged = series("rows"), series("rows:mean")
    assert [p["observed"] for p in counted["stl"]] == [2.0] * 60
    assert [p["observed"] for p in averaged["stl"]] == [10.0 * (d % 7) + 0.5 for d in range(60)]
    assert "mean of rows over" in averaged["interpretation"]["details"]["notes"]
    assert "mean of" not in counted["interpretation"]["details"]["notes"]
