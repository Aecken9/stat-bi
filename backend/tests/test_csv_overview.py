"""The upload overview: cards, every Statistical Lens check with its numbers, and fixture shape."""

import datetime as dt
import json
from collections import Counter

import numpy as np
import pytest
from scipy import stats
from test_api_endpoints import assert_shape

from app.db.database import db_session
from app.main import MOCKS_DIR
from app.services import SEED
from app.services.profiler import date_granularity

START = dt.date(2026, 1, 1)


def to_csv(columns: dict[str, list]) -> str:
    rows = zip(*columns.values(), strict=True)
    lines = [",".join(columns)]
    lines += [",".join("" if v is None else str(v) for v in row) for row in rows]
    return "\n".join(lines) + "\n"


def benjamini_hochberg(p_values: list[float]) -> list[float]:
    order = np.argsort(p_values)
    m, running, adjusted = len(p_values), 1.0, [0.0] * len(p_values)
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        running = min(running, p_values[i] * m / rank)
        adjusted[i] = running
    return adjusted


def welch_each_against_rest(groups: list[str], values: list[float]) -> dict[str, float]:
    result = {}
    for name in sorted(set(groups)):
        inside = [v for g, v in zip(groups, values, strict=True) if g == name]
        outside = [v for g, v in zip(groups, values, strict=True) if g != name]
        result[name] = float(stats.ttest_ind(inside, outside, equal_var=False).pvalue)
    return result


def overview(api, dataset: str, lens: str = "statistical") -> dict:
    response = api.client.post(f"/api/datasets/{dataset}/overview", json={"lens": lens})
    assert response.status_code == 200, response.text
    return response.json()


def run_preset(api, preset: dict) -> dict:
    body = preset["params"] | {"filters": preset["filters"]}
    response = api.client.post(f"/api/statlab/{preset['module']}", json=body)
    assert response.status_code == 200, (preset, response.text)
    return response.json()


def of_kind(body: dict, kind: str) -> dict[str, dict]:
    return {c["column"]: c for c in body["checks"] if c["kind"] == kind}


# --- A crafted table with numbers that can be worked out by hand ----------------------------

N = 100
CRAFTED = {
    "row_id": list(range(1, N + 1)),
    "day": [(START + dt.timedelta(days=i)).isoformat() for i in range(N)],
    "x": [100 if i % 20 == 0 else 1 for i in range(N)],  # 5% at 100: skew 4.13
    "m": [20 if i % 5 == 0 else 10 for i in range(N)],  # 20% at 20: skew 1.5
    "flat": [i % 11 for i in range(N)],  # symmetric enough
    "y": [None if i < 2 else i % 10 for i in range(N)],  # 2% missing
    "z": [None if i < 15 else i % 9 for i in range(N)],  # 15% missing
    "w": [None if i < 1 else i % 8 for i in range(N)],  # exactly 1%: not flagged
    "g": ["A"] * 41 + ["B"] * 30 + ["C"] * 29,
    "h": ["left", "right"] * 50,
}


@pytest.fixture(scope="module")
def crafted(shared_csv_api):
    return shared_csv_api.upload(to_csv(CRAFTED), "crafted.csv")["dataset_id"]


@pytest.fixture(scope="module")
def lens(shared_csv_api, crafted):
    return overview(shared_csv_api, crafted)


def test_one_card_per_non_id_column_in_file_order(lens, crafted):
    assert (lens["dataset_id"], lens["table"], lens["n_rows"]) == (crafted, "crafted", N)
    assert lens["date_column"] == "day"
    assert [c["column"] for c in lens["cards"]] == list(CRAFTED)[1:]
    roles = [c["role"] for c in lens["cards"]]
    assert roles == ["date"] + ["numeric"] * 6 + ["categorical"] * 2


def test_numeric_cards_summarise_and_bin(lens):
    cards = {c["column"]: c for c in lens["cards"]}
    x = cards["x"]["summary"]
    values = np.array(CRAFTED["x"], dtype=float)
    assert (x["n"], x["n_missing"], x["mean"], x["median"]) == (100, 0, 5.95, 1.0)
    assert (x["min"], x["max"]) == (1.0, 100.0)
    assert x["sd"] == pytest.approx(values.std(ddof=1))
    assert x["skew"] == pytest.approx(0.9 / np.sqrt(0.05 * 0.95))  # a two-point distribution
    assert (cards["z"]["summary"]["n"], cards["z"]["summary"]["n_missing"]) == (85, 15)
    for card in cards.values():
        if card["role"] == "numeric":
            histogram = card["histogram"]
            assert 10 <= len(histogram["counts"]) <= 30
            assert len(histogram["bin_edges"]) == len(histogram["counts"]) + 1
            assert sum(histogram["counts"]) == card["summary"]["n"]


def test_categorical_cards_count_values(lens):
    g = next(c for c in lens["cards"] if c["column"] == "g")
    assert g["n_unique"] == 3
    assert g["top"] == [
        {"value": "A", "count": 41, "pct": 41.0},
        {"value": "B", "count": 30, "pct": 30.0},
        {"value": "C", "count": 29, "pct": 29.0},
    ]


def test_date_card_counts_weeks(lens):
    day = next(c for c in lens["cards"] if c["column"] == "day")
    assert (day["min"], day["max"], day["granularity"]) == ("2026-01-01", "2026-04-10", "week")
    assert day["series"][0] == {"period": "2025-12-29", "count": 4}  # Thursday to Sunday
    assert [p["count"] for p in day["series"][1:-1]] == [7] * 13
    assert sum(p["count"] for p in day["series"]) == N


def test_skew_check_numbers(lens):
    found = of_kind(lens, "skew")
    assert set(found) == {"x", "m"}
    assert (found["x"]["severity"], found["m"]["severity"]) == ("critical", "warn")
    assert found["x"]["evidence"] == pytest.approx(
        {"skew": 0.9 / np.sqrt(0.0475), "mean": 5.95, "median": 1.0}
    )
    assert found["m"]["evidence"]["skew"] == pytest.approx(1.5)
    assert found["x"]["investigate"] == {
        "module": "distribution",
        "params": {"metric": "x", "trim_pct": 1},
        "filters": {"dataset": lens["dataset_id"]},
    }


def test_small_n_check_numbers(lens):
    found = of_kind(lens, "small_n")
    assert set(found) == {"g"}  # B has exactly 30
    assert found["g"]["severity"] == "warn"
    assert found["g"]["evidence"] == {"value": "C", "n": 29, "n_small_values": 1}
    assert found["g"]["investigate"]["params"]["groups"] == ["A", "B"]


def test_missing_check_numbers(lens):
    found = of_kind(lens, "missing")
    assert set(found) == {"y", "z"}  # w is missing exactly 1%
    assert (found["y"]["severity"], found["z"]["severity"]) == ("info", "warn")
    assert found["y"]["evidence"] == {"n_missing": 2, "pct_missing": 2.0}
    assert found["z"]["evidence"] == {"n_missing": 15, "pct_missing": 15.0}


def test_multiple_comparisons_numbers(lens):
    found = of_kind(lens, "multiple_comparisons")
    assert set(found) == {"g"}  # h has only two groups
    p = welch_each_against_rest(CRAFTED["g"], CRAFTED["x"])
    del p["C"]  # 29 rows: too few to test
    q = benjamini_hochberg(list(p.values()))
    assert min(q) > 0.05 and found["g"]["severity"] == "info"
    assert "once 2 are tested" in found["g"]["title"]
    assert found["g"]["evidence"] == pytest.approx(
        {
            "groups_tested": 2,
            "groups_skipped": 1,
            "significant_after_bh": 0,
            "min_p_value": min(p.values()),
            "min_q_value": min(q),
        }
    )


def small_groups_table(metric: list, groups: list) -> str:
    return to_csv({"v": metric, "g": groups})


def test_a_tiny_constant_group_cannot_look_certain(csv_api):
    won = [i % 2 for i in range(1000)] + [0, 0]
    ch = [["A", "A", "B", "B"][i % 4] for i in range(1000)] + ["C", "C"]
    dataset = csv_api.upload(small_groups_table(won, ch))["dataset_id"]
    check = of_kind(overview(csv_api, dataset), "multiple_comparisons")["g"]
    assert check["severity"] == "info" and check["evidence"]["groups_skipped"] == 1
    assert check["evidence"]["min_p_value"] > 0.5


def zero_one_groups(counts: dict[str, tuple[int, int]]) -> str:
    """A 0/1 metric from `group: (rows, ones)`."""
    metric = [int(i < ones) for rows, ones in counts.values() for i in range(rows)]
    groups = [name for name, (rows, _) in counts.items() for _ in range(rows)]
    return small_groups_table(metric, groups)


@pytest.mark.parametrize(
    "counts, tested",
    [
        # c has 4 ones and d 4 zeros, whatever the pooled rate would lead one to expect
        ({"a": (100, 50), "b": (100, 40), "c": (100, 4), "d": (100, 96)}, 2),
        # d expects only about 2 ones at the pooled rate, but holds 6
        ({"a": (200, 10), "b": (200, 10), "c": (200, 10), "d": (40, 6)}, 4),
    ],
)
def test_a_zero_one_group_needs_five_ones_and_five_zeros(csv_api, counts, tested):
    dataset = csv_api.upload(zero_one_groups(counts))["dataset_id"]
    check = of_kind(overview(csv_api, dataset), "multiple_comparisons")["g"]
    evidence = check["evidence"]
    assert (evidence["groups_tested"], evidence["groups_skipped"]) == (tested, 4 - tested)
    assert "groups" not in check["investigate"]["params"]  # a 0/1 metric compares every group


def test_the_rest_also_needs_five_ones_and_five_zeros(csv_api):
    # every one is in group a, so neither a's rest nor any other group can be tested
    counts = {"a": (60, 12), "b": (60, 0), "c": (60, 0), "d": (60, 0)}
    dataset = csv_api.upload(zero_one_groups(counts))["dataset_id"]
    assert of_kind(overview(csv_api, dataset), "multiple_comparisons") == {}


def test_groups_without_spread_are_not_tested(csv_api):
    values = [100.5] * 50 + [0.5] * 100
    groups = ["A"] * 50 + ["B"] * 50 + ["C"] * 50
    dataset = csv_api.upload(small_groups_table(values, groups))["dataset_id"]
    assert of_kind(overview(csv_api, dataset), "multiple_comparisons") == {}


def test_a_skew_title_does_not_contradict_mean_and_median(csv_api):
    values = [0.0] * 40 + [10.0] * 60 + [100.0]
    dataset = csv_api.upload(to_csv({"v": values}))["dataset_id"]
    check = of_kind(overview(csv_api, dataset), "skew")["v"]
    assert check["evidence"]["mean"] < check["evidence"]["median"]
    assert check["title"] == "v has a long tail of extreme values"


def test_timestamps_count_distinct_instants(csv_api):
    stamps = [f"2026-01-{i % 5 + 1:02d} 00:{i:02d}:00" for i in range(40)]
    body = csv_api.upload(to_csv({"at": stamps, "v": [1.5] * 40}))
    assert body["columns"][0]["n_unique"] == 40


def test_a_zoned_sentinel_past_the_calendar_is_missing(csv_api):
    text = (
        "at,v\n9999-12-31 23:00:00-05:00,1\n2026-03-05 00:10:00+00:00,2\n"
        "2026-03-06 00:10:00+00:00,2\n"
    )
    body = csv_api.upload(text)
    assert body["columns"][0]["n_missing"] == 1
    card = overview(csv_api, body["dataset_id"])["cards"][0]
    assert card["max"] == "2026-03-06"


@pytest.mark.parametrize(
    "values",
    [
        ["1e-200", "0.0"] * 40,  # squares underflow
        ["1e-170", *["0.0"] * 79],
        ["1e17", "100000000000000016"] * 40,  # a spread below double precision
        [f"{i % 5}e59" for i in range(80)],  # large but representable
    ],
)
def test_extreme_magnitudes_never_break_a_preset(csv_api, values):
    text = to_csv({"v": values, "h": [["a", "b", "c"][i % 3] for i in range(80)]})
    dataset = csv_api.upload(text)["dataset_id"]
    for check in overview(csv_api, dataset)["checks"]:
        if "No Stat Lab module" in check["message"]:
            assert_stands_in(csv_api, check)
        else:
            run_preset(csv_api, check["investigate"])
    body = {"filters": {"dataset": dataset}, "metric": "v", "trim_pct": 0}
    response = csv_api.client.post("/api/statlab/distribution", json=body)
    assert response.status_code in (200, 422), response.text
    if response.status_code == 200:
        assert None not in response.json()["summary"].values()


def test_every_preset_runs(shared_csv_api, lens):
    assert len(lens["checks"]) == 6
    for check in lens["checks"]:
        run_preset(shared_csv_api, check["investigate"])


def test_traditional_lens_has_no_checks(shared_csv_api, crafted, lens):
    plain = overview(shared_csv_api, crafted, "traditional")
    assert "checks" not in plain
    assert plain["cards"] == lens["cards"]


def test_every_sql_trace_re_executes(crafted, lens):
    with db_session(crafted) as conn:
        for entry in lens["sql"]:
            assert entry["sql"].count("?") == len(entry["params"]), entry["label"]
            assert conn.execute(entry["sql"], entry["params"]).fetchall(), entry["label"]
    assert lens["sql"][0]["label"] == "Column profile"


# --- Significant differences, binary metrics and awkward tables -----------------------------


def test_a_real_group_difference_warns(csv_api):
    columns = {
        "score": [(i % 7) + (30 if i % 4 == 3 else 0) + 0.5 for i in range(200)],
        "arm": [["a", "b", "c", "d"][i % 4] for i in range(200)],
    }
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    check = of_kind(overview(csv_api, dataset), "multiple_comparisons")["arm"]
    p = welch_each_against_rest(columns["arm"], columns["score"])
    q = benjamini_hochberg(list(p.values()))
    significant = sum(value <= 0.05 for value in q)
    assert significant >= 1 and check["severity"] == "warn"
    assert check["evidence"]["significant_after_bh"] == significant
    assert check["evidence"]["min_p_value"] == pytest.approx(p["d"])
    assert check["investigate"]["params"]["groups"][1] == "d"  # the group that stands out
    assert run_preset(csv_api, check["investigate"])["result"]["significant"]


def test_a_binary_metric_investigates_every_group_against_the_pool(csv_api):
    columns = {
        "won": [int(i % 10 == 0) for i in range(120)],
        "channel": ["web"] * 70 + ["phone"] * 40 + ["fax"] * 10,
    }
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    body = overview(csv_api, dataset)
    skew = of_kind(body, "skew")["won"]
    assert skew["title"] == "won is rarely 1" and "10.0%" in skew["message"]
    small = of_kind(body, "small_n")["channel"]
    assert small["investigate"]["params"] == {"metric": "won", "group_by": "channel"}
    result = run_preset(csv_api, small["investigate"])["result"]
    assert result["test"] == "bh_fdr_vs_pooled" and len(result["groups"]) == 3
    for check in body["checks"]:
        run_preset(csv_api, check["investigate"])


def test_a_binary_column_further_right_serves_the_small_value_preset(csv_api):
    columns = {
        "amount": [i % 13 + 0.5 for i in range(80)],
        "paid": [i % 2 for i in range(80)],
        "plan": ["basic"] * 70 + ["gold"] * 10,
    }
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    small = of_kind(overview(csv_api, dataset), "small_n")["plan"]
    assert small["investigate"]["params"] == {"metric": "paid", "group_by": "plan"}
    run_preset(csv_api, small["investigate"])


def test_without_numbers_the_presets_fall_back_to_the_row_count(csv_api):
    columns = {
        "when": [(START + dt.timedelta(days=i)).isoformat() for i in range(40)],
        "tag": [None] * 8 + ["x"] * 20 + ["y"] * 12,
    }
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    body = overview(csv_api, dataset)
    assert {c["kind"] for c in body["checks"]} == {"small_n", "missing"}
    for check in body["checks"]:
        assert check["investigate"]["params"] == {"metric": "rows", "freq": "D"}
        run_preset(csv_api, check["investigate"])


def test_many_values_show_the_top_ten_and_skip_small_n(csv_api):
    values = [f"v{i:03d}" for i in range(60) for _ in range(2)] + ["v000"] * 5
    dataset = csv_api.upload(to_csv({"code": values, "n": [i % 4 for i in range(125)]}))
    body = overview(csv_api, dataset["dataset_id"])
    card = body["cards"][0]
    assert card["n_unique"] == 60 and len(card["top"]) == 10
    assert card["top"][0] == {"value": "v000", "count": 7, "pct": 5.6}
    assert of_kind(body, "small_n") == {}


def test_constant_columns_and_booleans(csv_api):
    columns = {"k": [7] * 40, "ok": ["true", "false"] * 20}
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    cards = {c["column"]: c for c in overview(csv_api, dataset)["cards"]}
    assert cards["k"]["summary"]["sd"] == 0.0 and cards["k"]["summary"]["skew"] == 0.0
    assert len(cards["k"]["histogram"]["counts"]) == 10
    assert sum(cards["k"]["histogram"]["counts"]) == 40
    assert [t["value"] for t in cards["ok"]["top"]] == ["false", "true"]


def test_non_finite_and_absurd_numbers_are_missing(csv_api):
    dataset = csv_api.upload("v,t\n1.5,a\ninf,b\nnan,a\n1e200,b\n2.5,a\n")["dataset_id"]
    summary = overview(csv_api, dataset)["cards"][0]["summary"]
    assert (summary["n"], summary["n_missing"], summary["max"]) == (2, 3, 2.5)


def test_zoned_timestamps_are_dated_in_utc(csv_api):
    text = "at,v\n2026-03-01T23:30:00-02:00,1\n2026-03-05T00:10:00+00:00,2\n"
    dataset = csv_api.upload(text)["dataset_id"]
    card = overview(csv_api, dataset)["cards"][0]
    assert (card["min"], card["max"]) == ("2026-03-02", "2026-03-05")


@pytest.mark.parametrize(
    ("first", "last", "granularity"),
    [
        ("2026-01-01", "2026-01-05", "day"),
        ("2026-01-01", "2026-01-30", "day"),
        ("2026-01-01", "2026-03-11", "week"),  # 70 days: no choice gives 12 to 60 periods
        ("2026-01-01", "2026-04-10", "week"),
        ("2025-12-01", "2026-11-30", "month"),
        ("2016-01-01", "2026-12-31", "month"),
    ],
)
def test_granularity(first, last, granularity):
    assert (
        date_granularity(dt.date.fromisoformat(first), dt.date.fromisoformat(last)) == granularity
    )


def test_a_year_is_twelve_months_with_empty_ones_kept(csv_api):
    dates = ["2025-12-15", "2026-02-03", "2026-02-20", "2026-11-30"]
    dataset = csv_api.upload(to_csv({"d": dates, "v": [1, 2, 2, 3]}))["dataset_id"]
    card = overview(csv_api, dataset)["cards"][0]
    assert card["granularity"] == "month" and len(card["series"]) == 12
    assert [p["count"] for p in card["series"][:4]] == [1, 0, 2, 0]


# --- Shape against the fixtures -------------------------------------------------------------


def marketing_leads() -> str:
    """A table with the fixture's columns: 1,200 leads, a heavy-tailed deal value."""
    rng = np.random.default_rng(SEED)
    n = 1200
    sources = {"Webinar": 412, "Paid Search": 298, "Referral": 201, "Trade Show": 167}
    sources |= {"Cold Email": 104, "Partner": 14}
    source = [name for name, count in sources.items() for _ in range(count)] + [None] * 4
    regions = ["Northeast", "West", "Southeast", "Midwest", "Southwest", "Pacific NW"]
    value = np.round(rng.lognormal(7.8, 1.1, n), 2).tolist()
    for i in rng.choice(n, 37, replace=False):
        value[i] = None
    return to_csv(
        {
            "lead_id": list(range(1, n + 1)),
            "created_date": [
                (dt.date(2025, 12, 1) + dt.timedelta(days=int(d))).isoformat()
                for d in rng.integers(0, 365, n)
            ],
            "source": [source[i] for i in rng.permutation(n)],
            "region": [regions[i % 6] for i in rng.permutation(n)],
            "deal_value": value,
            "touchpoints": rng.binomial(13, 0.28, n).__add__(1).tolist(),
        }
    )


@pytest.fixture(scope="module")
def leads(shared_csv_api):
    return shared_csv_api.upload(marketing_leads(), "marketing_leads.csv")


def fixture(name: str):
    return json.loads((MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8"))


def test_overview_has_every_key_of_its_fixture(shared_csv_api, leads):
    expected = fixture("datasets-upload_7f3a9c-overview")
    actual = overview(shared_csv_api, leads["dataset_id"])
    for key, value in expected.items():
        if key not in ("cards", "checks"):
            assert_shape(value, actual[key], key)
    cards = {c["role"]: c for c in expected["cards"]}
    for card in actual["cards"]:
        assert_shape(cards[card["role"]], card, card["column"])
    assert [(c["column"], c["role"]) for c in actual["cards"]] == [
        ("created_date", "date"),
        ("source", "categorical"),
        ("region", "categorical"),
        ("deal_value", "numeric"),
        ("touchpoints", "numeric"),
    ]
    checks = {c["kind"]: c for c in expected["checks"]}
    assert {c["kind"] for c in actual["checks"]} == set(checks)
    for check in actual["checks"]:
        assert_shape(checks[check["kind"]], check, check["kind"])
        run_preset(shared_csv_api, check["investigate"])


def test_leads_overview_numbers(shared_csv_api, leads):
    body = overview(shared_csv_api, leads["dataset_id"])
    lines = marketing_leads().splitlines()[1:]
    rows = [line.split(",") for line in lines]
    values = np.array([float(r[4]) for r in rows if r[4]])
    deal = next(c for c in body["cards"] if c["column"] == "deal_value")["summary"]
    assert (deal["n"], deal["n_missing"]) == (1163, 37)
    assert deal["mean"] == pytest.approx(values.mean())
    assert deal["skew"] == pytest.approx(stats.skew(values))
    assert of_kind(body, "missing")["deal_value"]["evidence"] == {
        "n_missing": 37,
        "pct_missing": 3.08,
    }
    assert of_kind(body, "small_n")["source"]["evidence"] == {
        "value": "Partner",
        "n": 14,
        "n_small_values": 1,
    }
    created = next(c for c in body["cards"] if c["column"] == "created_date")
    assert created["granularity"] == "month"
    months = Counter(r[1][:7] for r in rows)
    assert [p["count"] for p in created["series"]] == [months[m] for m in sorted(months)]
    assert {"source", "region"} == set(of_kind(body, "multiple_comparisons"))


# --- Presets that lead somewhere ------------------------------------------------------------


def test_a_small_n_preset_picks_a_metric_that_varies_among_the_groups(csv_api):
    n = 200
    campaign = [None] * 20 + [f"c{i % 4}" for i in range(n - 25)] + ["rare"] * 5
    columns = {
        "amount": [i % 17 + 0.5 for i in range(n)],
        "is_wholesale": [int(c is None) for c in campaign],  # no success in any campaign
        "is_repeat": [i % 3 == 0 and 1 or 0 for i in range(n)],
        "campaign": campaign,
    }
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    preset = of_kind(overview(csv_api, dataset), "small_n")["campaign"]["investigate"]
    assert preset["params"] == {"metric": "is_repeat", "group_by": "campaign"}
    run_preset(csv_api, preset)


def test_a_missing_preset_also_picks_a_metric_that_varies_among_the_groups(csv_api):
    n = 200
    plan = [None] * 20 + [f"p{i % 3}" for i in range(n - 20)]
    columns = {
        "unassigned": [int(p is None) for p in plan],  # the first numeric column, 0 in every plan
        "renewed": [int(i % 4 == 0) for i in range(n)],
        "plan": plan,
    }
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    preset = of_kind(overview(csv_api, dataset), "missing")["plan"]["investigate"]
    assert preset["params"] == {"metric": "renewed", "group_by": "plan"}
    run_preset(csv_api, preset)


def test_a_small_n_preset_falls_back_to_a_continuous_metric(csv_api):
    n = 200
    campaign = [None] * 20 + [f"c{i % 4}" for i in range(n - 25)] + ["rare"] * 5
    columns = {
        "amount": [i % 17 + 0.5 for i in range(n)],
        "is_wholesale": [int(c is None) for c in campaign],
        "campaign": campaign,
    }
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    preset = of_kind(overview(csv_api, dataset), "small_n")["campaign"]["investigate"]
    assert preset["params"]["metric"] == "amount" and len(preset["params"]["groups"]) == 2
    run_preset(csv_api, preset)


def test_a_comparison_preset_avoids_two_constant_groups(csv_api):
    groups = ["a"] * 80 + ["b"] * 70 + ["c"] * 60 + ["d"] * 5
    values = [1.5] * 80 + [1.5] * 70 + [i % 9 + 0.5 for i in range(65)]
    dataset = csv_api.upload(to_csv({"v": values, "g": groups}))["dataset_id"]
    preset = of_kind(overview(csv_api, dataset), "small_n")["g"]["investigate"]
    assert "c" in preset["params"]["groups"]
    run_preset(csv_api, preset)


@pytest.mark.parametrize("span, freq", [(60, "D"), (7000, "W")])
def test_small_n_fires_on_a_table_without_numbers(csv_api, span, freq):
    days = [(START + dt.timedelta(days=i * (span - 1) // 99)).isoformat() for i in range(100)]
    columns = {"day": days, "team": ["red"] * 90 + ["blue"] * 10}
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    check = of_kind(overview(csv_api, dataset), "small_n")["team"]
    assert check["investigate"]["params"] == {"metric": "rows", "freq": freq}
    run_preset(csv_api, check["investigate"])


def assert_stands_in(api, check: dict) -> None:
    """The check says nothing can run, and its preset is refused cleanly."""
    assert "No Stat Lab module can take this further" in check["message"]
    preset = check["investigate"]
    assert preset["module"] == "distribution"
    body = preset["params"] | {"filters": preset["filters"]}
    response = api.client.post("/api/statlab/distribution", json=body)
    assert response.status_code == 400, response.text
    assert "numeric column" in response.json()["error"]["message"]


def test_small_n_and_missing_fire_on_a_text_only_table(csv_api):
    columns = {
        "team": ["red"] * 90 + ["blue"] * 10,
        "note": [None] * 20 + [f"n{i % 2}" for i in range(80)],
    }
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    checks = overview(csv_api, dataset)["checks"]
    assert [(c["kind"], c["column"]) for c in checks] == [("small_n", "team"), ("missing", "note")]
    assert checks[0]["evidence"] == {"value": "blue", "n": 10, "n_small_values": 1}
    assert checks[1]["evidence"] == {"n_missing": 20, "pct_missing": 20.0}
    for check in checks:
        assert_stands_in(csv_api, check)


def test_no_preset_points_past_the_last_forecastable_year(csv_api):
    days = [f"9999-{1 + i % 3:02d}-{1 + i % 28:02d}" for i in range(60)]
    columns = {"day": days, "team": ["red"] * 50 + ["blue"] * 10}
    dataset = csv_api.upload(to_csv(columns))["dataset_id"]
    check = of_kind(overview(csv_api, dataset), "small_n")["team"]
    assert_stands_in(csv_api, check)


def test_a_significant_comparison_on_a_skewed_metric_carries_a_caution(csv_api):
    groups = ["a", "b", "c"] * 100
    values = [  # every tenth value is large, and group b sits higher
        100.0 if i % 10 == 0 else 1.0 + i % 7 + (25 if g == "b" else 0)
        for i, g in enumerate(groups)
    ]
    dataset = csv_api.upload(to_csv({"v": values, "g": groups}))["dataset_id"]
    body = overview(csv_api, dataset)
    assert next(c for c in body["cards"] if c["column"] == "v")["summary"]["skew"] > 1
    check = of_kind(body, "multiple_comparisons")["g"]
    assert check["severity"] == "warn" and "p-values can be too small" in check["message"]
