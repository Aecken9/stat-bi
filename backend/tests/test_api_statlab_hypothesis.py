"""Live API tests for Wave 5 Hypothesis & A/B endpoint and upload cluster options."""

import numpy as np
import pytest

from app.schemas import HypothesisResponse, StatLabOptionsResponse
from app.services import SEED

NOVACART = {"dataset": "novacart"}


def post_hyp(client, body: dict, status: int = 200) -> dict:
    resp = client.post("/api/statlab/hypothesis", json=body)
    assert resp.status_code == status, resp.text
    payload = resp.json()
    if status == 200:
        HypothesisResponse.model_validate(payload)
    return payload


def test_novacart_oct_vs_nov_conversion_w5_fields(api_client, novacart):
    body = {
        "filters": NOVACART,
        "metric": "converted",
        "group_by": "month",
        "groups": ["2026-10", "2026-11"],
    }
    data = post_hyp(api_client, body)
    assert data["design"] == "before_after"
    assert data["clustered_by"] == "customer_id"
    assert data["result"]["test"] == "two_proportion_t_clustered"  # CCR #18
    assert data["continuous_method"] is None
    assert data["interpretation"]["evidence_level"] == "descriptive"

    # Observed power removed everywhere.
    assert "power" not in data["result"]
    assert "power" not in data["interpretation"]["details"]["statistics"]

    # Verdict, TOST, MDE, power_at_target, dollar_impact. Clustered by customer, so MDE and power
    # use effective n = n / deff (deff 1.035 Oct, 1.047 Nov): 2.08 pp / 16.0% instead of the
    # independent-rows 2.04 pp / 15.7%, and n_needed scales up from 72,114 to 75,064.
    verdict = data["verdict"]
    assert verdict["state"] == "inconclusive"
    assert verdict["threshold"] == 0.5
    assert verdict["unit"] == "pp"
    assert verdict["basis"] == "rate"
    assert verdict["estimate"] == pytest.approx(-0.7102, abs=1e-3)
    assert verdict["p_value"] == pytest.approx(0.3124, abs=1e-3)
    assert verdict["tost_p"] == pytest.approx(0.6175, abs=1e-3)
    assert "2.08 pp" in data["mde_text"]
    assert "16.0%" in data["mde_text"]
    assert data["mde_text"].endswith("accounting for repeat customers.")
    stats_out = data["interpretation"]["details"]["statistics"]
    assert stats_out["design_effect_a"] == pytest.approx(1.0350, abs=1e-3)
    assert stats_out["design_effect_b"] == pytest.approx(1.0469, abs=1e-3)
    # Cluster-robust statistic is t(G - 1): labelled t in details; result keeps z for the contract.
    assert "z" not in stats_out
    assert stats_out["t"] == pytest.approx(data["result"]["z"])
    assert "t" not in data["result"]

    pat = data["power_at_target"]
    assert pat["target"] == 0.5
    assert pat["unit"] == "pp"
    assert pat["power"] == pytest.approx(0.1061, abs=1e-3)
    assert pat["n_needed"] == 75064

    impact = data["dollar_impact"]
    assert impact["per_month"] == pytest.approx(-4192.97, abs=1.0)
    assert impact["ci_low"] < impact["per_month"] < impact["ci_high"]

    # Every SQL trace re-executes cleanly against governed views.
    assert len(data["sql"]) == 2
    for entry in data["sql"]:
        assert "vw_" in entry["sql"]
        assert entry["sql"].count("?") == len(entry["params"])
        assert novacart.execute(entry["sql"], entry["params"]).fetchall()


def test_novacart_continuous_methods_without_pretest_switching(api_client):
    base = {
        "filters": NOVACART,
        "metric": "gross_revenue",
        "group_by": "quarter",
        "groups": ["2026-Q2", "2026-Q3"],
    }
    # 1. Default = welch_bca (mean difference +$22.54, default $5 threshold, clustered by customer).
    welch = post_hyp(api_client, base)
    assert welch["design"] == "before_after"
    assert welch["continuous_method"] == "welch_bca"
    assert welch["clustered_by"] == "customer_id"
    assert welch["result"]["test"] == "welch_t"
    assert welch["result"]["diff"] == pytest.approx(22.545, abs=0.01)
    assert welch["verdict"]["threshold"] == 5.0
    assert welch["verdict"]["unit"] == "usd"
    assert welch["dollar_impact"] is not None
    # Q3 spans 3 months -> monthly orders = 1964 / 3.
    assert welch["dollar_impact"]["per_month"] == pytest.approx(
        welch["result"]["diff"] * (1964 / 3), abs=1e-4
    )

    # 2. Explicit quantile (median difference -$3.70, no dollar_impact).
    quant = post_hyp(api_client, base | {"continuous_method": "quantile", "threshold": 5.0})
    assert quant["continuous_method"] == "quantile"
    assert quant["result"]["test"] == "quantile_diff"
    assert quant["result"]["diff"] == pytest.approx(-3.70, abs=0.01)
    assert quant["verdict"]["basis"] == "median"
    assert quant["dollar_impact"] is None

    # 3. Explicit mann_whitney (stochastic dominance, not medians).
    mw = post_hyp(api_client, base | {"continuous_method": "mann_whitney"})
    assert mw["continuous_method"] == "mann_whitney"
    assert mw["result"]["test"] == "mann_whitney_u"
    assert mw["result"]["estimand"] == "stochastic_dominance"
    assert mw["verdict"]["threshold"] is None
    assert mw["verdict"]["tost_p"] is None
    assert mw["dollar_impact"] is None
    assert "not medians" in mw["interpretation"]["executive"]["takeaway"].lower()


def test_novacart_observational_groups_and_all_groups_form(api_client):
    obs = post_hyp(
        api_client,
        {
            "filters": NOVACART,
            "metric": "checkout_latency_ms",
            "group_by": "device",
            "groups": ["desktop", "mobile"],
        },
    )
    assert obs["design"] == "observational_groups"
    assert obs["verdict"]["threshold"] is None
    assert obs["verdict"]["unit"] == "ms"
    assert obs["dollar_impact"] is None
    assert obs["power_at_target"] is None

    # All-groups BH-FDR form has verdict: null and evidence_level: descriptive.
    pooled = post_hyp(
        api_client,
        {"filters": NOVACART, "metric": "converted", "group_by": "campaign_name"},
    )
    assert pooled["design"] == "observational_groups"
    assert pooled["verdict"] is None
    assert pooled["power_at_target"] is None
    assert pooled["dollar_impact"] is None
    assert pooled["interpretation"]["evidence_level"] == "descriptive"


def test_novacart_validation_rejects_bad_wave5_params(api_client):
    base = {
        "filters": NOVACART,
        "metric": "converted",
        "group_by": "month",
        "groups": ["2026-10", "2026-11"],
    }
    # continuous_method on binary metric -> 400 bad_filter
    err1 = post_hyp(api_client, base | {"continuous_method": "quantile"}, status=400)
    assert err1["error"]["code"] == "bad_filter"
    # threshold >= 100 on binary metric -> 400 bad_filter
    err2 = post_hyp(api_client, base | {"threshold": 100.0}, status=400)
    assert err2["error"]["code"] == "bad_filter"
    # unknown cluster_by on NovaCart -> 400 bad_filter
    err3 = post_hyp(api_client, base | {"cluster_by": "session_id"}, status=400)
    assert err3["error"]["code"] == "bad_filter"


def test_upload_options_cluster_columns_and_clustered_hypothesis(csv_api):
    rng = np.random.default_rng(SEED)
    # 80 repeated customers (5 rows each) across two plans + unique row_id.
    n_cust = 80
    rows = []
    for c in range(n_cust):
        plan = "A" if c < 40 else "B"
        base_rate = 0.25 if plan == "A" else 0.45
        cust_p = float(np.clip(rng.normal(base_rate, 0.15), 0.05, 0.95))
        for k in range(5):
            row_id = c * 5 + k + 1
            conv = int(rng.random() < cust_p)
            spend = round(float(rng.normal(100 + (20 if plan == "B" else 0), 15)), 2)
            rows.append(f"{row_id},cust_{c:03d},{plan},{conv},{spend}")
    csv_text = "row_id,customer_id,plan,converted,spend\n" + "\n".join(rows) + "\n"
    dataset = csv_api.upload(csv_text, "clustered.csv")["dataset_id"]

    opt_resp = csv_api.client.get(f"/api/statlab/options/{dataset}")
    assert opt_resp.status_code == 200
    opts = StatLabOptionsResponse.model_validate(opt_resp.json())
    assert opts.hypothesis.cluster_columns == ["row_id", "customer_id"]

    # Unclustered upload test: threshold None by default, clustered_by None.
    unclustered = post_hyp(
        csv_api.client,
        {
            "filters": {"dataset": dataset},
            "metric": "converted",
            "group_by": "plan",
            "groups": ["A", "B"],
        },
    )
    assert unclustered["clustered_by"] is None
    assert unclustered["result"]["test"] == "two_proportion_z"
    assert unclustered["verdict"]["threshold"] is None
    assert unclustered["dollar_impact"] is None

    # Clustered by customer_id with custom threshold -> wider CI & TOST reported.
    clustered = post_hyp(
        csv_api.client,
        {
            "filters": {"dataset": dataset},
            "metric": "converted",
            "group_by": "plan",
            "groups": ["A", "B"],
            "cluster_by": "customer_id",
            "threshold": 5.0,
        },
    )
    assert clustered["clustered_by"] == "customer_id"
    assert clustered["result"]["test"] == "two_proportion_t_clustered"
    assert clustered["verdict"]["threshold"] == 5.0
    assert clustered["verdict"]["tost_p"] is not None
    assert clustered["power_at_target"] is not None
    w_c = clustered["result"]["ci_high"] - clustered["result"]["ci_low"]
    w_u = unclustered["result"]["ci_high"] - unclustered["result"]["ci_low"]
    assert w_c > w_u

    # Unknown cluster_by rejected with 400 bad_filter.
    bad = post_hyp(
        csv_api.client,
        {
            "filters": {"dataset": dataset},
            "metric": "converted",
            "group_by": "plan",
            "groups": ["A", "B"],
            "cluster_by": "plan",
        },
        status=400,
    )
    assert bad["error"]["code"] == "bad_filter"


def test_upload_date_part_sets_before_after(csv_api):
    rng = np.random.default_rng(SEED + 3)
    rows = []
    for m_idx, month in enumerate(["2026-01", "2026-02"]):
        for day in range(1, 21):
            for _ in range(3):
                val = int(rng.random() < (0.30 if m_idx == 0 else 0.35))
                rows.append(f"{month}-{day:02d},{val}")
    dataset = csv_api.upload("event_date,converted\n" + "\n".join(rows) + "\n", "dates.csv")[
        "dataset_id"
    ]
    res = post_hyp(
        csv_api.client,
        {
            "filters": {"dataset": dataset},
            "metric": "converted",
            "group_by": "event_date:month",
            "groups": ["2026-01", "2026-02"],
        },
    )
    assert res["design"] == "before_after"
    assert res["interpretation"]["evidence_level"] == "descriptive"
    assert "two independent groups" not in res["result"]["reason"].lower()


def test_novacart_net_margin_dollar_impact(api_client):
    margin = post_hyp(
        api_client,
        {
            "filters": NOVACART,
            "metric": "net_margin",
            "group_by": "quarter",
            "groups": ["2026-Q2", "2026-Q3"],
        },
    )
    assert margin["design"] == "before_after"
    assert margin["dollar_impact"] is not None
    assert margin["dollar_impact"]["per_month"] == pytest.approx(
        margin["result"]["diff"] * (1964 / 3), abs=1e-4
    )
