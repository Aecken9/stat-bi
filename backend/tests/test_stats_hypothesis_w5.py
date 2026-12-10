"""Wave 5 hypothesis engine tests: verdicts, TOST, MDE, clustering, BCa, quantile, Mann-Whitney."""

import numpy as np
import pytest
from scipy import stats

from app.services import SEED, InsufficientDataError, inference
from app.services.hypothesis import (
    DollarImpactContext,
    run_hypothesis_test,
)


def binary(successes: int, trials: int) -> np.ndarray:
    return np.r_[np.ones(successes), np.zeros(trials - successes)]


# --- 1. Observed power removed; two-sided MDE & power_at_target ------------------------------


def test_observed_power_is_removed_and_two_sided_mde_is_reported():
    # Live NovaCart Oct vs Nov conversion counts: 600/4620 vs 550/4480.
    res = run_hypothesis_test(
        binary(600, 4620),
        binary(550, 4480),
        names=("2026-10", "2026-11"),
        threshold=0.5,
        design="before_after",
        comparison_noun="a monthly comparison",
    )
    assert "power" not in res.result
    assert "power" not in res.interpretation.details.statistics
    assert "observed power" not in res.interpretation.details.notes.lower()
    assert "achieved power" not in res.interpretation.executive.takeaway.lower()

    # Orchestrator decision: two-sided MDE at 80% power is 2.04 pp (about 15.7%), NOT 1.91 pp.
    assert res.result["mde_pp"] == pytest.approx(2.0381, abs=1e-3)
    assert res.mde_text is not None
    assert "2.04 pp" in res.mde_text
    assert "15.7%" in res.mde_text
    assert "1.91" not in res.mde_text

    # Power at target threshold (0.5 pp) and sample size needed for 80% power.
    assert res.power_at_target is not None
    assert res.power_at_target.target == 0.5
    assert res.power_at_target.unit == "pp"
    assert res.power_at_target.power == pytest.approx(0.1084, abs=1e-3)
    assert res.power_at_target.n_needed == 72114


# --- 2. Design label & evidence level -------------------------------------------------------


@pytest.mark.parametrize(
    ("design", "expected_evidence", "expected_passed"),
    [
        ("before_after", "descriptive", False),
        ("observational_groups", "descriptive", False),
        ("randomized", "randomized", True),
    ],
)
def test_design_label_evidence_level_and_rationale(design, expected_evidence, expected_passed):
    res = run_hypothesis_test(
        binary(600, 4620),
        binary(550, 4480),
        names=("2026-10", "2026-11"),
        threshold=0.5,
        design=design,
    )
    assert res.design == design
    assert res.interpretation.evidence_level == expected_evidence
    design_check = res.interpretation.details.assumptions[0]
    assert design_check.passed is expected_passed
    if design == "before_after":
        assert "before/after" in res.result["reason"].lower()
        assert "two independent groups" not in res.result["reason"].lower()


# --- 3. Continuous selection without pretests -----------------------------------------------


def test_heavy_skew_does_not_auto_switch_to_mann_whitney():
    rng = np.random.default_rng(20261203)
    a = rng.lognormal(4.0, 1.5, 400)
    b = rng.lognormal(4.0, 1.5, 400)
    assert abs(stats.skew(a)) > 3.0
    res = run_hypothesis_test(a, b, unit="usd")
    assert res.continuous_method == "welch_bca"
    assert res.result["test"] == "welch_t"
    assert res.result["estimand"] == "mean_difference"
    assert "power" not in res.result
    assert "Shapiro" not in res.result["reason"]


def test_small_non_normal_sample_does_not_auto_switch_to_mann_whitney():
    bimodal = np.array([0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 9.5, 9.6, 9.7, 9.8, 9.9, 10.0])
    res = run_hypothesis_test(bimodal, bimodal + 1.0)
    assert res.continuous_method == "welch_bca"
    assert res.result["test"] == "welch_t"
    assert "Shapiro" not in res.result["reason"]


def test_quantile_method_compares_medians_with_matched_bootstrap_p_and_tost():
    rng = np.random.default_rng(42)
    a = np.r_[rng.normal(100, 5, 195), [5000.0] * 5]
    b = np.r_[rng.normal(100.2, 5, 200)]
    res = run_hypothesis_test(a, b, continuous_method="quantile", threshold=5.0, unit="usd")
    assert res.continuous_method == "quantile"
    assert res.result["test"] == "quantile_diff"
    assert res.result["estimand"] == "median_difference"
    assert res.verdict.basis == "median"
    assert res.result["diff"] == pytest.approx(float(np.median(b) - np.median(a)))
    # Entire 95% CI on median difference sits well inside +/- $5 -> no_meaningful_change.
    assert res.verdict.state == "no_meaningful_change"
    assert res.verdict.tost_p is not None and res.verdict.tost_p < 0.025
    assert res.dollar_impact is None


def test_mann_whitney_is_explicit_and_describes_tendency_not_medians():
    # Equal medians (both 0), yet Group B tends to be larger.
    a = np.r_[np.zeros(800), np.linspace(1, 40, 200)]
    b = np.r_[np.zeros(700), np.linspace(1, 40, 300)]
    res = run_hypothesis_test(
        a, b, names=("control", "promo"), continuous_method="mann_whitney", threshold=5.0
    )
    assert res.continuous_method == "mann_whitney"
    assert res.result["test"] == "mann_whitney_u"
    assert res.result["estimand"] == "stochastic_dominance"
    assert "tends to be larger" in res.interpretation.executive.headline
    assert "not medians" in res.interpretation.executive.takeaway.lower()
    assert res.verdict.threshold is None and res.verdict.tost_p is None
    assert res.verdict.state == "clear_change"
    assert res.power_at_target is None and res.dollar_impact is None
    assert res.result["prob_superiority"] > 0.5


# --- 4. p and CI agree; TOST & three-state verdict precedence -------------------------------


def test_newcombe_p_and_ci_agree_even_for_extreme_counts():
    # 12/13 vs 54/54: score p = 0.040 disagrees with Newcombe CI, while inverted p = 0.097 agrees.
    res = run_hypothesis_test(binary(12, 13), binary(54, 54), threshold=1.0)
    ci_excludes_zero = res.result["ci_low"] > 0 or res.result["ci_high"] < 0
    assert (res.result["p_value"] < 0.05) == ci_excludes_zero
    assert res.verdict.state == "inconclusive"
    assert res.interpretation.details.statistics["score_p_value"] < 0.05


def test_verdict_no_meaningful_change_wins_over_clear_change_when_inside_threshold():
    # Large n with tiny +0.20 pp lift: excludes 0 AND lies strictly inside +/- 0.50 pp.
    res = run_hypothesis_test(
        binary(20_000, 200_000),
        binary(20_400, 200_000),
        threshold=0.5,
    )
    assert res.verdict.ci_low is not None and res.verdict.ci_high is not None
    assert res.verdict.ci_low > 0  # excludes zero
    assert -0.5 < res.verdict.ci_low and res.verdict.ci_high < 0.5  # inside threshold
    assert res.verdict.state == "no_meaningful_change"
    assert res.verdict.tost_p is not None and res.verdict.tost_p < 0.025
    assert "statistically detectable" in res.interpretation.executive.takeaway.lower()


def test_verdict_clear_change_and_no_threshold_never_calls_equivalence():
    res = run_hypothesis_test(binary(100, 1000), binary(160, 1000), threshold=0.5)
    assert res.verdict.state == "clear_change"
    assert res.verdict.ci_low is not None and res.verdict.ci_low > 0

    no_thresh = run_hypothesis_test(binary(20_000, 200_000), binary(20_400, 200_000))
    assert no_thresh.verdict.threshold is None
    assert no_thresh.verdict.tost_p is None
    assert no_thresh.power_at_target is None
    assert no_thresh.verdict.state == "clear_change"


# --- 5. Clustering (binary & continuous, anonymous singletons, fallback) --------------------


def test_binary_clustering_widens_interval_and_matches_inference_toolkit():
    rng = np.random.default_rng(77)
    # 100 customers per group, 8 strongly correlated sessions each.
    cust_a = np.repeat(np.arange(100), 8)
    cust_b = np.repeat(np.arange(100, 200), 8)
    p_a = rng.beta(0.5, 3.0, 100)
    p_b = rng.beta(0.5, 3.0, 100)
    y_a = (rng.random(800) < p_a[cust_a]).astype(float)
    y_b = (rng.random(800) < p_b[cust_b - 100]).astype(float)

    unclustered = run_hypothesis_test(y_a, y_b, threshold=1.0)
    clustered = run_hypothesis_test(
        y_a, y_b, threshold=1.0, cluster_a=cust_a, cluster_b=cust_b, cluster_by="customer_id"
    )
    expected = inference.cluster_ratio_difference(y_a, y_b, cluster_a=cust_a, cluster_b=cust_b)
    assert clustered.clustered_by == "customer_id"
    assert clustered.result["ci_low"] == pytest.approx(100 * expected.ci_low)
    assert clustered.result["ci_high"] == pytest.approx(100 * expected.ci_high)
    assert clustered.result["p_value"] == pytest.approx(expected.p_value)
    # Clustered CI must be substantially wider than unclustered CI under strong ICC.
    width_c = clustered.result["ci_high"] - clustered.result["ci_low"]
    width_u = unclustered.result["ci_high"] - unclustered.result["ci_low"]
    assert width_c > 1.3 * width_u
    assert "clustered by customer_id" in clustered.interpretation.details.test.lower()


def test_continuous_clustered_mean_uses_cluster_robust_t():
    rng = np.random.default_rng(19)
    # 50 clusters per group: cluster-robust t interval (histogram draws are display only).
    ca = np.repeat(np.arange(50), 6)
    cb = np.repeat(np.arange(50, 100), 6)
    ua, ub = rng.normal(100, 25, 50), rng.normal(100, 25, 50)
    ya = ua[ca] + rng.normal(0, 5, 300)
    yb = ub[cb - 50] + rng.normal(0, 5, 300)
    res = run_hypothesis_test(
        ya, yb, cluster_a=ca, cluster_b=cb, cluster_by="account_id", threshold=2.0, n_boot=1000
    )
    assert res.clustered_by == "account_id"
    assert res.continuous_method == "welch_bca"
    assert res.verdict.tost_p is not None
    assert (res.verdict.p_value < 0.05) == (res.verdict.ci_low > 0 or res.verdict.ci_high < 0)

    # Fewer than 20 clusters: same estimator, no histogram.
    ca_small = np.repeat(np.arange(6), 10)
    cb_small = np.repeat(np.arange(6, 12), 10)
    res_small = run_hypothesis_test(
        ya[:60],
        yb[:60],
        cluster_a=ca_small,
        cluster_b=cb_small,
        cluster_by="account_id",
        threshold=2.0,
        n_boot=500,
    )
    assert res_small.clustered_by == "account_id"
    assert "delta method" in res_small.interpretation.details.test.lower()
    cluster_check = next(
        c for c in res_small.interpretation.details.assumptions if "Clustering" in c.name
    )
    assert cluster_check.passed is False


def test_clustered_mde_power_and_n_needed_use_effective_n():
    # Kish effective n = n / deff per group: MDE, power at target and n_needed must use it.
    rng = np.random.default_rng(SEED)
    cust_a = np.repeat(np.arange(300), 6)
    cust_b = np.repeat(np.arange(300, 600), 6)
    rate_a, rate_b = rng.beta(1.0, 5.0, 300), rng.beta(1.0, 5.0, 300)
    y_a = (rng.random(cust_a.size) < rate_a[cust_a]).astype(float)
    y_b = (rng.random(cust_b.size) < rate_b[cust_b - 300]).astype(float)
    na, nb = y_a.size, y_b.size
    p_a = y_a.mean()

    plain = run_hypothesis_test(y_a, y_b, threshold=1.0, comparison_noun="this test")
    clustered = run_hypothesis_test(
        y_a,
        y_b,
        threshold=1.0,
        cluster_a=cust_a,
        cluster_b=cust_b,
        cluster_by="customer_id",
        comparison_noun="this test",
    )
    cr = inference.cluster_ratio_difference(y_a, y_b, cluster_a=cust_a, cluster_b=cust_b)
    deff_a, deff_b = cr.a.design_effect, cr.b.design_effect
    assert deff_a == pytest.approx(1.7376, abs=1e-3)
    assert deff_b == pytest.approx(1.6478, abs=1e-3)
    stats_out = clustered.interpretation.details.statistics
    assert stats_out["design_effect_a"] == pytest.approx(deff_a)
    assert stats_out["design_effect_b"] == pytest.approx(deff_b)

    expected_mde = inference.proportion_mde(p_a, na / deff_a, nb / deff_b).mde
    assert clustered.result["mde_pp"] == pytest.approx(expected_mde, rel=1e-9)
    assert plain.result["mde_pp"] == pytest.approx(inference.proportion_mde(p_a, na, nb).mde)
    # Pinned numbers: deff ~1.7 widens the MDE by about sqrt(1.7).
    assert plain.result["mde_pp"] == pytest.approx(3.5834, abs=1e-3)
    assert clustered.result["mde_pp"] == pytest.approx(4.7203, abs=1e-3)

    pat = clustered.power_at_target
    assert pat is not None and plain.power_at_target is not None
    assert pat.power == pytest.approx(
        inference.proportion_power(p_a, 1.0, na / deff_a, nb / deff_b), rel=1e-9
    )
    assert pat.power < plain.power_at_target.power
    assert pat.n_needed == inference.sample_size(
        lambda n: inference.proportion_power(p_a, 1.0, n / deff_a, n / deff_b)
    )
    # n_needed is the independent-rows n scaled by the design effect (between the two deffs).
    ratio = pat.n_needed / plain.power_at_target.n_needed
    assert min(deff_a, deff_b) - 0.01 < ratio < max(deff_a, deff_b) + 0.01

    assert clustered.mde_text is not None and plain.mde_text is not None
    assert clustered.mde_text.endswith(", accounting for repeat customers.")
    assert "accounting for" not in plain.mde_text
    # Cluster-robust statistic is labelled t in details; result keeps z for the contract.
    assert "z" not in stats_out and stats_out["t"] == pytest.approx(clustered.result["z"])
    assert "t" not in clustered.result
    assert "z" in plain.interpretation.details.statistics
    assert "t" not in plain.interpretation.details.statistics

    # Continuous means: the same effective-n rule with the Welch normal approximation.
    ya = 50 + 15 * rate_a[cust_a] * 10 + rng.normal(0, 8, na)
    yb = 50 + 15 * rate_b[cust_b - 300] * 10 + rng.normal(0, 8, nb)
    cont = run_hypothesis_test(
        ya,
        yb,
        threshold=2.0,
        cluster_a=cust_a,
        cluster_b=cust_b,
        cluster_by="account_id",
        n_boot=500,
    )
    crm = inference.cluster_ratio_difference(ya, yb, cluster_a=cust_a, cluster_b=cust_b)
    da, db = crm.a.design_effect, crm.b.design_effect
    sd_a, sd_b = ya.std(ddof=1), yb.std(ddof=1)
    assert da > 1.5 and db > 1.5
    assert cont.result["mde"] == pytest.approx(
        inference.mean_mde(sd_a, na / da, nb / db, sd_b=sd_b).mde, rel=1e-9
    )
    assert cont.power_at_target is not None
    assert cont.power_at_target.n_needed == inference.sample_size(
        lambda n: inference.mean_power(2.0, sd_a, n / da, n / db, sd_b=sd_b)
    )
    assert cont.mde_text is not None
    assert cont.mde_text.endswith(", accounting for clustering by account_id.")


def test_clustered_mean_verdict_is_the_cluster_robust_t_with_shared_clusters():
    # 2,000 customers seen in BOTH periods (1-4 rows each) with a strong shared customer effect.
    rng = np.random.default_rng(SEED)
    g = 2000
    effect = rng.normal(0, 20, g)
    ca = np.repeat(np.arange(g), rng.integers(1, 5, g))
    cb = np.repeat(np.arange(g), rng.integers(1, 5, g))
    a = 100.0 + effect[ca] + rng.normal(0, 10, ca.size)
    b = 101.2 + effect[cb] + rng.normal(0, 10, cb.size)

    cr = inference.cluster_ratio_difference(a, b, cluster_a=ca, cluster_b=cb)
    assert cr.a.design_effect > 2.0  # clustering matters here
    threshold = 1.75  # just outside the CI's upper end
    res = run_hypothesis_test(
        a,
        b,
        cluster_a=ca,
        cluster_b=cb,
        cluster_by="customer_id",
        threshold=threshold,
        n_boot=500,
    )
    v = res.verdict
    assert v.estimate == pytest.approx(0.9561, abs=1e-3)
    assert (v.ci_low, v.ci_high, v.p_value) == (cr.ci_low, cr.ci_high, cr.p_value)
    assert -threshold < v.ci_low and v.ci_high < threshold
    assert v.tost_p == pytest.approx(0.0120, abs=1e-3)
    assert v.method == "Cluster-robust delta-method CI, clustered by customer_id"


def test_unclustered_mean_verdict_is_the_welch_t_interval():
    rng = np.random.default_rng(SEED)
    a, b = rng.lognormal(3, 1, 200), rng.lognormal(3.2, 1, 200)
    res = run_hypothesis_test(a, b, threshold=5.0, n_boot=500)
    ref = stats.ttest_ind(b, a, equal_var=False)
    ci = ref.confidence_interval(0.95)
    v = res.verdict
    assert v.p_value == pytest.approx(ref.pvalue, rel=1e-12)
    assert (v.ci_low, v.ci_high) == pytest.approx((ci.low, ci.high), rel=1e-12)
    assert v.method == "Welch t interval & matched test on the mean"
    assert "BCa" not in res.interpretation.details.notes


@pytest.mark.parametrize(
    ("draw", "n", "true_diff", "scale", "rejections", "covered"),
    [
        # lognormal order values, no difference (BCa: 7.4% false positives)
        (lambda r, n: r.lognormal(3, 1, n), 200, 0.0, 1.0, 204, 3796),
        # Pareto tail index 2.5, no difference (BCa: 9.1%)
        (lambda r, n: r.pareto(2.5, n), 500, 0.0, 1.0, 161, 3839),
        # Pareto tail, true +25% difference (BCa coverage: 90.4%)
        (lambda r, n: r.pareto(2.5, n), 500, 1 / 1.5 * 0.25, 1.25, 1938, 3828),
    ],
    ids=["lognormal-null", "pareto-null", "pareto-alt"],
)
def test_welch_interval_holds_size_and_coverage_on_skewed_money(
    draw, n, true_diff, scale, rejections, covered
):
    rng = np.random.default_rng(SEED)
    reps, rejected, hits = 4000, 0, 0
    for _ in range(reps):
        res = inference.welch_mean_difference(draw(rng, n), scale * draw(rng, n))
        rejected += res.p_value < 0.05
        hits += res.ci_low <= true_diff <= res.ci_high
    assert (rejected, hits) == (rejections, covered)
    assert 0.93 <= hits / reps <= 0.97
    if true_diff == 0:
        assert 0.04 <= rejected / reps <= 0.06


def test_clustered_t_holds_size_on_skewed_money():
    """Customers with 1+ orders and a shared spend level: cluster-BCa rejected 7.8% here."""

    def group(rng: np.random.Generator, first: int) -> tuple[np.ndarray, np.ndarray]:
        sizes = 1 + rng.poisson(2, 100)
        ids = np.repeat(np.arange(100) + first, sizes)
        return np.repeat(rng.lognormal(0, 0.5, 100), sizes) * rng.lognormal(3, 1, ids.size), ids

    rng = np.random.default_rng(SEED)
    rejected = 0
    for _ in range(2000):
        (a, ca), (b, cb) = group(rng, 0), group(rng, 10_000)
        rejected += (
            inference.cluster_ratio_difference(a, b, cluster_a=ca, cluster_b=cb).p_value < 0.05
        )
    assert rejected == 111
    assert 0.04 <= rejected / 2000 <= 0.06


# --- 6. Dollar impact per month -------------------------------------------------------------


def test_dollar_impact_scales_difference_and_ci_bounds():
    ctx = DollarImpactContext(volume_per_month=4480.0, value_per_unit=131.78, is_rate_pp=True)
    res = run_hypothesis_test(
        binary(600, 4620),
        binary(550, 4480),
        threshold=0.5,
        dollar_context=ctx,
    )
    assert res.dollar_impact is not None
    scale = 4480.0 * 131.78 / 100.0
    assert res.dollar_impact.per_month == pytest.approx(res.result["diff_pp"] * scale)
    assert res.dollar_impact.ci_low == pytest.approx(res.result["ci_low"] * scale)
    assert res.dollar_impact.ci_high == pytest.approx(res.result["ci_high"] * scale)
    assert res.dollar_impact.ci_low <= res.dollar_impact.per_month <= res.dollar_impact.ci_high


# --- 7. Edge cases & validation -------------------------------------------------------------


def test_edge_cases_constant_groups_nans_and_invalid_inputs():
    # Constant all-zero binary groups with clustering fall back to Newcombe (non-zero width CI).
    zeros = run_hypothesis_test(
        np.zeros(40),
        np.zeros(40),
        threshold=1.0,
        cluster_a=np.arange(40),
        cluster_b=np.arange(40, 80),
        cluster_by="customer_id",
    )
    assert zeros.verdict.ci_low < 0 < zeros.verdict.ci_high
    assert zeros.verdict.p_value == pytest.approx(1.0)

    # Constant continuous groups.
    const = run_hypothesis_test([10.0] * 40, [10.0] * 40, threshold=2.0)
    assert const.verdict.estimate == 0.0 and const.verdict.state == "no_meaningful_change"

    # Missing values are dropped cleanly alongside aligned cluster IDs.
    a_nan = [1.0, np.nan, 2.0, 3.0, 4.0]
    b_nan = [2.0, 3.0, np.nan, 5.0, 6.0]
    res_nan = run_hypothesis_test(
        a_nan,
        b_nan,
        cluster_a=["c1", "c2", "c3", "c4", "c5"],
        cluster_b=["c6", "c7", "c8", "c9", "c10"],
        cluster_by="cid",
        n_boot=200,
    )
    assert [g["n"] for g in res_nan.result["groups"]] == [4, 4]
    assert any(c.name == "Complete data" for c in res_nan.interpretation.details.assumptions)

    # Validation errors.
    with pytest.raises(InsufficientDataError):
        run_hypothesis_test([1.0], [1.0, 2.0])
    with pytest.raises(ValueError, match="continuous_method"):
        run_hypothesis_test(binary(10, 40), binary(12, 40), continuous_method="quantile")
    with pytest.raises(ValueError, match="100"):
        run_hypothesis_test(binary(10, 40), binary(12, 40), threshold=100.0)
    with pytest.raises(ValueError, match="positive"):
        run_hypothesis_test([1.0, 2.0, 3.0], [2.0, 3.0, 4.0], threshold=-1.0)


def test_shared_clusters_and_anonymous_singletons_do_not_collapse():
    rng = np.random.default_rng(SEED + 71)
    # 50 customers appear in BOTH periods plus 25 None rows per group -> 100 unique clusters.
    shared_ids = [f"cust_{i}" for i in range(50)]
    base = rng.normal(0.0, 1.0, 50)
    a_shared = (rng.normal(base, 0.25) > 0).astype(float)
    b_shared = (rng.normal(base + 0.1, 0.25) > 0).astype(float)
    a_anon = rng.binomial(1, 0.4, 25).astype(float)
    b_anon = rng.binomial(1, 0.4, 25).astype(float)
    va = np.concatenate([a_shared, a_anon])
    vb = np.concatenate([b_shared, b_anon])
    ca = np.array(shared_ids + [None] * 25, dtype=object)
    cb = np.array(shared_ids + [None] * 25, dtype=object)

    out = run_hypothesis_test(
        va,
        vb,
        is_binary=True,
        cluster_a=ca,
        cluster_b=cb,
        cluster_by="customer_id",
        n_boot=500,
    )
    assert out.interpretation.details.statistics["n_clusters"] == 100.0
    assert "50 rows without a customer_id are treated as singleton clusters" in (
        " ".join(a.note for a in out.interpretation.details.assumptions)
    )


def test_mann_whitney_p_and_ci_agree_under_unequal_variances_and_complete_separation():
    # 1. Unequal variances (Behrens-Fisher): p < alpha <=> 0 not in CI across 40 seeds.
    for seed_offset in range(40):
        rng = np.random.default_rng(SEED + 500 + seed_offset)
        a = rng.normal(0.0, 1.0, 50)
        b = rng.normal(0.45, 5.0, 50)
        out = run_hypothesis_test(
            a, b, is_binary=False, continuous_method="mann_whitney", n_boot=200, seed=SEED
        )
        p = out.result["p_value"]
        lo, hi = out.result["ci_low"], out.result["ci_high"]
        excludes_zero = lo > 0 or hi < 0
        assert (p < 0.05) == excludes_zero
        assert "bootstrap_diff" not in out.charts

    # 2. Complete separation: small n=2 vs 2 (p=0.333) stays inconclusive; n=30 vs 30 is clear
    #    without falsely claiming zero-width [1.0, 1.0].
    small_sep = run_hypothesis_test(
        [1.0, 2.0], [10.0, 11.0], is_binary=False, continuous_method="mann_whitney", n_boot=200
    )
    assert small_sep.result["p_value"] == pytest.approx(1.0 / 3.0, abs=1e-6)
    assert small_sep.verdict.state == "inconclusive"
    assert small_sep.result["ci_low"] < 0.0 < small_sep.result["ci_high"]

    large_sep = run_hypothesis_test(
        np.arange(30, dtype=float),
        np.arange(100, 130, dtype=float),
        is_binary=False,
        continuous_method="mann_whitney",
        n_boot=200,
    )
    assert large_sep.verdict.state == "clear_change"
    assert 0.0 < large_sep.result["ci_low"] < 1.0


def test_small_cluster_welch_fallback_prose_and_zero_se_tost():
    # Fewer than 20 clusters: delta-method prose, no bootstrap histogram.
    rng = np.random.default_rng(SEED + 99)
    ca = np.repeat([f"a_{i}" for i in range(6)], 5)
    cb = np.repeat([f"b_{i}" for i in range(6)], 5)
    va = rng.normal(100.0, 10.0, 30)
    vb = rng.normal(105.0, 10.0, 30)
    out = run_hypothesis_test(
        va,
        vb,
        is_binary=False,
        continuous_method="welch_bca",
        cluster_a=ca,
        cluster_b=cb,
        cluster_by="customer_id",
        threshold=20.0,
        n_boot=400,
    )
    assert "delta-method" in out.result["reason"].lower()
    assert "delta-method" in out.interpretation.details.notes.lower()
    assert "bootstrap_diff" not in out.charts

    # Identical cluster means (non-constant rows, exact cr.se == 0) with G < 20 -> tost_p populated.
    va_eq = np.tile([1.0, 3.0], 6)
    vb_eq = np.tile([2.0, 4.0], 6)
    ca_eq = np.repeat([f"a_{i}" for i in range(6)], 2)
    cb_eq = np.repeat([f"b_{i}" for i in range(6)], 2)
    out_eq = run_hypothesis_test(
        va_eq,
        vb_eq,
        is_binary=False,
        continuous_method="welch_bca",
        cluster_a=ca_eq,
        cluster_b=cb_eq,
        cluster_by="customer_id",
        threshold=5.0,
        n_boot=400,
    )
    assert out_eq.verdict.state == "no_meaningful_change"
    assert out_eq.verdict.tost_p == 0.0


def test_clustered_rate_histogram_is_in_percentage_points_like_the_estimate():
    rng = np.random.default_rng(SEED)
    ca, cb = np.repeat(np.arange(100), 5), np.repeat(np.arange(100, 200), 5)
    a, b = rng.binomial(1, 0.2, 500).astype(float), rng.binomial(1, 0.3, 500).astype(float)
    res = run_hypothesis_test(
        a, b, cluster_a=ca, cluster_b=cb, cluster_by="customer_id", n_boot=1000
    )
    hist = res.charts["bootstrap_diff_pp"]
    centres = (np.array(hist["bin_edges"][:-1]) + np.array(hist["bin_edges"][1:])) / 2
    mean = float(np.average(centres, weights=hist["counts"]))
    assert res.result["diff_pp"] == pytest.approx(100 * (b.mean() - a.mean()))
    assert mean == pytest.approx(res.result["diff_pp"], abs=0.5)  # 100x too small without scale


# --- L-STATS-FIX3: very unequal, skewed groups ---------------------------------------------------


def _caveat(result) -> tuple[bool, str]:
    failed = {a.name for a in result.interpretation.details.assumptions if not a.passed}
    return "Similar group sizes for skewed values" in failed, result.interpretation.executive.action


def test_unequal_skewed_groups_carry_a_caution_and_similar_ones_do_not():
    rng = np.random.default_rng(SEED)
    small, large = rng.lognormal(3, 1, 40), rng.lognormal(3, 1, 400)
    flagged, action = _caveat(run_hypothesis_test(small, large, unit="usd"))
    assert flagged and "very unequal (40 vs 400 observations)" in action
    flagged, action = _caveat(
        run_hypothesis_test(rng.pareto(2.5, 50), rng.pareto(2.5, 1000), unit="usd")
    )
    assert flagged and "very unequal (50 vs 1,000 observations)" in action
    for a, b in (
        (rng.lognormal(3, 1, 400), rng.lognormal(3, 1, 400)),  # skewed, similar sizes
        (rng.normal(50, 5, 40), rng.normal(50, 5, 400)),  # unequal, not skewed
        (rng.lognormal(3, 1, 500), rng.lognormal(3, 1, 5000)),  # unequal, smaller group large
        (rng.pareto(2.5, 300), rng.pareto(2.5, 1000)),
        (rng.lognormal(3, 1, 60), rng.lognormal(3, 1, 60)),  # skewed and small, but balanced
    ):
        flagged, action = _caveat(run_hypothesis_test(a, b, unit="usd"))
        assert not flagged and "very unequal" not in action


def test_unequal_skewed_groups_over_reject_as_disclosed():
    """The size the caution warns about: Welch t on a true no-change comparison, 4,000 draws."""
    rng = np.random.default_rng(SEED)
    rejected = {
        "lognormal": sum(
            inference.welch_mean_difference(
                rng.lognormal(3, 1, 40), rng.lognormal(3, 1, 400)
            ).p_value
            < 0.05
            for _ in range(4000)
        ),
        "pareto": sum(
            inference.welch_mean_difference(rng.pareto(2.5, 50), rng.pareto(2.5, 1000)).p_value
            < 0.05
            for _ in range(4000)
        ),
    }
    assert rejected == {"lognormal": 396, "pareto": 466}  # 9.9% and 11.7%, not 5%
