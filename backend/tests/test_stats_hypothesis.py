"""Two-group tests, Wilson intervals and Benjamini-Hochberg against known values."""

import json
import math

import numpy as np
import pytest
from scipy import stats
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.proportion import proportion_confint, proportions_ztest

from app.main import MOCKS_DIR
from app.schemas import HypothesisResponse
from app.services import InsufficientDataError
from app.services.hypothesis import bh_fdr, compare_two_groups, run_hypothesis_test, wilson_ci


def binary(successes: int, trials: int) -> np.ndarray:
    return np.r_[np.ones(successes), np.zeros(trials - successes)]


def standardized(n: int, seed: int) -> np.ndarray:
    """A normal-looking sample with mean 0 and sample sd 1 exactly."""
    x = stats.norm.ppf((np.arange(1, n + 1) - 0.5) / n)
    x = np.random.default_rng(seed).permutation(x)
    return (x - x.mean()) / x.std(ddof=1)


# --- Wilson ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("k", "n", "low", "high"),
    [(5, 10, 23.659, 76.341), (0, 10, 0.0, 27.753), (10, 10, 72.247, 100.0), (1, 1, 20.654, 100.0)],
)
def test_wilson_ci_known_values(k, n, low, high):
    result = wilson_ci(k, n)
    assert result.ci_low_pct == pytest.approx(low, abs=0.001)
    assert result.ci_high_pct == pytest.approx(high, abs=0.001)
    assert result.rate_pct == pytest.approx(100 * k / n)


def test_wilson_ci_matches_statsmodels_at_other_levels():
    result = wilson_ci(37, 412, alpha=0.1)
    low, high = proportion_confint(37, 412, alpha=0.1, method="wilson")
    assert (result.ci_low_pct, result.ci_high_pct) == pytest.approx((100 * low, 100 * high))
    assert "90%" in result.interpretation.executive.takeaway


def test_wilson_ci_rejects_impossible_counts():
    with pytest.raises(InsufficientDataError):
        wilson_ci(0, 0)
    for k, n, alpha in ((3, 2, 0.05), (-1, 2, 0.05), (1.5, 2, 0.05), (1, 2, 1.0)):
        with pytest.raises(ValueError):
            wilson_ci(k, n, alpha)


# --- Benjamini-Hochberg ---------------------------------------------------------------------

# The worked example in Benjamini and Hochberg (1995): 4 of 15 rejected at q = 0.05.
BH_1995 = [0.0001, 0.0004, 0.0019, 0.0095, 0.0201, 0.0278, 0.0298, 0.0344, 0.0459, 0.3240,
           0.4262, 0.5719, 0.6528, 0.7590, 1.0000]  # fmt: skip


def test_bh_fdr_reproduces_the_1995_example():
    shuffled = np.random.default_rng(1).permutation(BH_1995)
    result = bh_fdr(shuffled, q=0.05)
    assert result.n_tests == 15 and result.n_rejected == 4
    assert (
        sorted(p for p, r in zip(result.p_values, result.rejected, strict=True) if r)
        == (BH_1995[:4])
    )
    assert result.q_values == pytest.approx(multipletests(shuffled, method="fdr_bh")[1])
    assert min(result.q_values) == pytest.approx(0.0015)
    assert result.interpretation.details.statistics["n_nominally_significant"] == 9


def test_bh_fdr_keeps_missing_values_out_of_the_family():
    result = bh_fdr([0.02, math.nan, 0.04], q=0.05)
    assert result.n_tests == 2
    assert result.q_values == [pytest.approx(0.04), None, pytest.approx(0.04)]
    assert result.rejected == [True, False, True]


def test_bh_fdr_edge_cases():
    with pytest.raises(InsufficientDataError):
        bh_fdr([])
    with pytest.raises(ValueError):
        bh_fdr([1.2])
    with pytest.raises(ValueError):
        bh_fdr([0.5], q=0)
    assert bh_fdr([0.9, 0.9]).n_rejected == 0


# --- Two proportions ------------------------------------------------------------------------


def test_two_proportion_z_on_the_phantom_crisis_numbers():
    result = compare_two_groups(binary(565, 4620), binary(517, 4480), names=("2026-10", "2026-11"))
    z, p = proportions_ztest([517, 565], [4480, 4620])
    assert result.test == "two_proportion_z"
    assert result.statistic == pytest.approx(z) == pytest.approx(-1.015585, abs=1e-6)
    assert result.p_value == pytest.approx(p) == pytest.approx(0.309827, abs=1e-6)
    assert result.diff == pytest.approx(-0.689259, abs=1e-6)
    assert result.relative_lift_pct == pytest.approx(-5.636, abs=0.001)
    assert result.effect_size == pytest.approx(-0.0213012, abs=1e-7)
    assert result.power == pytest.approx(0.174024, abs=1e-6)
    assert result.mde == pytest.approx(1.85835, abs=1e-4)
    first, second = result.groups
    assert (first.successes, first.n) == (565, 4620)
    assert (first.ci_low, first.ci_high) == pytest.approx((11.316, 13.206), abs=0.001)
    assert (second.ci_low, second.ci_high) == pytest.approx((10.637, 12.509), abs=0.001)
    assert not result.significant
    # Percentile bootstrap against the unpooled normal interval.
    p1, p2 = 565 / 4620, 517 / 4480
    half = 196 * math.sqrt(p1 * (1 - p1) / 4620 + p2 * (1 - p2) / 4480)
    assert result.ci_low == pytest.approx(result.diff - half, abs=0.1)
    assert result.ci_high == pytest.approx(result.diff + half, abs=0.1)
    assert "sampling noise" in result.interpretation.executive.takeaway
    assert "fisher_p_value" not in result.interpretation.details.statistics


def test_api_shapes_match_the_fixture():
    mock = json.loads((MOCKS_DIR / "statlab-hypothesis.json").read_text(encoding="utf-8"))
    analysis = run_hypothesis_test(
        binary(565, 4620),
        binary(517, 4480),
        names=("2026-10", "2026-11"),
        threshold=0.5,
        design="before_after",
    )
    assert set(analysis.result) == set(mock["result"])
    assert "power" not in analysis.result
    assert set(analysis.result["groups"][0]) == set(mock["result"]["groups"][0])
    assert set(analysis.charts) == set(mock["charts"])
    HypothesisResponse(
        result=analysis.result,
        interpretation=analysis.interpretation,
        charts=analysis.charts,
        sql=[],
        design=analysis.design,
        verdict=analysis.verdict,
        power_at_target=analysis.power_at_target,
        mde_text=analysis.mde_text,
        dollar_impact=analysis.dollar_impact,
        clustered_by=analysis.clustered_by,
        continuous_method=analysis.continuous_method,
    ).model_dump_json()


def test_significant_proportions_and_boolean_input():
    result = compare_two_groups(binary(50, 500).astype(bool), binary(100, 500).astype(bool))
    assert result.significant and result.diff == pytest.approx(10.0)
    assert result.ci_low > 0
    assert "higher than" in result.interpretation.executive.headline


def test_small_expected_counts_report_fisher():
    result = compare_two_groups(binary(1, 12), binary(5, 11))
    checks = {a.name: a.passed for a in result.interpretation.details.assumptions}
    assert checks["Expected counts of at least 10"] is False
    assert result.p_value == pytest.approx(stats.fisher_exact([[5, 6], [1, 11]]).pvalue)
    assert result.interpretation.details.statistics["z_p_value"] == pytest.approx(
        proportions_ztest([5, 1], [11, 12])[1]
    )
    assert result.power is None and result.mde is None
    assert result.interpretation.details.test.startswith("Fisher")
    assert checks["At least 30 observations per group"] is False
    assert result.interpretation.details.statistics["fisher_p_value"] == pytest.approx(
        stats.fisher_exact([[5, 6], [1, 11]]).pvalue
    )
    assert "caution" in result.interpretation.executive.action


@pytest.mark.parametrize("value", [0, 1])
def test_identical_constant_binary_groups(value):
    result = compare_two_groups([value] * 40, [value] * 50)
    assert result.test == "two_proportion_z"
    assert (result.statistic, result.p_value, result.significant) == (0.0, 1.0, False)
    assert result.relative_lift_pct == (None if value == 0 else 0.0)
    assert result.power is None and result.mde is None  # no expected successes or failures


# --- Welch ----------------------------------------------------------------------------------


def test_welch_hand_calculation():
    result = compare_two_groups([1, 2, 3, 4, 5], [2, 4, 6, 8, 10], kind="welch")
    # means 3 and 6, variances 2.5 and 10: se^2 = 2.5, df = 6.25 / (0.0625 + 1).
    assert result.statistic == pytest.approx(3 / math.sqrt(2.5))
    assert result.df == pytest.approx(6.25 / 1.0625)
    assert result.p_value == pytest.approx(2 * stats.t.sf(3 / math.sqrt(2.5), 6.25 / 1.0625))
    assert result.effect_size == pytest.approx(3 / math.sqrt(6.25))
    assert result.diff == 3 and result.relative_lift_pct == pytest.approx(100)
    low, high = stats.t.interval(0.95, 4, loc=3, scale=stats.sem([1, 2, 3, 4, 5]))
    assert (result.groups[0].ci_low, result.groups[0].ci_high) == pytest.approx((low, high))


def test_welch_power_and_mde_textbook():
    base = standardized(64, 1)
    result = compare_two_groups(base, base + 0.5)
    assert result.test == "welch_t"
    assert result.effect_size == pytest.approx(0.5)
    assert result.power == pytest.approx(0.8015, abs=0.001)  # Cohen: d = .5, 64 per group
    assert result.mde == pytest.approx(0.4991, abs=0.001)
    assert result.p_value == pytest.approx(
        stats.ttest_ind(base + 0.5, base, equal_var=False).pvalue
    )


def test_welch_power_stays_finite_for_large_samples_and_effects():
    base = standardized(15000, 2)
    small = compare_two_groups(base, base + 0.01, n_boot=200)
    assert small.mde == pytest.approx(2.8016 / math.sqrt(7500), rel=0.001)
    assert 0.05 < small.power < 0.2
    huge = compare_two_groups(base, base + 3, n_boot=200)
    assert huge.power == pytest.approx(1.0)


def test_welch_bootstrap_matches_normal_theory_and_is_seeded():
    rng = np.random.default_rng(7)
    a, b = rng.normal(100, 10, 400), rng.normal(103, 15, 500)
    result = compare_two_groups(a, b)
    se = math.sqrt(a.var(ddof=1) / 400 + b.var(ddof=1) / 500)
    assert result.ci_low == pytest.approx(result.diff - 1.96 * se, abs=0.15)
    assert result.ci_high == pytest.approx(result.diff + 1.96 * se, abs=0.15)
    assert sum(result.bootstrap.counts) == 5000
    assert len(result.bootstrap.bin_edges) == len(result.bootstrap.counts) + 1
    assert compare_two_groups(a, b).bootstrap == result.bootstrap
    assert compare_two_groups(a, b, seed=1).bootstrap != result.bootstrap


def test_forced_welch_on_constant_groups():
    different = compare_two_groups([1.5] * 40, [2.5] * 40, kind="welch")
    assert different.p_value is None and different.statistic is None
    assert not different.significant and different.effect_size is None
    assert "cannot be tested" in different.interpretation.executive.headline
    different.interpretation.model_dump_json()
    same = compare_two_groups([2.5] * 40, [2.5] * 40, kind="welch")
    assert same.p_value == 1.0 and same.diff == 0


# --- Mann-Whitney ---------------------------------------------------------------------------


def test_mann_whitney_complete_separation():
    result = compare_two_groups([1, 2, 3, 4, 5], [6, 7, 8, 9, 10], kind="mannwhitney")
    assert result.statistic == 25
    assert result.p_value == pytest.approx(2 / math.comb(10, 5))
    assert result.effect_size == 1.0 and result.effect_size_name == "rank_biserial"
    assert result.diff == 5 and result.estimand == "median_difference"
    assert (result.groups[0].ci_low, result.groups[0].ci_high) == (None, None)  # n = 5
    assert "tends to be higher" in result.interpretation.executive.headline
    assert "100% of the time" in result.interpretation.executive.takeaway


@pytest.mark.parametrize(("n", "low", "high"), [(6, 1, 6), (10, 2, 9), (25, 8, 18)])
def test_median_interval_uses_covering_order_statistics(n, low, high):
    group = compare_two_groups(np.arange(1, n + 1), np.arange(1, n + 1), kind="mannwhitney")
    assert (group.groups[0].ci_low, group.groups[0].ci_high) == (low, high)
    coverage = stats.binom.cdf(high - 1, n, 0.5) - stats.binom.cdf(low - 1, n, 0.5)
    assert coverage >= 0.95


def test_mann_whitney_noether_power_and_mde():
    a = np.arange(100.0) + 0.5
    result = compare_two_groups(a, a + 10.25, kind="mannwhitney", n_boot=200)  # no ties
    scale = math.sqrt(12 * 100 * 100 / 201)
    assert result.mde == pytest.approx(2 * (1.959964 + 0.841621) / scale, abs=1e-5)
    shift = result.effect_size / 2 * scale
    assert result.power == pytest.approx(
        stats.norm.sf(1.959964 - shift) + stats.norm.cdf(-1.959964 - shift), abs=1e-6
    )
    # The effect equal to the MDE has 80% power by construction.
    assert stats.norm.sf(1.959964 - result.mde / 2 * scale) == pytest.approx(0.8, abs=1e-4)


# --- Selection logic ------------------------------------------------------------------------


def test_auto_picks_welch_for_symmetric_data():
    rng = np.random.default_rng(3)
    result = compare_two_groups(rng.normal(0, 1, 200), rng.normal(0, 3, 200))
    assert result.test == "welch_t" and "Welch" in result.reason
    checks = result.interpretation.details.assumptions
    assert (checks[0].name, checks[0].note) == ("Test selection", result.reason)
    assert {a.name: a.passed for a in checks}["Similar spread"] is False


def test_auto_picks_mann_whitney_for_heavy_skew():
    rng = np.random.default_rng(4)
    result = compare_two_groups(rng.lognormal(0, 1.2, 500), rng.lognormal(0, 1.2, 500))
    assert result.test == "mann_whitney_u" and "skew" in result.reason


def test_auto_picks_mann_whitney_for_small_non_normal_samples():
    bimodal = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 9.5, 9.6, 9.7, 9.8, 9.9, 10.0]
    assert abs(stats.skew(bimodal)) < 2
    result = compare_two_groups(bimodal, [v + 1 for v in bimodal])
    assert result.test == "mann_whitney_u" and "Shapiro" in result.reason


def test_auto_keeps_welch_for_small_normal_samples():
    result = compare_two_groups(standardized(12, 5), standardized(12, 6) + 1)
    assert result.test == "welch_t" and "small sample" in result.reason
    assert "caution" in result.interpretation.executive.action


def test_auto_uses_ranks_when_neither_group_varies():
    result = compare_two_groups([5.0] * 30, [7.0] * 30)
    assert result.test == "mann_whitney_u" and result.significant
    same = compare_two_groups([5.0] * 30, [5.0] * 30)
    assert same.p_value == 1.0 and not same.significant


def test_missing_values_are_dropped_and_reported():
    result = compare_two_groups([1.0, np.nan, 2.0, 3.0], [2.0, 3.0, None, 5.0])
    assert (result.groups[0].n, result.groups[1].n, result.n_dropped) == (3, 3, 2)
    assert any(a.name == "Complete data" for a in result.interpretation.details.assumptions)


def test_invalid_comparisons():
    with pytest.raises(InsufficientDataError):
        compare_two_groups([1.0], [1.0, 2.0])
    with pytest.raises(InsufficientDataError):
        compare_two_groups([np.nan, np.nan], [1.0, 2.0])
    with pytest.raises(ValueError, match="0/1"):
        compare_two_groups([1.0, 2.0], [1.0, 2.0], kind="two_proportion")
    with pytest.raises(ValueError, match="unknown kind"):
        compare_two_groups([1.0, 2.0], [1.0, 2.0], kind="anova")
    with pytest.raises(ValueError, match="alpha"):
        compare_two_groups([1.0, 2.0], [1.0, 2.0], alpha=0)


# --- Verdicts must match the numbers --------------------------------------------------------


def test_sparse_counts_follow_the_exact_test():
    result = compare_two_groups(np.zeros(10), binary(4, 10))
    assert result.statistic == pytest.approx(2.236, abs=0.001)  # z alone would give p = 0.025
    assert result.p_value == pytest.approx(0.0867, abs=0.0001) and not result.significant
    assert "No reliable difference" in result.interpretation.executive.headline


@pytest.mark.parametrize(("sd_a", "sd_b", "shift"), [(10, 1, 3), (1, 10, 2)])
def test_welch_power_with_unequal_variances_matches_simulation(sd_a, sd_b, shift):
    a, b = sd_a * standardized(20, 1), shift + sd_b * standardized(200, 2)
    result = compare_two_groups(a, b, kind="welch", n_boot=200)

    def simulated(difference: float) -> float:
        rng = np.random.default_rng(21)
        x = rng.normal(0, sd_a, (20000, 20))
        y = rng.normal(difference, sd_b, (20000, 200))
        return float((stats.ttest_ind(y, x, axis=1, equal_var=False).pvalue < 0.05).mean())

    assert result.power == pytest.approx(simulated(shift), abs=0.02)
    assert simulated(result.mde) == pytest.approx(0.8, abs=0.02)


def test_rank_power_accounts_for_ties():
    def sample(rng, share):
        return np.where(rng.random(200) < share, rng.lognormal(3, 1, 200), 0.0)

    # Exactly 5% and 10% non-zero values.
    a = np.r_[np.zeros(190), np.linspace(1, 50, 10)]
    b = np.r_[np.zeros(180), np.linspace(1.5, 50.5, 20)]
    result = compare_two_groups(a, b, kind="mannwhitney", n_boot=200)
    rng = np.random.default_rng(22)
    simulated = np.mean(
        [
            stats.mannwhitneyu(sample(rng, 0.10), sample(rng, 0.05)).pvalue < 0.05
            for _ in range(2000)
        ]
    )
    assert result.power == pytest.approx(simulated, abs=0.06)


def test_small_tied_samples_use_a_permutation_p_value():
    result = compare_two_groups([5.0] * 3, [7.0] * 3)
    assert result.p_value == pytest.approx(2 / math.comb(6, 3)) and not result.significant


def test_equal_medians_are_not_described_as_a_higher_value():
    a = np.r_[np.zeros(800), np.linspace(1, 40, 200)]
    b = np.r_[np.zeros(700), np.linspace(1, 40, 300)]
    result = compare_two_groups(a, b, names=("control", "promo"))
    assert result.test == "mann_whitney_u" and result.diff == 0
    assert result.interpretation.executive.headline.startswith("promo tends to be higher")
    assert "bootstrap interval" not in result.interpretation.executive.takeaway  # degenerate


def test_no_successes_anywhere_does_not_claim_a_zero_width_interval():
    result = compare_two_groups(np.zeros(20), np.zeros(20))
    wilson_high = wilson_ci(0, 20).ci_high_pct
    assert (result.ci_low, result.ci_high) == pytest.approx((-wilson_high, wilson_high))
    assert "Newcombe interval" in result.interpretation.executive.takeaway
    assert "Fisher" in result.as_api_result()["reason"]


def test_notes_name_the_interval_that_was_used():
    fallback = compare_two_groups([0] * 40, [0] * 50).interpretation.details.notes
    assert "Newcombe" in fallback and "bootstrap interval" not in fallback
    assert "percentile bootstrap" not in fallback
    usual = compare_two_groups(binary(50, 500), binary(70, 500)).interpretation.details.notes
    assert usual.startswith("The interval for the difference is a seeded percentile bootstrap and")


@pytest.mark.parametrize("alpha", [0.8, 0.9])
@pytest.mark.parametrize("kind", ["two_proportion", "mannwhitney", "welch"])
def test_no_detectable_effect_when_alpha_reaches_the_target_power(kind, alpha):
    if kind == "two_proportion":
        a, b = binary(200, 1000), binary(230, 1000)
    else:
        a, b = standardized(60, 1), standardized(60, 2) + 0.2
    result = compare_two_groups(a, b, kind, alpha=alpha, n_boot=200)
    assert result.mde is None and result.power is not None
    assert "could reliably detect" not in result.interpretation.executive.action


@pytest.mark.parametrize("bad", [math.inf, -math.inf])
def test_infinities_are_rejected_not_treated_as_missing(bad):
    with pytest.raises(ValueError, match="between 0 and 1"):
        bh_fdr([0.01, bad])
    with pytest.raises(ValueError, match="whole numbers"):
        wilson_ci(1, bad)
    with pytest.raises(ValueError, match="whole numbers"):
        wilson_ci(bad, 10)
