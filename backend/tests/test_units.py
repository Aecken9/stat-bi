"""Interpretation prose writes NovaCart's money and latency with their units."""

import re

import pytest

from app.schemas import Coef
from app.services.distributions import describe
from app.services.hypothesis import _group_words
from app.services.interpret import format_change, format_number
from app.services.modeling import _effect_text, _listed

NOVACART = {"dataset": "novacart"}


@pytest.mark.parametrize(
    "value, unit, text",
    [
        (150.2, "usd", "$150"),
        (89.6, "usd", "$89.60"),
        (66335.75, "usd", "$66,336"),
        (-40.0, "usd", "-$40.00"),
        (0.0, "usd", "$0.00"),
        (850.4, "ms", "850 ms"),
        (12.345, "pct", "12.3%"),
        (150.2, None, "150"),
        (float("nan"), "usd", "n/a"),
        (None, "ms", "n/a"),
    ],
)
def test_numbers_carry_their_unit(value, unit, text):
    assert format_number(value, unit) == text


def test_a_difference_between_percentages_is_in_points():
    assert format_change(1.25, "pct") == "1.25 points"
    assert format_change(170.4, "ms") == "170 ms"


def takeaway(api_client, module: str, **params) -> str:
    body = params | {"filters": NOVACART}
    response = api_client.post(f"/api/statlab/{module}", json=body)
    assert response.status_code == 200, response.text
    return response.json()["interpretation"]["executive"]["takeaway"]


def bare_numbers(text: str) -> list[str]:
    """Amounts written without a currency sign, ignoring dates, counts and percentages."""
    return re.findall(r"(?:Mean|median|trimmed mean) (?!\$|-\$)[\d,.]+", text)


def test_distribution_takeaway_is_in_dollars_or_milliseconds(api_client):
    money = takeaway(api_client, "distribution", metric="gross_revenue", trim_pct=1)
    assert money.count("$") == 3 and not bare_numbers(money)
    latency = takeaway(api_client, "distribution", metric="checkout_latency_ms", trim_pct=1)
    assert latency.count(" ms") == 3 and "$" not in latency


def test_time_series_takeaway_names_the_unit(api_client):
    latency = takeaway(api_client, "timeseries", metric="checkout_latency_ms", freq="D")
    assert re.search(r"level rose by [\d,.]+ ms", latency), latency
    assert re.search(r"forecast is [\d,.]+ ms", latency), latency
    sessions = takeaway(api_client, "timeseries", metric="sessions", freq="D")
    assert "$" not in sessions and " ms" not in sessions
    rate = takeaway(api_client, "timeseries", metric="conversion_pct", freq="D")
    assert re.search(r"forecast is [\d.]+%", rate), rate


def test_comparison_and_regression_takeaways_are_in_dollars(api_client):
    compared = takeaway(
        api_client, "hypothesis", metric="net_margin", group_by="promo", groups=["none", "SAVE20"]
    )
    assert "$" in compared, compared
    model = takeaway(
        api_client,
        "regression",
        outcome="net_margin",
        predictors=["promo"],
        controls=["tenure_days", "tier"],
        family="ols",
    )
    assert re.match(r"Unadjusted, promo shows \+\$\d", model), model
    assert re.search(r"it shows -\$\d", model), model


def test_regression_prose_names_novacart_columns_in_words(api_client):
    body = {
        "filters": {"dataset": "novacart"},
        "outcome": "net_margin",
        "predictors": ["promo"],
        "controls": ["tenure_days"],
        "family": "ols",
    }
    interpretation = api_client.post("/api/statlab/regression", json=body).json()["interpretation"]
    executive = interpretation["executive"]
    assert "lower net margin once customer tenure is held equal" in executive["headline"]
    assert "Holding customer tenure equal" in executive["takeaway"]
    assert "_" not in executive["headline"] + executive["takeaway"]
    # The formula keeps the column names, so it can be matched to the SQL.
    assert interpretation["details"]["test"] == "OLS: net_margin ~ promo + tenure_days"


@pytest.mark.parametrize(
    "estimate, text",
    [
        (-41.4132, "-$41.41"),
        (6.4657, "+$6.47"),
        (1234.5, "+$1,234.50"),
        (0.0999999, "+$0.10"),
        (-0.0021, "-$0.0021"),
        (0.0, "+$0.00"),
    ],
)
def test_a_dollar_effect_keeps_its_sign_and_size(estimate, text):
    coef = Coef(term="promo", estimate=estimate, ci_low=estimate, ci_high=estimate, p_value=0.5)
    assert _effect_text(coef, "ols", "usd") == text


@pytest.mark.parametrize(
    "words, text",
    [([], ""), (["a"], "a"), (["a", "b"], "a and b"), (["a", "b", "c"], "a, b and c")],
)
def test_controls_are_listed_in_words(words, text):
    assert _listed(words) == text


def test_a_flag_column_is_read_as_a_rate():
    executive = describe([1.0] * 62 + [0.0] * 338, 0).interpretation.executive
    assert executive.headline == "15.5% of values are 1 (62 of 400)"
    assert "trimmed mean" not in executive.takeaway


@pytest.mark.parametrize(
    "name, words", [("none", 'the "none" group'), ("SAVE20", "SAVE20"), ("Nonesuch", "Nonesuch")]
)
def test_a_group_called_none_is_named_as_a_group(name, words):
    assert _group_words(name) == words


@pytest.mark.parametrize(
    "ones, zeros, share",
    [(9999, 1, ">99.9%"), (1, 2999, "<0.1%"), (999, 1, "99.9%"), (1, 999, "0.1%")],
)
def test_a_mixed_flag_column_never_reads_as_all_or_none(ones, zeros, share):
    headline = describe([1.0] * ones + [0.0] * zeros).interpretation.executive.headline
    assert headline.startswith(f"{share} of values are 1")
