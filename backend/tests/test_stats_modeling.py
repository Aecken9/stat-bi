"""Confounding regression, Kitagawa decomposition and empirical Bayes shrinkage."""

import math

import numpy as np
import pandas as pd
import pytest
import statsmodels.formula.api as smf
from scipy import optimize, stats

from app.schemas import RegressionResponse
from app.services import InsufficientDataError
from app.services.modeling import (
    _log_rising_excess,
    eb_beta_binomial_shrink,
    kitagawa_decomposition,
    naive_vs_adjusted,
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
    return pd.DataFrame({"net_margin": margin, "promo": promo, "tenure_days": tenure, "tier": tier})


# --- Regression -----------------------------------------------------------------------------


def test_ols_reveals_the_confounded_promo():
    df = promo_frame()
    result = naive_vs_adjusted(df, "net_margin", "promo", ["tenure_days", "tier"])
    naive = {c.term: c for c in result.naive}
    adjusted = {c.term: c for c in result.adjusted}
    means = df.groupby("promo")["net_margin"].mean()
    assert naive["promo"].estimate == pytest.approx(means[True] - means[False])
    assert naive["promo"].estimate > 0 > adjusted["promo"].estimate
    assert adjusted["promo"].estimate == pytest.approx(-30, abs=2.5)
    assert adjusted["tier[VIP]"].estimate == pytest.approx(100, abs=2)
    assert [c.term for c in result.adjusted] == [
        "Intercept", "promo", "tenure_days", "tier[Plus]", "tier[VIP]",
    ]  # fmt: skip

    reference = smf.ols(
        'net_margin ~ promo.astype(int) + tenure_days + C(tier, Treatment("Standard"))', data=df
    ).fit()
    assert adjusted["promo"].estimate == pytest.approx(reference.params.iloc[-2])
    assert adjusted["promo"].p_value == pytest.approx(reference.pvalues.iloc[-2])
    assert result.fit.r2 == pytest.approx(reference.rsquared)
    assert result.fit.auc is None and result.fit.n == len(df)
    assert (adjusted["promo"].ci_low, adjusted["promo"].ci_high) == pytest.approx(
        tuple(reference.conf_int().iloc[-2])
    )
    # One VIF per input: tier's two dummies count once, as GVIF^(1/df).
    assert [v.term for v in result.vif] == ["promo", "tenure_days", "tier"]
    assert all(v.vif < 5 for v in result.vif)
    assert result.primary_term == "promo"
    headline = result.interpretation.executive.headline
    assert "associated with lower net_margin once" in headline
    assert headline.endswith("the reverse of the raw gap")
    assert len(result.residuals.fitted) == len(result.residuals.resid) == 500
    stats_ = result.interpretation.details.statistics
    assert stats_["hc3_p_value"] < 0.001 and 0 <= stats_["breusch_pagan_p"] <= 1
    RegressionResponse(
        naive=result.naive,
        adjusted=result.adjusted,
        fit=result.fit,
        vif=result.vif,
        interpretation=result.interpretation,
        charts={},
        sql=[],
    ).model_dump_json()


def test_vif_matches_the_two_predictor_formula():
    rng = np.random.default_rng(5)
    x = rng.normal(size=300)
    z = 0.8 * x + rng.normal(scale=0.6, size=300)
    df = pd.DataFrame({"y": x + z + rng.normal(size=300), "x": x, "z": z})
    result = naive_vs_adjusted(df, "y", "x", ["z"])
    expected = 1 / (1 - np.corrcoef(x, z)[0, 1] ** 2)
    assert [v.vif for v in result.vif] == pytest.approx([expected, expected])


def test_logit_matches_the_log_odds_ratio_of_a_2x2_table():
    x = np.r_[np.zeros(100), np.ones(100)]
    y = np.r_[np.ones(20), np.zeros(80), np.ones(50), np.zeros(50)]
    result = naive_vs_adjusted(pd.DataFrame({"y": y, "x": x}), "y", "x", [], family="logit")
    slope = result.adjusted[1]
    se = math.sqrt(1 / 20 + 1 / 80 + 1 / 50 + 1 / 50)
    assert slope.estimate == pytest.approx(math.log(4))
    assert (slope.ci_low, slope.ci_high) == pytest.approx(
        (math.log(4) - 1.959964 * se, math.log(4) + 1.959964 * se), abs=1e-5
    )
    assert slope.p_value == pytest.approx(2 * stats.norm.sf(math.log(4) / se), rel=1e-5)
    assert result.fit.auc == pytest.approx((50 * 80 + 0.5 * (20 * 80 + 50 * 50)) / (70 * 130))
    assert result.fit.r2 is None
    assert result.interpretation.details.statistics["adjusted_odds_ratio"] == pytest.approx(4)
    assert result.naive == result.adjusted
    assert "unadjusted" in result.interpretation.executive.headline


def test_constant_controls_are_dropped_and_reported():
    df = promo_frame(500)
    only_vip = df[df["tier"] == "VIP"]
    result = naive_vs_adjusted(only_vip, "net_margin", "promo", ["tenure_days", "tier"])
    assert result.dropped_controls == ["tier"]
    assert [c.term for c in result.adjusted] == ["Intercept", "promo", "tenure_days"]
    assert any(not a.passed and "tier" in a.note for a in result.interpretation.details.assumptions)


def test_ordered_categories_set_the_reference_level():
    df = promo_frame(500)
    df["tier"] = pd.Categorical(df["tier"], categories=["VIP", "Plus", "Standard"], ordered=True)
    result = naive_vs_adjusted(df, "net_margin", "promo", ["tier"])
    assert [c.term for c in result.adjusted][2:] == ["tier[Plus]", "tier[Standard]"]


def test_incomplete_rows_are_removed_from_both_models():
    df = promo_frame(300)
    df["tenure_days"] = df["tenure_days"].astype(float)
    df.loc[:9, "tenure_days"] = np.nan
    result = naive_vs_adjusted(df, "net_margin", "promo", ["tenure_days"])
    assert result.n_dropped == 10
    assert result.fit.n == result.naive_fit.n == 290


def test_regression_edge_cases():
    df = promo_frame(100)
    df["flat"] = 1.0
    df["twin"] = df["promo"].astype(float)
    with pytest.raises(InsufficientDataError, match="does not vary"):
        naive_vs_adjusted(df, "net_margin", "flat", [])
    with pytest.raises(InsufficientDataError, match="does not vary"):
        naive_vs_adjusted(df, "flat", "promo", [])
    with pytest.raises(InsufficientDataError, match="collinear"):
        naive_vs_adjusted(df, "net_margin", "promo", ["twin"])
    with pytest.raises(InsufficientDataError):
        naive_vs_adjusted(df.head(3), "net_margin", "promo", ["tenure_days"])
    with pytest.raises(ValueError, match="0/1"):
        naive_vs_adjusted(df, "net_margin", "promo", [], family="logit")
    with pytest.raises(ValueError, match="unknown columns"):
        naive_vs_adjusted(df, "net_margin", "nope", [])
    with pytest.raises(ValueError, match="distinct"):
        naive_vs_adjusted(df, "net_margin", "promo", ["promo"])
    with pytest.raises(ValueError, match="numeric"):
        naive_vs_adjusted(df, "tier", "promo", [])


def test_perfect_separation_is_an_error():
    x = np.arange(40.0)
    df = pd.DataFrame({"y": (x > 19).astype(int), "x": x})
    with pytest.raises(InsufficientDataError, match="converge"):
        naive_vs_adjusted(df, "y", "x", [], family="logit")


def test_column_names_are_never_evaluated():
    df = promo_frame(200).rename(columns={"promo": "__import__('os')", "tier": "customer tier"})
    result = naive_vs_adjusted(df, "net_margin", "__import__('os')", ["customer tier"])
    assert result.primary_term == "__import__('os')"


# --- Kitagawa -------------------------------------------------------------------------------


def test_kitagawa_hand_example_shows_simpson():
    result = kitagawa_decomposition(
        [0.10, 0.20], [50, 50], [0.11, 0.21], [80, 20], segments=["low", "high"]
    )
    assert (result.total_a_pct, result.total_b_pct) == pytest.approx((15.0, 13.0))
    assert result.total_change_pp == pytest.approx(-2.0)
    assert result.rate_effect_pp == pytest.approx(1.0)
    assert result.mix_effect_pp == pytest.approx(-3.0)
    low = result.segments[0]
    assert (low.rate_effect_pp, low.mix_effect_pp) == pytest.approx((0.65, 3.15))
    assert (low.share_a_pct, low.share_b_pct) == pytest.approx((50, 80))
    assert result.simpson_detected
    assert "Simpson" in result.interpretation.executive.headline


def test_kitagawa_effects_add_up_and_shares_may_replace_counts():
    rng = np.random.default_rng(8)
    r_a, r_b = rng.uniform(0, 1, 6), rng.uniform(0, 1, 6)
    m_a, m_b = rng.integers(1, 100, 6), rng.integers(1, 100, 6)
    result = kitagawa_decomposition(r_a, m_a, r_b, m_b)
    assert result.rate_effect_pp + result.mix_effect_pp == pytest.approx(result.total_change_pp)
    shares = kitagawa_decomposition(r_a, m_a / m_a.sum(), r_b, m_b / m_b.sum())
    assert shares.mix_effect_pp == pytest.approx(result.mix_effect_pp)


def test_kitagawa_without_paradox():
    result = kitagawa_decomposition([0.1, 0.2], [1, 1], [0.12, 0.23], [1, 1])
    assert not result.simpson_detected and result.mix_effect_pp == pytest.approx(0)
    assert "segment rates" in result.interpretation.executive.headline


def test_kitagawa_new_segment_is_pure_mix():
    result = kitagawa_decomposition([0.1, np.nan], [100, 0], [0.1, 0.5], [50, 50])
    new = result.segments[1]
    assert new.rate_effect_pp == 0 and new.mix_effect_pp == pytest.approx(25)
    assert result.total_change_pp == pytest.approx(20)
    assert result.rate_effect_pp + result.mix_effect_pp == pytest.approx(20)
    assert not result.interpretation.details.assumptions[0].passed


def test_kitagawa_invalid_input():
    with pytest.raises(ValueError):
        kitagawa_decomposition([0.1], [1, 2], [0.1], [1])
    with pytest.raises(ValueError, match="rate"):
        kitagawa_decomposition([np.nan], [1], [0.1], [1])
    with pytest.raises(ValueError, match="fractions"):
        kitagawa_decomposition([12.0], [1], [13.0], [1])
    with pytest.raises(InsufficientDataError):
        kitagawa_decomposition([0.1], [0], [0.1], [1])


# --- Empirical Bayes ------------------------------------------------------------------------

# 18 campaigns: one tiny one on top, the rest spread between 7% and 17%.
K = [5, 57, 75, 34, 67, 40, 55, 83, 30, 66, 40, 25, 33, 28, 48, 20, 31, 22]
N = [18, 350, 468, 214, 455, 276, 386, 612, 232, 540, 420, 300, 260, 330, 380, 280, 250, 240]


def test_eb_shrinkage_matches_an_independent_fit():
    result = eb_beta_binomial_shrink(K, N, labels=[f"c{i}" for i in range(18)])
    k, n = np.array(K), np.array(N)

    def nll(theta):
        a, b = np.exp(theta)
        return -stats.betabinom.logpmf(k, n, a, b).sum()

    reference = optimize.minimize(
        nll, np.log([10, 60]), method="Nelder-Mead", options={"maxiter": 5000, "xatol": 1e-9}
    )
    assert nll(np.log([result.prior_alpha, result.prior_beta])) <= reference.fun + 1e-6
    a, b = np.exp(reference.x)
    shrunk = 100 * (k + a) / (n + a + b)
    assert [r.shrunk_pct for r in result.rows] == pytest.approx(shrunk, abs=0.01)
    pooled = k.sum() / n.sum()
    assert result.pooled_rate_pct == pytest.approx(100 * pooled)
    top = result.rows[0]
    assert top.label == "c0" and top.raw_rank == 1
    assert top.shrunk_rank == 1 + int((shrunk > shrunk[0]).sum()) > 1
    assert abs(top.shrunk_pct - 100 * pooled) < abs(top.raw_pct - 100 * pooled) / 4
    p = [stats.binomtest(int(i), int(j), pooled).pvalue for i, j in zip(k, n, strict=True)]
    assert [r.p_value for r in result.rows] == pytest.approx(p)
    assert [r.q_value for r in result.rows] == pytest.approx(stats.false_discovery_control(p))
    assert result.n_significant == sum(r.significant for r in result.rows)
    wilson = stats.binomtest(5, 18).proportion_ci(method="wilson")
    assert (top.ci_low_pct, top.ci_high_pct) == pytest.approx((100 * wilson.low, 100 * wilson.high))
    assert "c0" in result.interpretation.executive.takeaway


def test_eb_funnel_limits_follow_the_normal_formula():
    result = eb_beta_binomial_shrink(K, N)
    funnel, p = result.funnel, result.pooled_rate_pct / 100
    assert funnel.n[0] == 18 and funnel.n[-1] == 612
    for i in (0, len(funnel.n) - 1):
        se = math.sqrt(p * (1 - p) / funnel.n[i])
        assert funnel.hi95_pct[i] == pytest.approx(100 * (p + 1.959964 * se), abs=1e-4)
        assert funnel.hi998_pct[i] == pytest.approx(100 * (p + 3.090232 * se), abs=1e-4)
        assert funnel.lo95_pct[i] == pytest.approx(max(0, 100 * (p - 1.959964 * se)), abs=1e-4)
        assert funnel.lo998_pct[i] <= funnel.lo95_pct[i] <= funnel.hi95_pct[i]


def test_eb_flags_a_real_outlier_after_correction():
    result = eb_beta_binomial_shrink([50] * 19 + [100], [500] * 20)
    assert [r.significant for r in result.rows] == [False] * 19 + [True]
    assert result.n_significant == 1


def test_eb_homogeneous_groups_shrink_completely():
    result = eb_beta_binomial_shrink([10] * 12, [100] * 12)
    assert all(r.shrunk_pct == pytest.approx(10, abs=0.005) for r in result.rows)
    checks = {a.name: a.passed for a in result.interpretation.details.assumptions}
    assert checks["Between-group variation detected"] is False


@pytest.mark.parametrize("successes", [[0, 0, 0], [4, 5, 6]])
def test_eb_all_or_nothing(successes):
    trials = [4, 5, 6]
    result = eb_beta_binomial_shrink(successes, trials)
    assert all(r.shrunk_pct == pytest.approx(result.pooled_rate_pct) for r in result.rows)
    assert result.n_significant == 0
    result.interpretation.model_dump_json()


def test_eb_invalid_input():
    with pytest.raises(InsufficientDataError):
        eb_beta_binomial_shrink([1], [10])
    with pytest.raises(InsufficientDataError):
        eb_beta_binomial_shrink([0, 1], [0, 10])
    with pytest.raises(ValueError):
        eb_beta_binomial_shrink([11, 1], [10, 10])
    with pytest.raises(ValueError):
        eb_beta_binomial_shrink([1, 1], [10])
    with pytest.raises(ValueError):
        eb_beta_binomial_shrink([1.5, 1], [10, 10])


# --- Verdicts must match the numbers --------------------------------------------------------


def test_heteroskedastic_data_use_robust_errors():
    rng = np.random.default_rng(3)
    x = np.r_[np.zeros(300), np.ones(15)]
    y = np.r_[rng.normal(0, 1, 300), rng.normal(0, 8, 15)]  # equal true means
    df = pd.DataFrame({"y": y, "x": x, "c": rng.normal(size=315)})
    result = naive_vs_adjusted(df, "y", "x", ["c"])
    reference = smf.ols("y ~ x + c", data=df).fit(cov_type="HC3", use_t=True)
    assert result.robust_errors
    assert result.adjusted[1].p_value == pytest.approx(reference.pvalues["x"])
    assert (result.adjusted[1].ci_low, result.adjusted[1].ci_high) == pytest.approx(
        tuple(reference.conf_int().loc["x"])
    )
    stats_ = result.interpretation.details.statistics
    assert stats_["classical_p_value"] < 0.001 < 0.05 < stats_["hc3_p_value"]
    assert result.interpretation.executive.headline.startswith("No reliable x association")
    assert "HC3" in result.interpretation.details.notes


def test_homoskedastic_data_keep_classical_errors():
    rng = np.random.default_rng(31)
    df = pd.DataFrame({"x": rng.normal(size=500), "c": rng.normal(size=500)})
    df["y"] = df["x"] + rng.normal(size=500)
    result = naive_vs_adjusted(df, "y", "x", ["c"])
    assert not result.robust_errors
    assert result.adjusted[1].p_value == pytest.approx(smf.ols("y ~ x + c", df).fit().pvalues["x"])
    assert "remains associated" in result.interpretation.executive.headline


def test_headlines_do_not_invent_a_reversal_or_a_raw_gap():
    rng = np.random.default_rng(32)
    noise = pd.DataFrame(rng.normal(size=(400, 3)), columns=["y", "x", "c"])
    quiet = naive_vs_adjusted(noise, "y", "x", ["c"])
    assert "with or without controls" in quiet.interpretation.executive.headline

    c = rng.normal(size=4000)
    x = c + rng.normal(size=4000)
    y = 0.5 * x - c + rng.normal(size=4000)
    hidden = naive_vs_adjusted(pd.DataFrame({"y": y, "x": x, "c": c}), "y", "x", ["c"])
    assert abs(hidden.naive[1].estimate) < 0.05
    assert "appears once" in hidden.interpretation.executive.headline


def test_other_levels_of_a_categorical_predictor_are_reported():
    rng = np.random.default_rng(33)
    segment = np.resize(["base", "base", "a", "b"], 800)
    y = 3.0 * (segment == "b") + rng.normal(size=800)
    df = pd.DataFrame({"y": y, "seg": segment, "c": rng.normal(size=800)})
    result = naive_vs_adjusted(df, "y", "seg", ["c"])
    assert result.primary_term == "seg[a]"
    assert result.interpretation.executive.headline.startswith("seg[b] is associated")
    assert "seg[b]" in result.interpretation.executive.takeaway


def test_object_columns_holding_integers_stay_numeric():
    df = promo_frame(200)
    df["tenure_days"] = df["tenure_days"].astype(object)
    result = naive_vs_adjusted(df, "net_margin", "promo", ["tenure_days"])
    assert [c.term for c in result.adjusted] == ["Intercept", "promo", "tenure_days"]


@pytest.mark.parametrize(
    ("half_width", "low", "high"),
    [(165e-5, 5e4, 2e5), (25e-5, 0.999e6, 1.000001e6)],  # inside the bounds; beyond the cap
)
def test_eb_detects_small_spread_in_very_large_groups(half_width, low, high):
    trials = np.full(20, 10_000_000)
    rates = 0.1 + np.linspace(-half_width, half_width, 20)
    successes = np.random.default_rng(1).binomial(trials, rates)
    result = eb_beta_binomial_shrink(successes, trials)
    checks = {a.name: a.passed for a in result.interpretation.details.assumptions}
    assert result.n_significant > 0 and checks["Between-group variation detected"]
    assert low < result.prior_alpha + result.prior_beta < high


def test_eb_noise_only_groups_report_no_variation():
    result = eb_beta_binomial_shrink(K, N)
    k, n = np.array(K), np.array(N)
    table = np.array([k, n - k])
    expected_p = stats.chi2_contingency(table, correction=False).pvalue
    assert result.interpretation.details.statistics["homogeneity_p_value"] == pytest.approx(
        expected_p
    )


def test_kitagawa_claims_no_paradox_when_a_segment_is_new():
    result = kitagawa_decomposition(
        [0.10, 0.20, np.nan], [50, 50, 0], [0.11, 0.21, 0.01], [50, 50, 100]
    )
    assert result.total_change_pp < 0 and not result.simpson_detected
    assert "every segment" not in result.interpretation.executive.headline


def test_kitagawa_unchanged_total():
    result = kitagawa_decomposition([0.1, 0.2], [1, 1], [0.1, 0.2], [1, 1])
    assert result.interpretation.executive.headline == "The overall rate did not change"


def test_kitagawa_ignores_a_segment_empty_in_both_periods():
    result = kitagawa_decomposition(
        [0.05, 0.20, np.nan], [100, 900, 0], [0.06, 0.21, np.nan], [900, 100, 0]
    )
    assert result.simpson_detected
    assert result.interpretation.details.assumptions[0].passed


# --- Beta-binomial fit: bounded strength, cancellation-safe likelihood (DATA_SPEC T3) -------


@pytest.mark.parametrize("x", [2e-11, 0.003, 5.0, 15.99, 16.0, 1e3, 1.3e5, 1e6])
def test_log_rising_excess_matches_exact_summation(x):
    counts = np.array([0, 1, 2, 50, 5000])
    exact = [math.fsum(math.log1p(i / x) for i in range(m)) for m in counts]
    assert _log_rising_excess(x, counts) == pytest.approx(exact, rel=1e-11, abs=2e-11)


def test_eb_underdispersed_campaigns_hit_the_cap_with_a_stable_rank():
    n = np.array(N)
    k = np.round(0.13 * n).astype(int)
    k[[2, 4, 7, 9, 11, 14]] += 2  # six large campaigns slightly above, far inside binomial noise
    k[0] = 3  # 3/18: the highest raw rate
    result = eb_beta_binomial_shrink(k, n)
    checks = {a.name: a for a in result.interpretation.details.assumptions}
    assert not checks["Between-group variation detected"].passed
    assert result.interpretation.details.statistics["homogeneity_p_value"] > 0.99
    strength = result.prior_alpha + result.prior_beta
    assert strength == pytest.approx(1e6, rel=1e-4) and strength <= 1e6 * (1 + 1e-9)
    assert "upper limit" in checks["Between-group variation detected"].note

    # Independent reference: the likelihood as exact sums of logs, with kappa fixed at the cap.
    def nll(mu):
        return -math.fsum(
            term
            for ki, ni in zip(k.tolist(), n.tolist(), strict=True)
            for term in (
                *(math.log(mu + i / 1e6) for i in range(ki)),
                *(math.log(1 - mu + i / 1e6) for i in range(ni - ki)),
                *(-math.log1p(i / 1e6) for i in range(ni)),
            )
        )

    mu = optimize.minimize_scalar(
        nll, bounds=(0.1, 0.17), method="bounded", options={"xatol": 1e-12}
    ).x
    expected = (mu * 1e6 + k) / (1e6 + n)
    expected_rank = 1 + int((expected > expected[0]).sum())
    top = result.rows[0]
    assert top.raw_rank == 1 and top.shrunk_rank == expected_rank == 7
    assert [r.shrunk_pct for r in result.rows] == pytest.approx(100 * expected, abs=1e-5)

    order = np.random.default_rng(4).permutation(len(n))
    shuffled = eb_beta_binomial_shrink(k[order], n[order])
    assert [r.shrunk_rank for r in shuffled.rows] == [result.rows[i].shrunk_rank for i in order]


# --- Rows with leverage 1 -------------------------------------------------------------------


def leverage_frame() -> pd.DataFrame:
    """Heteroskedastic outcome, and a control level `once` that a single row holds."""
    rng = np.random.default_rng(3)
    x = np.r_[np.zeros(300), np.ones(60)]
    y = np.r_[rng.normal(0, 1, 300), rng.normal(0, 8, 60)]
    c = np.array(["a", "b"] * 180, dtype=object)
    c[7], y[7] = "once", 1e6
    return pd.DataFrame({"y": y, "x": x, "c": c})


def test_leverage_one_control_row_uses_hc1_not_a_garbage_hc3():
    df = leverage_frame()
    result = naive_vs_adjusted(df, "y", "x", ["c"])
    reference = smf.ols("y ~ x + c", data=df).fit(cov_type="HC1", use_t=True)
    adjusted = {c.term: c for c in result.adjusted}
    assert result.robust_errors
    for term, name in (("x", "x"), ("c[b]", "c[T.b]")):
        assert (adjusted[term].ci_low, adjusted[term].ci_high) == pytest.approx(
            tuple(reference.conf_int().loc[name])
        )
    # The float64 HC3 interval for the single-row level was millions of times too wide.
    assert adjusted["c[once]"].ci_high - adjusted["c[once]"].ci_low < 10
    details = result.interpretation.details
    note = next(a.note for a in details.assumptions if a.name == "Homoscedastic residuals")
    assert "leverage 1" in note and "HC1" in note and "c[once]" in note
    assert "HC1" in details.notes and "HC3" not in details.notes
    assert "hc3_p_value" not in details.statistics


def test_leverage_one_predictor_row_keeps_classical_errors():
    df = leverage_frame()
    df["treated"] = 0.0
    df.loc[11, "treated"] = 1.0
    result = naive_vs_adjusted(df.drop(index=7), "y", "treated", ["x"])
    reference = smf.ols("y ~ treated + x", data=df.drop(index=7)).fit()
    assert not result.robust_errors
    assert result.adjusted[1].p_value == pytest.approx(reference.pvalues["treated"])
    note = next(
        a.note
        for a in result.interpretation.details.assumptions
        if a.name == "Homoscedastic residuals"
    )
    assert "treated depends on that row" in note and "classical" in note
