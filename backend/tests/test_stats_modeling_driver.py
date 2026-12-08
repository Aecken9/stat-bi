"""Driver & Confounding diagnostics (API.md Wave 5 pin 7, docs/stats-audit.md section 4.2)."""

import math

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm
import statsmodels.formula.api as smf
from statsmodels.stats.outliers_influence import OLSInfluence

from app.services.modeling import (
    RANDOMIZED_HOLDOUT,
    TREATMENT_VIF_WARN,
    control_warnings,
    naive_vs_adjusted,
    promo_plausibility,
)


def promo_frame(n: int = 4000, seed: int = 11) -> pd.DataFrame:
    """Promos go mostly to VIPs, who earn far more; the true promo effect is -30."""
    rng = np.random.default_rng(seed)
    tier = rng.choice(["Standard", "Plus", "VIP"], n, p=[0.7, 0.2, 0.1])
    share = pd.Series(tier).map({"Standard": 0.07, "Plus": 0.16, "VIP": 0.6}).to_numpy()
    promo = rng.random(n) < share
    tenure = rng.integers(0, 900, n)
    base = pd.Series(tier).map({"Standard": 40.0, "Plus": 50.0, "VIP": 140.0}).to_numpy()
    margin = base + 0.01 * tenure - 30 * promo + rng.normal(0, 15, n)
    customer = rng.integers(0, n // 4, n)  # about four orders per customer
    return pd.DataFrame(
        {
            "net_margin": margin,
            "promo": promo,
            "tenure_days": tenure,
            "tier": tier,
            "customer": customer,
        }
    )


def fit(df: pd.DataFrame, **kwargs):
    return naive_vs_adjusted(df, "net_margin", "promo", ["tenure_days", "tier"], **kwargs)


# --- Wording (D16) --------------------------------------------------------------------------


def test_the_model_speaks_of_an_adjusted_association_and_a_randomized_holdout():
    result = fit(promo_frame())
    executive = result.interpretation.executive
    assert result.interpretation.evidence_level == "adjusted_association"
    assert "Use the adjusted" not in executive.action
    assert "effect" not in executive.headline
    assert RANDOMIZED_HOLDOUT in executive.action
    assert result.interpretation.details.notes.startswith("Adjusted association, not a measured")


# --- VIF, GVIF and overlap ------------------------------------------------------------------


def test_factor_vif_is_gvif_to_the_power_one_over_df():
    df = promo_frame()
    result = fit(df)
    x = pd.DataFrame(
        {
            "promo": df["promo"].astype(float),
            "tenure_days": df["tenure_days"].astype(float),
            "plus": (df["tier"] == "Plus").astype(float),
            "vip": (df["tier"] == "VIP").astype(float),
        }
    )
    r = np.corrcoef(x.to_numpy(), rowvar=False)
    gvif = np.linalg.det(r[:2, :2]) * np.linalg.det(r[2:, 2:]) / np.linalg.det(r)
    vifs = {v.term: v.vif for v in result.vif}
    assert vifs["tier"] == pytest.approx(gvif ** (1 / 2), rel=1e-9)
    # A one-column input keeps the classical VIF, 1 / (1 - R2) of it on the other inputs.
    r2 = smf.ols("promo ~ tenure_days + C(tier)", data=df.assign(promo=df.promo * 1.0)).fit()
    assert vifs["promo"] == pytest.approx(1 / (1 - r2.rsquared), rel=1e-9)
    assert result.treatment_vif == vifs["promo"]
    assert result.interpretation.details.statistics["treatment_vif"] == vifs["promo"]


def test_treatment_overlap_check_reports_the_share_the_controls_explain():
    rng = np.random.default_rng(2)
    c = rng.normal(size=2000)
    x = c + rng.normal(scale=0.6, size=2000)  # R2 of x on c is 1 / 1.36 = 0.735
    df = pd.DataFrame({"y": x + c + rng.normal(size=2000), "x": x, "c": c})
    result = naive_vs_adjusted(df, "y", "x", ["c"])
    expected = 1 / (1 - np.corrcoef(x, c)[0, 1] ** 2)
    assert result.treatment_vif == pytest.approx(expected)
    assert result.treatment_vif > TREATMENT_VIF_WARN
    check = next(
        a for a in result.interpretation.details.assumptions if a.name.startswith("Treatment")
    )
    assert not check.passed
    assert f"explain {100 * (1 - 1 / expected):.0f}%" in check.note


# --- Standard errors ------------------------------------------------------------------------


def test_customer_clustered_errors_match_statsmodels():
    df = promo_frame()
    result = fit(df, clusters=df["customer"].tolist(), cluster_name="customer")
    reference = smf.ols("net_margin ~ promo + tenure_days + C(tier)", data=df).fit(
        cov_type="cluster", cov_kwds={"groups": df["customer"]}, use_t=True
    )
    promo = result.treatment
    assert promo.estimate == pytest.approx(reference.params["promo[T.True]"])
    assert promo.p_value == pytest.approx(reference.pvalues["promo[T.True]"], rel=1e-6)
    assert (promo.ci_low, promo.ci_high) == pytest.approx(
        tuple(reference.conf_int().loc["promo[T.True]"])
    )
    assert result.clustered and result.n_clusters == df["customer"].nunique()
    assert "customer-clustered" in result.interpretation.details.notes


def test_a_treatment_resting_on_one_row_keeps_classical_errors_even_when_clustered():
    # One promo order: it is fitted exactly (leverage 1), so its residual is 0 and any
    # sandwich, clustered or not, would ignore its noise (stats-verifier BLOCKER).
    rng = np.random.default_rng(8)
    df = pd.DataFrame({"y": rng.normal(50, 15, 68), "c": rng.normal(size=68)})
    df["x"] = 0.0
    df.loc[0, "x"] = 1.0
    df.loc[0, "y"] = 15.0
    result = naive_vs_adjusted(df, "y", "x", ["c"], clusters=list(range(68)))
    classical = smf.ols("y ~ x + c", data=df).fit()
    assert not result.clustered and result.n_clusters is None
    assert result.treatment.p_value == pytest.approx(classical.pvalues["x"])
    variance = next(
        a for a in result.interpretation.details.assumptions if a.name == "Homoscedastic residuals"
    )
    assert "classical standard errors are used and are not reliable" in variance.note


def test_few_clusters_are_flagged():
    df = promo_frame(400)
    result = fit(df, clusters=(df.index % 12).tolist(), cluster_name="customer")
    check = next(
        a for a in result.interpretation.details.assumptions if a.name == "At least 30 clusters"
    )
    assert not check.passed and check.note.startswith("12 customer clusters")


def test_missing_cluster_ids_are_clusters_of_one():
    df = promo_frame(600)
    ids = [None if i % 3 == 0 else int(c) for i, c in enumerate(df["customer"])]
    groups = [f"solo{i}" if v is None else str(v) for i, v in enumerate(ids)]
    result = fit(df, clusters=ids)
    reference = smf.ols("net_margin ~ promo + tenure_days + C(tier)", data=df).fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(pd.Series(groups))[0]}, use_t=True
    )
    assert result.treatment.p_value == pytest.approx(reference.pvalues["promo[T.True]"], rel=1e-6)
    assert result.n_clusters == len(set(groups))


# --- Standardized coefficients ---------------------------------------------------------------


def test_numeric_inputs_are_standardized_per_two_sd_and_binaries_are_not():
    df = promo_frame()
    result = fit(df)
    raw = {c.term: c for c in result.adjusted}
    scaled = {c.term: c for c in result.standardized}
    two_sd = 2 * df["tenure_days"].std(ddof=1)
    assert scaled["tenure_days"].estimate == pytest.approx(raw["tenure_days"].estimate * two_sd)
    assert scaled["tenure_days"].ci_high == pytest.approx(raw["tenure_days"].ci_high * two_sd)
    assert scaled["tenure_days"].p_value == raw["tenure_days"].p_value
    # Refit with tenure divided by 2 SD: the same coefficient.
    refit = smf.ols(
        "net_margin ~ promo + z + C(tier)", data=df.assign(z=df["tenure_days"] / two_sd)
    ).fit()
    assert scaled["tenure_days"].estimate == pytest.approx(refit.params["z"])
    for term in ("Intercept", "promo", "tier[Plus]", "tier[VIP]"):
        assert scaled[term] == raw[term]


# --- E-value --------------------------------------------------------------------------------


def test_e_value_of_an_ols_coefficient_follows_vanderweele_and_ding():
    df = promo_frame()
    result = fit(df)
    promo = result.treatment
    sd = df["net_margin"].std(ddof=1)

    def e(estimate: float) -> float:
        rr = math.exp(0.91 * estimate / sd)
        rr = 1 / rr if rr < 1 else rr
        return rr + math.sqrt(rr * (rr - 1))

    assert result.e_value.estimate == pytest.approx(e(promo.estimate))
    assert result.e_value.ci_limit == pytest.approx(e(promo.ci_high))  # the limit nearer 0
    assert 1 < result.e_value.ci_limit < result.e_value.estimate


def test_e_value_is_one_when_the_interval_spans_the_null():
    rng = np.random.default_rng(4)
    noise = pd.DataFrame(rng.normal(size=(300, 3)), columns=["y", "x", "c"])
    result = naive_vs_adjusted(noise, "y", "x", ["c"])
    assert result.treatment.ci_low < 0 < result.treatment.ci_high
    assert result.e_value.ci_limit == 1.0


def test_e_value_is_null_when_a_tiny_scale_predictor_overflows_it():
    # A coefficient of 1e6 on an outcome with SD ~3 gives d ~ 3e5: exp(0.91 d) overflows.
    rng = np.random.default_rng(7)
    x = rng.uniform(0, 1e-4, 500)
    frame = pd.DataFrame({"y": 1e6 * x + rng.normal(0, 1, 500), "x": x})
    result = naive_vs_adjusted(frame, "y", "x", [])
    assert result.treatment.estimate == pytest.approx(1e6, rel=0.05)
    assert result.e_value is None


def test_e_value_of_a_logit_uses_the_square_root_of_a_common_odds_ratio():
    x = np.r_[np.zeros(100), np.ones(100)]
    y = np.r_[np.ones(20), np.zeros(80), np.ones(50), np.zeros(50)]  # OR 4, 35% events
    result = naive_vs_adjusted(pd.DataFrame({"y": y, "x": x}), "y", "x", [], family="logit")
    assert result.e_value.estimate == pytest.approx(2 + math.sqrt(2))  # RR = sqrt(4) = 2
    assert result.influence is None and result.huber is None


# --- Influence and the robust refit ---------------------------------------------------------


def test_cooks_distance_names_the_planted_whale_rows():
    df = promo_frame(1000)
    df.loc[[10, 500], "net_margin"] = 3000.0  # two wholesale-like orders, no promo
    df.loc[[10, 500], "promo"] = False
    df["tenure_days"] = df["tenure_days"].astype(float)
    df.loc[3, "tenure_days"] = np.nan  # dropped: ids must follow the kept rows
    ids = [f"order-{i}" for i in range(len(df))]
    result = fit(df, row_ids=ids)
    top = result.influence.top_rows
    assert {top[0].row_id, top[1].row_id} == {"order-10", "order-500"}
    assert result.influence.threshold == pytest.approx(4 / 999)
    complete = df.drop(index=3)
    reference = OLSInfluence(
        smf.ols("net_margin ~ promo + tenure_days + C(tier)", data=complete).fit()
    ).cooks_distance[0]
    assert result.influence.max_cooks_d == pytest.approx(reference.max())
    assert [r.cooks_d for r in top] == sorted((r.cooks_d for r in top), reverse=True)
    assert top[0].outcome == 3000.0


def test_huber_refit_matches_statsmodels_and_resists_the_whales():
    df = promo_frame(1000)
    df.loc[df.index[:5], ["net_margin", "promo"]] = [4000.0, False]
    result = fit(df, huber=True)
    x = sm.add_constant(
        pd.DataFrame(
            {
                "promo": df["promo"].astype(float),
                "tenure_days": df["tenure_days"].astype(float),
                "plus": (df["tier"] == "Plus").astype(float),
                "vip": (df["tier"] == "VIP").astype(float),
            }
        )
    )
    reference = sm.RLM(df["net_margin"], x, M=sm.robust.norms.HuberT()).fit()
    assert result.huber.estimate == pytest.approx(reference.params["promo"], rel=1e-6)
    assert result.huber.p_value == pytest.approx(reference.pvalues["promo"], rel=1e-4)
    assert abs(result.huber.estimate + 30) < abs(result.treatment.estimate + 30)
    row = result.sensitivity_row("main", "OLS")
    assert (row.kind, row.estimate, row.n) == ("main", result.treatment.estimate, 1000)


# --- Control roles and plausibility ---------------------------------------------------------


def test_only_post_treatment_controls_are_warned_about():
    warnings = control_warnings(
        {"tier": "post_treatment", "tenure_days": "pre_treatment"},
        ["tenure_days", "tier"],
        {"tier": "customer tier"},
    )
    assert [(w.control, w.role) for w in warnings] == [("tier", "post_treatment")]
    assert warnings[0].message.startswith("Customer tier is marked as measured after")
    assert control_warnings(None, ["tier"]) == []
    with pytest.raises(ValueError, match="not controls: region"):
        control_warnings({"region": "post_treatment"}, ["tier"])


def test_plausibility_warning_compares_the_association_with_the_face_value():
    assert promo_plausibility(-30.0, 34.7, per="order") is None
    text = promo_plausibility(-41.413, 34.73, per="order", without_wholesale=-32.564, n_wholesale=6)
    assert "(−$41.4 per order)" in text
    assert "about $34.7 on the average SAVE20 order" in text
    assert "6 wholesale orders carry the most influence" in text
    assert "−$32.6 per order" in text
    gross = promo_plausibility(-40.2, 34.7, per="order", before_discount=True)
    assert "recorded before the discount" in gross
    assert "average SAVE20 customer" in promo_plausibility(-90.0, 78.8, per="customer")
    # Only a cost is checked against the discount: a gain may come from larger baskets.
    assert promo_plausibility(50.0, 34.7, per="order") is None
