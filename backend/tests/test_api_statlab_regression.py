"""Driver & Confounding endpoint on the seeded NovaCart data (API.md Wave 5 pin 7).

The numbers are the live T5 story: SAVE20 per order, adjusted for tenure and tier.
"""

import pytest

from app.schemas import RegressionResponse

PROMO = {
    "filters": {"dataset": "novacart"},
    "outcome": "net_margin",
    "predictors": ["promo"],
    "controls": ["tenure_days", "tier"],
    "family": "ols",
}


def regression(client, status: int = 200, **changes):
    response = client.post("/api/statlab/regression", json=PROMO | changes)
    assert response.status_code == status, response.text
    return response.json()


def sensitivity(payload) -> dict:
    return {row["kind"]: row for row in payload["sensitivity"]}


def test_default_promo_model_is_an_adjusted_association_with_diagnostics(api_client):
    payload = regression(api_client)
    RegressionResponse.model_validate(payload, strict=False)
    promo = next(c for c in payload["adjusted"] if c["term"] == "promo")
    assert promo["estimate"] == pytest.approx(-41.413, abs=0.001)  # trap number unchanged
    assert payload["wording"] == "adjusted association"
    assert payload["treatment"] == "promo"
    assert payload["interpretation"]["evidence_level"] == "adjusted_association"
    assert "Use the adjusted" not in payload["interpretation"]["executive"]["action"]
    assert "randomized holdout" in payload["interpretation"]["executive"]["action"]
    # Orders of one customer are not independent: errors are clustered by customer.
    assert payload["clustered_by"] == "customer_id"
    assert payload["interpretation"]["details"]["statistics"]["clusters"] == 3279
    assert (promo["ci_low"], promo["ci_high"]) == pytest.approx((-49.88, -32.95), abs=0.01)
    assert payload["outcome_basis"] == "per_order"
    assert payload["rows_dropped"] == 0
    assert payload["treatment_vif"] == pytest.approx(1.505, abs=0.001)
    assert [v["term"] for v in payload["vif"]] == ["promo", "tenure_days", "tier"]
    assert payload["e_value"]["estimate"] == pytest.approx(2.41, abs=0.01)
    assert payload["e_value"]["ci_limit"] == pytest.approx(2.14, abs=0.01)
    scaled = {c["term"]: c["estimate"] for c in payload["standardized"]}
    assert scaled["promo"] == promo["estimate"]
    assert scaled["tenure_days"] == pytest.approx(-7.13, abs=0.01)  # per 2 SD of tenure
    assert payload["control_warnings"] == []
    assert payload["exclude_segment"] is None


def test_sensitivity_rows_trace_the_estimate_to_six_wholesale_orders(api_client):
    payload = regression(api_client)
    rows = sensitivity(payload)
    assert list(rows) == ["main", "robust_huber", "without_wholesale", "per_customer"]
    assert rows["main"]["estimate"] == pytest.approx(-41.413, abs=0.001)
    assert rows["without_wholesale"]["estimate"] == pytest.approx(-32.564, abs=0.001)
    assert rows["without_wholesale"]["n"] == rows["main"]["n"] - 6
    assert rows["robust_huber"]["estimate"] == pytest.approx(-24.41, abs=0.01)
    # Per customer, zeros included: the code's users are buyers, so the sign flips back.
    assert rows["per_customer"]["estimate"] == pytest.approx(21.41, abs=0.01)
    assert rows["per_customer"]["ci_low"] < 0 < rows["per_customer"]["ci_high"]
    assert rows["per_customer"]["n"] == 4478
    influence = payload["influence"]
    assert influence["threshold"] == pytest.approx(4 / rows["main"]["n"])
    whales = influence["top_rows"][:6]
    assert all(row["outcome"] > 1000 for row in whales)  # the wholesale orders
    first_retail = influence["top_rows"][6]
    assert first_retail["outcome"] < 1000
    assert first_retail["cooks_d"] < 0.2 * whales[-1]["cooks_d"]
    warning = payload["plausibility_warning"]
    assert "−$41.4 per order" in warning
    assert "about $34.7 on the average SAVE20 order" in warning
    assert "without them it is −$32.6 per order" in warning
    checks = {a["name"]: a for a in payload["interpretation"]["details"]["assumptions"]}
    assert not checks["Every group can receive the treatment"]["passed"]
    assert checks["At least 30 clusters"]["passed"]
    labels = [entry["label"] for entry in payload["sql"]]
    assert "Regression frame: net_margin per customer" in labels


def test_excluding_wholesale_removes_the_implausible_size(api_client):
    payload = regression(api_client, exclude_segment="wholesale")
    promo = next(c for c in payload["adjusted"] if c["term"] == "promo")
    assert promo["estimate"] == pytest.approx(-32.564, abs=0.001)
    assert payload["exclude_segment"] == "wholesale"
    assert payload["plausibility_warning"] is None
    assert list(sensitivity(payload)) == ["main", "robust_huber", "per_customer"]
    assert sensitivity(payload)["per_customer"]["estimate"] == pytest.approx(49.73, abs=0.01)


def test_gross_revenue_shows_the_association_is_wholesale_leverage(api_client):
    payload = regression(api_client, outcome="gross_revenue")
    rows = sensitivity(payload)
    assert rows["main"]["estimate"] == pytest.approx(-40.19, abs=0.01)
    assert rows["without_wholesale"]["ci_low"] < 0 < rows["without_wholesale"]["ci_high"]
    assert "recorded before the discount" in payload["plausibility_warning"]


def test_per_customer_basis_includes_customers_who_did_not_buy(api_client):
    payload = regression(api_client, outcome_basis="per_customer")
    assert payload["outcome_basis"] == "per_customer"
    assert payload["fit"]["n"] == 4478
    assert payload["clustered_by"] is None  # one row per customer
    promo = next(c for c in payload["adjusted"] if c["term"] == "promo")
    assert promo["estimate"] == pytest.approx(21.41, abs=0.01)
    assert list(sensitivity(payload)) == ["main", "robust_huber", "without_wholesale"]
    assert "zeros included" in payload["interpretation"]["details"]["notes"]
    assert "SAVE20" in payload["interpretation"]["details"]["notes"]


@pytest.mark.parametrize("basis", ["per_order", "per_customer"])
def test_the_basis_note_names_save20_only_for_a_promo_driver(api_client, basis):
    payload = regression(
        api_client, predictors=["tenure_days"], controls=["tier"], outcome_basis=basis
    )
    notes = payload["interpretation"]["details"]["notes"]
    assert "Outcome:" in notes
    assert "SAVE20" not in notes and "the code" not in notes


def test_a_single_promo_order_is_not_made_significant_by_clustering(api_client):
    # stats-verifier's case: 68 Standard orders in one week, one of them SAVE20 (leverage 1).
    filters = {
        "dataset": "novacart",
        "tiers": ["Standard"],
        "date_from": "2026-02-05",
        "date_to": "2026-02-11",
    }
    payload = regression(api_client, filters=filters, controls=["tenure_days"])
    promo = next(c for c in payload["adjusted"] if c["term"] == "promo")
    assert payload["clustered_by"] is None
    assert promo["p_value"] > 0.05
    assert promo["ci_low"] < 0 < promo["ci_high"]


def test_post_treatment_controls_are_warned_about(api_client):
    payload = regression(api_client, control_roles={"tier": "post_treatment"})
    (warning,) = payload["control_warnings"]
    assert (warning["control"], warning["role"]) == ("tier", "post_treatment")
    assert warning["message"].startswith("Customer tier is marked as measured after")
    # The interpretation counts it as a failed assumption, so the caveat badge reflects it.
    checks = {a["name"]: a for a in payload["interpretation"]["details"]["assumptions"]}
    timing = checks["Every control measured before the treatment"]
    assert timing["passed"] is False
    assert "customer tier" in timing["note"]
    unmarked = regression(api_client)["interpretation"]["details"]["assumptions"]
    assert "Every control measured before the treatment" not in {a["name"] for a in unmarked}


@pytest.mark.parametrize(
    "changes",
    [
        {"control_roles": {"region": "post_treatment"}},  # not a control
        {"outcome_basis": "per_customer", "controls": ["channel"]},  # a session column
        {
            "outcome_basis": "per_customer",
            "outcome": "converted",
            "predictors": ["tier"],
            "controls": [],
            "family": "logit",
        },
        {
            "exclude_segment": "wholesale",
            "outcome": "converted",
            "predictors": ["tier"],
            "controls": [],
            "family": "logit",
        },
    ],
)
def test_options_outside_their_scope_are_bad_filters(api_client, changes):
    payload = regression(api_client, status=400, **changes)
    assert payload["error"]["code"] == "bad_filter"


def test_logit_reports_its_diagnostics_without_clustering(api_client):
    payload = regression(
        api_client, outcome="converted", predictors=["channel"], controls=["tier"], family="logit"
    )
    assert payload["treatment"].startswith("channel[")
    assert [row["kind"] for row in payload["sensitivity"]] == ["main"]
    assert payload["clustered_by"] is None and payload["influence"] is None
    assert "clusters" not in payload["interpretation"]["details"]["statistics"]
    assert payload["e_value"]["estimate"] >= 1
