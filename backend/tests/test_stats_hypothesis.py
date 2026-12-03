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
from app.services.hypothesis import bh_fdr, compare_two_groups, wilson_ci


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
    result = compare_two_groups(binary(565, 4620), binary(517, 4480))
    payload, charts = result.as_api_result(), result.as_api_charts()
    assert set(payload) == set(mock["result"])
    assert set(payload["groups"][0]) == set(mock["result"]["groups"][0])
    assert set(charts) == set(mock["charts"])
    HypothesisResponse(
        result=payload, interpretation=result.interpretation, charts=charts, sql=[]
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
    assert 0 <= result.mde <= 100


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
    assert (result.groups[0].ci_low, result.groups[0].ci_high) == (1, 5)


def test_mann_whitney_noether_power_and_mde():
    a = np.arange(100.0) + 0.5
    result = compare_two_groups(a, a + 10, kind="mannwhitney", n_boot=200)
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
