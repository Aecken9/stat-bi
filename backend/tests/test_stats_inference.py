"""The Wave 5 inference toolkit against independent calculations (scipy, statsmodels, by hand).

Audit recomputations (docs/stats-audit.md) are asserted where the brief names them.
"""

import math

import numpy as np
import pandas as pd
import pytest
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy import optimize, special, stats
from statsmodels.stats.contingency_tables import StratifiedTable
from statsmodels.stats.power import NormalIndPower
from statsmodels.stats.proportion import confint_proportions_2indep, power_proportions_2indep
from statsmodels.stats.rates import test_poisson_2indep as poisson_2indep
from statsmodels.stats.stattools import medcouple as sm_medcouple
from statsmodels.stats.weightstats import ttost_ind

from app.services import SEED, InsufficientDataError
from app.services.inference import (
    _fit_variances,
    adjusted_boxplot_fences,
    bca_mean,
    bca_mean_difference,
    block_bootstrap_test,
    block_length_ar1,
    cluster_ratio,
    cluster_ratio_difference,
    cochran_mantel_haenszel,
    concentration,
    cooks_distance,
    cusum_statistic,
    e_value,
    hierarchical_shrinkage,
    mde_sentence,
    mean_mde,
    mean_power,
    medcouple,
    per_day_change,
    per_day_rate_change,
    proportion_difference,
    proportion_mde,
    proportion_power,
    quantile_difference,
    rate_mix_breakdown,
    revenue_bridge,
    sample_size,
    score_z,
    sign_test,
    tost_means,
    tost_normal,
    tost_proportions,
    verdict,
    wild_cluster_bootstrap_diff,
    wild_cluster_tost_p,
)
from app.services.modeling import kitagawa_decomposition

# Oct -> Nov conversion in the audits: 600 orders / 4,620 sessions, then 550 / 4,480.
OCT, NOV = (600, 4620), (550, 4480)


# --- 1. Verdict and TOST ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ci", "expected", "excludes", "within"),
    [
        ((0.2, 1.4), "clear_change", True, False),  # excludes 0, reaches past the threshold
        ((-1.4, -0.1), "clear_change", True, False),
        ((0.05, 0.3), "no_meaningful_change", True, True),  # real but inside +/-0.5: not worth it
        ((-0.3, 0.4), "no_meaningful_change", False, True),
        ((-2.08, 0.66), "inconclusive", False, False),  # the audit's Nov conversion change
        ((-0.5, 0.2), "inconclusive", False, False),  # touching the threshold is not inside it
        ((0.0, 0.8), "inconclusive", False, False),  # 0 on a bound spans 0
    ],
)
def test_verdict_three_states(ci, expected, excludes, within):
    result = verdict(sum(ci) / 2, *ci, threshold=0.5)
    assert result.state == expected
    assert (result.excludes_zero, result.within_threshold) == (excludes, within)


def test_verdict_excludes_zero_but_inside_threshold_is_no_meaningful_change():
    # API.md Wave 5 pin 1: no_meaningful_change wins over clear_change.
    result = verdict(0.2, 0.1, 0.3, 0.5, p_value=0.001, tost_p=0.0001)
    assert result.state == "no_meaningful_change"
    assert result.excludes_zero and result.within_threshold
    assert result.p_agrees and result.tost_agrees
    assert "real but small" in result.reason
    # Without a threshold there is no equivalence: the same interval is a clear change.
    assert verdict(0.2, 0.1, 0.3, None).state == "clear_change"
    assert verdict(0.0, -0.1, 0.1, None).state == "inconclusive"


def test_verdict_cross_checks_p_values():
    agree = verdict(-0.71, -2.08, 0.66, 0.5, p_value=0.308, tost_p=0.6)
    assert agree.p_agrees and agree.tost_agrees
    disagree = verdict(0.8, 0.1, 1.5, 0.5, p_value=0.2)
    assert disagree.p_agrees is False
    # At a 90% level the equivalence cut-off is tost_p < 0.05.
    ninety = verdict(0.1, -0.2, 0.4, 0.5, tost_p=0.04, ci_level=0.90)
    assert ninety.tost_agrees and ninety.ci_level == 0.90
    assert verdict(0.1, -0.2, 0.4, 0.5, tost_p=0.03).tost_agrees is False  # 0.03 >= 0.025
    assert verdict(0.1, -0.2, 0.4, None, tost_p=0.01).tost_agrees is None
    with pytest.raises(ValueError):
        verdict(0.0, 1.0, -1.0, 0.5)
    with pytest.raises(ValueError):
        verdict(0.0, -1.0, 1.0, 0.0)


def test_verdict_state_agrees_with_tost_at_half_the_level():
    """The 95% interval inside +/-threshold <=> TOST p < 0.025, for means and proportions."""
    rng = np.random.default_rng(SEED)
    for _ in range(40):
        a, b = rng.normal(10, 3, 40), rng.normal(10 + rng.normal(0, 0.8), 3, 50)
        test = tost_means(a, b, 1.5, alpha=0.025)
        result = verdict(test.estimate, test.ci_low, test.ci_high, 1.5, tost_p=test.p_value)
        assert result.tost_agrees
        if abs(test.estimate) >= 1.5:
            assert test.p_value >= 0.5
    for _ in range(100):
        na, nb = rng.integers(200, 3000, size=2)
        ka, kb = rng.binomial(na, 0.13), rng.binomial(nb, rng.uniform(0.1, 0.16))
        ci = proportion_difference(ka, na, kb, nb)
        test = tost_proportions(ka, na, kb, nb, 1.5, alpha=0.025)
        assert (test.ci_low, test.ci_high) == pytest.approx((ci.ci_low_pp, ci.ci_high_pp))
        result = verdict(ci.diff_pp, ci.ci_low_pp, ci.ci_high_pp, 1.5, tost_p=test.p_value)
        assert result.tost_agrees
        if abs(ci.diff_pp) >= 1.5:
            assert test.p_value >= 0.5


def test_tost_means_matches_statsmodels():
    rng = np.random.default_rng(SEED)
    a, b = rng.normal(10, 3, 50), rng.normal(10.5, 4, 70)
    result = tost_means(a, b, 2.0)
    p, lower, upper = ttost_ind(b, a, -2.0, 2.0, usevar="unequal")
    assert result.p_value == pytest.approx(p, rel=1e-10)
    assert result.p_lower == pytest.approx(lower[1], rel=1e-10)
    assert result.p_upper == pytest.approx(upper[1], rel=1e-10)
    assert result.df == pytest.approx(lower[2], rel=1e-10)
    # The 90% Welch interval matches TOST at 5%: inside +/-2 exactly when equivalent.
    welch = stats.ttest_ind(b, a, equal_var=False).confidence_interval(0.90)
    assert (result.ci_low, result.ci_high) == pytest.approx((welch.low, welch.high), rel=1e-10)
    assert result.equivalent == (-2 < result.ci_low and result.ci_high < 2)


def _score_z_by_hand(ka, na, kb, nb, delta):
    """Farrington-Manning z with the restricted MLE found numerically (not the closed form).

    Maximize k_b ln p + (n_b - k_b) ln(1 - p) + k_a ln(p - delta) + (n_a - k_a) ln(1 - p + delta)
    over p = p_b, then z = (p^_b - p^_a - delta) / sqrt(p~_b q~_b / n_b + p~_a q~_a / n_a).
    """

    def nll(p):
        q = p - delta
        return -(
            kb * np.log(p) + (nb - kb) * np.log1p(-p) + ka * np.log(q) + (na - ka) * np.log1p(-q)
        )

    low, high = max(0.0, delta) + 1e-12, min(1.0, 1 + delta) - 1e-12
    p_b = optimize.minimize_scalar(nll, bounds=(low, high), method="bounded",
                                   options={"xatol": 1e-13}).x  # fmt: skip
    p_a = p_b - delta
    se = math.sqrt(p_b * (1 - p_b) / nb + p_a * (1 - p_a) / na)
    return (kb / nb - ka / na - delta) / se


@pytest.mark.parametrize("delta", [-0.025, -0.01, 0.0, 0.015, 0.03])
def test_score_z_matches_numerical_restricted_mle(delta):
    # statsmodels 0.15's closed form for delta != 0 has a coefficient typo (count0 for nobs0),
    # so the reference here is the likelihood maximized numerically.
    assert score_z(*OCT, *NOV, delta) == pytest.approx(
        _score_z_by_hand(*OCT, *NOV, delta), abs=1e-6
    )


def test_tost_proportions_audit_numbers():
    # At a 0.5 pp threshold the Nov change is far from shown equivalent; at 2.5 pp it is.
    tight = tost_proportions(*OCT, *NOV, 0.5)
    assert not tight.equivalent and tight.p_value > 0.5
    newcombe = tost_proportions(*OCT, *NOV, 2.5)
    assert newcombe.equivalent and newcombe.p_value == pytest.approx(0.00512, abs=2e-4)
    wide = tost_proportions(*OCT, *NOV, 2.5, method="score")
    assert wide.p_lower == pytest.approx(
        stats.norm.sf(_score_z_by_hand(*OCT, *NOV, -0.025)), rel=1e-5
    )
    assert wide.p_upper == pytest.approx(
        stats.norm.cdf(_score_z_by_hand(*OCT, *NOV, 0.025)), rel=1e-5
    )
    assert wide.equivalent and wide.p_value == pytest.approx(0.00512, abs=1e-5)
    low, high = confint_proportions_2indep(*NOV, *OCT, method="newcomb", alpha=0.10)
    assert (wide.ci_low, wide.ci_high) == pytest.approx((100 * low, 100 * high), abs=1e-9)


# --- 2. Newcombe interval with the score test ------------------------------------------------


def test_proportion_difference_audit_oct_nov():
    result = proportion_difference(*OCT, *NOV)
    assert result.diff_pp == pytest.approx(-0.710, abs=1e-3)
    assert result.z == pytest.approx(-1.019, abs=1e-3)
    low, high = confint_proportions_2indep(*NOV, *OCT, method="newcomb")
    assert (result.ci_low_pp, result.ci_high_pp) == pytest.approx((100 * low, 100 * high), abs=1e-9)
    # Close to the audit's Wald interval, -2.08 to +0.65 pp.
    assert result.ci_low_pp == pytest.approx(-2.08, abs=0.01)
    assert result.ci_high_pp == pytest.approx(0.65, abs=0.01)
    assert result.score_consistent
    assert result.p_value_score == pytest.approx(0.308, abs=1e-3)
    assert result.p_value == pytest.approx(result.p_value_score, abs=1e-3)
    assert result.relative_pct == pytest.approx(100 * (550 / 4480) / (600 / 4620) - 100)


def test_newcombe_published_example():
    # Newcombe (1998), Table II, example (a): 56/70 vs 48/80, method 10 gives 0.0524 to 0.3339.
    result = proportion_difference(48, 80, 56, 70)
    assert result.ci_low_pp == pytest.approx(5.24, abs=0.005)
    assert result.ci_high_pp == pytest.approx(33.39, abs=0.005)


def test_newcombe_inverted_p_always_agrees_with_interval():
    rng = np.random.default_rng(SEED)
    for _ in range(200):
        na, nb = rng.integers(5, 80, size=2)
        ka, kb = rng.integers(0, na + 1), rng.integers(0, nb + 1)
        result = proportion_difference(ka, na, kb, nb)
        excludes = result.ci_low_pp > 0 or result.ci_high_pp < 0
        assert (result.p_value < 0.05) == excludes
    # The verifier's case: the pooled score test says 0.040, the interval spans 0.
    small = proportion_difference(12, 13, 54, 54)
    assert small.p_value_score == pytest.approx(0.040, abs=1e-3)
    assert small.ci_low_pp < 0 and small.p_value == pytest.approx(0.097, abs=1e-3)
    assert not small.score_consistent
    edge = proportion_difference(0, 10, 0, 10)
    assert edge.p_value == 1.0 and edge.ci_low_pp < 0 < edge.ci_high_pp
    with pytest.raises(InsufficientDataError):
        proportion_difference(0, 0, 1, 2)
    with pytest.raises(ValueError):
        proportion_difference(5, 4, 1, 2)


# --- 3. Cluster-robust ratio -----------------------------------------------------------------


def _clustered_sessions(rng, clusters=300, anonymous=600, a=0.5, b=3.0):
    """Sessions from customers with their own conversion rate (Beta(a, b)), plus one-session
    anonymous visitors (id None). Visitors' rates are drawn from the same Beta."""
    sizes = np.r_[1 + rng.poisson(4, clusters), np.ones(anonymous, dtype=int)]
    rates = rng.beta(a, b, sizes.size)
    owner = np.repeat(np.arange(sizes.size), sizes)
    y = (rng.random(owner.size) < rates[owner]).astype(float)
    ids = owner.astype(object)
    ids[owner >= clusters] = None
    return y, ids, owner


def _codes(ids):
    return np.array([i if i is not None else 10**6 + k for k, i in enumerate(ids)])


def test_cluster_ratio_matches_statsmodels_cluster_ols():
    rng = np.random.default_rng(SEED)
    y, ids, _ = _clustered_sessions(rng, clusters=80)
    result = cluster_ratio(y, cluster=ids)
    fit = sm.OLS(y, np.ones(y.size)).fit(cov_type="cluster", cov_kwds={"groups": _codes(ids)})
    # One parameter: statsmodels' factor G/(G-1) * (N-1)/(N-K) reduces to G/(G-1), as here.
    assert result.ratio == pytest.approx(fit.params[0])
    assert result.se == pytest.approx(fit.bse[0], rel=1e-10)
    assert result.n_clusters == len(set(_codes(ids)))
    iid = math.sqrt(y.mean() * (1 - y.mean()) / (y.size - 1))
    assert result.se_iid == pytest.approx(iid, rel=1e-10)
    assert result.design_effect > 1.2  # customers differ, so sessions are not independent


def test_cluster_ratio_with_denominators_matches_wls():
    # Orders / sessions per day-customer row: WLS of y/n on 1 with weights n is sum y / sum n.
    rng = np.random.default_rng(SEED + 1)
    n = rng.integers(1, 6, 400).astype(float)
    y = rng.binomial(n.astype(int), 0.15).astype(float)
    groups = rng.integers(0, 60, 400)
    result = cluster_ratio(y, n, groups)
    fit = sm.WLS(y / n, np.ones(400), weights=n).fit(
        cov_type="cluster", cov_kwds={"groups": groups}
    )
    assert result.ratio == pytest.approx(y.sum() / n.sum())
    assert result.se == pytest.approx(fit.bse[0], rel=1e-10)


def test_cluster_ratio_difference_with_shared_customers():
    rng = np.random.default_rng(SEED + 2)
    y, ids, _ = _clustered_sessions(rng, clusters=120)
    month = rng.integers(0, 2, y.size)  # the same customer appears in both months
    result = cluster_ratio_difference(
        y[month == 0], y[month == 1], cluster_a=ids[month == 0], cluster_b=ids[month == 1]
    )
    design = sm.add_constant(month.astype(float))
    fit = sm.OLS(y, design).fit(cov_type="cluster", cov_kwds={"groups": _codes(ids)})
    n = y.size
    assert result.diff == pytest.approx(fit.params[1])
    # statsmodels also multiplies by (N-1)/(N-K) with K = 2 regressors.
    assert result.se == pytest.approx(fit.bse[1] / math.sqrt((n - 1) / (n - 2)), rel=1e-10)
    g = result.n_clusters
    assert result.df == g - 1
    assert result.p_value == pytest.approx(2 * stats.t.sf(abs(result.diff / result.se), g - 1))
    q = stats.t.isf(0.025, g - 1)
    assert result.ci_high == pytest.approx(result.diff + q * result.se)
    assert result.relative_ci_low_pct < result.relative_pct < result.relative_ci_high_pct


def test_cluster_ratio_difference_without_ids_is_the_unpooled_z():
    ya = np.r_[np.ones(600), np.zeros(4020)]
    yb = np.r_[np.ones(550), np.zeros(3930)]
    result = cluster_ratio_difference(ya, yb)
    pa, pb = 600 / 4620, 550 / 4480
    wald = math.sqrt(pa * (1 - pa) / 4619 + pb * (1 - pb) / 4479)  # G/(G-1) per group, ~ n-1
    assert result.se == pytest.approx(wald, rel=2e-4)
    assert result.n_clusters == 4620 + 4480


def test_cluster_ratio_drops_missing_rows_and_needs_two_clusters():
    result = cluster_ratio([1, 0, np.nan, 1, 0], cluster=["x", "x", "y", None, "y"])
    assert result.n_rows == 4 and result.n_dropped == 1 and result.n_clusters == 3
    with pytest.raises(InsufficientDataError):
        cluster_ratio([1, 0, 1], cluster=["x", "x", "x"])


def test_cluster_ratio_ci_coverage_simulation():
    """95% intervals cover the true rate 93-97% of the time; the iid interval does not.

    Each customer's rate is Beta(0.5, 3), independent of their session count, so the target
    E[sum y] / E[sum n] is the Beta mean 0.5 / 3.5.
    """
    rng = np.random.default_rng(SEED)
    truth = 0.5 / 3.5
    covered = covered_iid = 0
    draws = 1000
    for _ in range(draws):
        y, ids, _ = _clustered_sessions(rng)
        result = cluster_ratio(y, cluster=ids)
        covered += result.ci_low <= truth <= result.ci_high
        half_iid = 1.959964 * result.se_iid
        covered_iid += abs(result.ratio - truth) <= half_iid
    assert 0.93 <= covered / draws <= 0.97
    assert covered_iid / draws < 0.90


# --- 4. Bootstrap intervals ------------------------------------------------------------------


def _money(rng, n, mu=3.0, sigma=1.0):
    return rng.lognormal(mu, sigma, n)


def test_bca_mean_matches_scipy():
    x = _money(np.random.default_rng(SEED), 60)
    ours = bca_mean(x, n_boot=40000)
    ref = stats.bootstrap((x,), np.mean, n_resamples=40000, method="BCa",
                          rng=np.random.default_rng(1)).confidence_interval  # fmt: skip
    width = ref.high - ref.low
    assert ours.estimate == pytest.approx(x.mean())
    assert ours.ci_low == pytest.approx(ref.low, abs=0.03 * width)
    assert ours.ci_high == pytest.approx(ref.high, abs=0.03 * width)
    # Right skew: the BCa interval reaches further above the mean than below it.
    assert ours.ci_high - ours.estimate > ours.estimate - ours.ci_low
    # The jackknife acceleration in closed form: a = sum U^3 / (6 (sum U^2)^1.5), U = x - mean.
    u = x - x.mean()
    assert ours.acceleration == pytest.approx(np.sum(u**3) / (6 * np.sum(u**2) ** 1.5), rel=1e-9)


def test_bca_mean_difference_matches_scipy_and_its_p_value():
    rng = np.random.default_rng(SEED + 3)
    a, b = _money(rng, 60), _money(rng, 80, mu=3.3)
    ours = bca_mean_difference(a, b, n_boot=40000)
    ref = stats.bootstrap(
        (b, a), lambda y, x, axis: y.mean(axis) - x.mean(axis), n_resamples=40000,
        method="BCa", rng=np.random.default_rng(1),
    ).confidence_interval  # fmt: skip
    width = ref.high - ref.low
    assert ours.estimate == pytest.approx(b.mean() - a.mean())
    assert ours.ci_low == pytest.approx(ref.low, abs=0.03 * width)
    assert ours.ci_high == pytest.approx(ref.high, abs=0.03 * width)
    # The p-value is the alpha at which the BCa interval's edge reaches 0.
    edge = bca_mean_difference(a, b, n_boot=40000, alpha=ours.p_value)
    assert min(abs(edge.ci_low), abs(edge.ci_high)) == pytest.approx(0, abs=0.01 * width)
    # Same seed, same answer.
    assert bca_mean_difference(a, b, n_boot=40000) == ours


def test_bca_p_value_floor_and_validation():
    rng = np.random.default_rng(SEED)
    far = bca_mean_difference(rng.normal(0, 1, 50), rng.normal(10, 1, 50), n_boot=500)
    assert far.p_value == far.p_floor == 1 / 500
    with pytest.raises(InsufficientDataError):
        bca_mean([1.0, 2.0])
    with pytest.raises(ValueError):
        bca_mean([1.0, 2.0, 3.0], n_boot=10)


def test_bca_mean_ci_coverage_simulation():
    """95% BCa intervals for a log-normal(0, 0.5) mean, n = 100, cover exp(0.125) 93-97%."""
    rng = np.random.default_rng(SEED)
    truth = math.exp(0.5**2 / 2)
    covered = 0
    for _ in range(1000):
        x = rng.lognormal(0, 0.5, 100)
        result = bca_mean(x, n_boot=999, seed=int(rng.integers(2**31)))
        covered += result.ci_low <= truth <= result.ci_high
    assert 0.93 <= covered / 1000 <= 0.97


def test_quantile_difference_matches_scipy_percentile():
    rng = np.random.default_rng(SEED + 4)
    a, b = _money(rng, 120), _money(rng, 150, mu=3.2)
    ours = quantile_difference(a, b, n_boot=20000)
    ref = stats.bootstrap(
        (b, a), lambda y, x, axis: np.median(y, axis) - np.median(x, axis), n_resamples=20000,
        method="percentile", rng=np.random.default_rng(1),
    ).confidence_interval  # fmt: skip
    width = ref.high - ref.low
    assert ours.estimate == pytest.approx(np.median(b) - np.median(a))
    assert ours.ci_low == pytest.approx(ref.low, abs=0.04 * width)
    assert ours.ci_high == pytest.approx(ref.high, abs=0.04 * width)
    assert (ours.p_value < 0.05) == (ours.ci_low > 0 or ours.ci_high < 0)
    p90 = quantile_difference(a, b, 0.9, n_boot=500)
    assert p90.estimate == pytest.approx(np.quantile(b, 0.9) - np.quantile(a, 0.9))


# --- 5. Power ---------------------------------------------------------------------------------


def test_proportion_mde_audit_number():
    # Audit: at a 12.99% baseline, a monthly comparison (4,620 vs 4,480) detects about 1.9 pp.
    result = proportion_mde(600 / 4620, 4620, 4480)
    assert result.mde_decrease == pytest.approx(1.91, abs=0.01)
    assert result.mde_increase == pytest.approx(2.04, abs=0.01)
    assert result.mde == result.mde_increase
    assert result.relative_pct == pytest.approx(100 * result.mde / 12.987, rel=1e-3)
    for effect in (result.mde_increase, -result.mde_decrease):
        # statsmodels: p1 = prop2 + diff in the group of size nobs1.
        ref = power_proportions_2indep(effect / 100, 600 / 4620, 4480, ratio=4620 / 4480)
        assert ref.power == pytest.approx(0.8, abs=1e-8)
    sentence = mde_sentence(result, comparison="a monthly comparison")
    assert sentence == (
        "At this volume a monthly comparison can reliably detect changes of 2.04 pp (about 15.7%)."
    )


def test_proportion_power_and_sample_size_match_statsmodels():
    power = proportion_power(0.13, 1.0, 9000, 9000)
    ref = power_proportions_2indep(0.01, 0.13, 9000, ratio=1.0).power
    assert power == pytest.approx(ref, rel=1e-10)
    n = sample_size(lambda m: proportion_power(0.13, 1.0, m, m))
    assert power_proportions_2indep(0.01, 0.13, n, ratio=1.0).power >= 0.8
    assert power_proportions_2indep(0.01, 0.13, n - 1, ratio=1.0).power < 0.8


def test_mean_power_mde_and_sample_size_match_statsmodels():
    sd = 40.0
    engine = NormalIndPower()
    assert mean_power(5.0, sd, 300, 450) == pytest.approx(
        engine.power(5.0 / sd, 300, 0.05, ratio=1.5), rel=1e-10
    )
    mde = mean_mde(sd, 300, 450, baseline=80.0)
    d = engine.solve_power(nobs1=300, alpha=0.05, power=0.8, ratio=1.5)
    assert mde.mde == pytest.approx(d * sd, rel=1e-6)
    assert mde.relative_pct == pytest.approx(100 * d * sd / 80.0, rel=1e-6)
    n = sample_size(lambda m: mean_power(5.0, sd, m, m))
    assert n == math.ceil(engine.solve_power(5.0 / sd, alpha=0.05, power=0.8, ratio=1.0))
    assert "$" in mde_sentence(mde, unit="usd")


# --- 6. Per-day normalization -----------------------------------------------------------------


def test_per_day_rate_change_audit_sessions():
    # Audit: sessions per day 4,620/31 vs 4,480/30: -3.0% total, +0.2% per day, z ~ 0.10.
    result = per_day_rate_change(4620, 31, 4480, 30)
    ref = poisson_2indep(4480, 30, 4620, 31, method="wald", compare="diff")
    assert result.statistic == pytest.approx(ref.statistic, rel=1e-10)
    assert result.p_value == pytest.approx(ref.pvalue, rel=1e-10)
    assert result.statistic == pytest.approx(0.10, abs=0.01)
    assert result.p_value == pytest.approx(0.92, abs=0.01)
    assert result.total_change_pct == pytest.approx(-3.03, abs=0.01)
    assert result.relative_pct == pytest.approx(0.20, abs=0.01)


def _oct_nov(weekend_lift=60.0, change=0.0, noise=0.0, seed=SEED):
    """Daily sessions for Oct and Nov 2026 with a weekend bump (weekend days: Oct 9, Nov 9)."""
    rng = np.random.default_rng(seed)
    out = []
    for start, end, shift in (
        ("2026-10-01", "2026-10-31", 0.0),
        ("2026-11-01", "2026-11-30", change),
    ):
        dates = pd.date_range(start, end)
        level = (
            150 + shift + weekend_lift * (dates.day_of_week >= 5) + rng.normal(0, noise, dates.size)
        )
        out += [level, dates]
    return out


def test_per_day_change_weekday_adjustment_removes_calendar_artifact():
    a, da, b, db = _oct_nov()
    naive = per_day_change(a, b)
    adjusted = per_day_change(a, b, dates_a=da, dates_b=db)
    # Oct has 9 weekend days of 31, Nov 9 of 30: the raw per-day means differ, the process doesn't.
    assert naive.diff_per_day == pytest.approx(60 * (9 / 30 - 9 / 31))
    assert adjusted.dow_adjusted and adjusted.diff_per_day == pytest.approx(0, abs=1e-9)


def test_per_day_change_matches_statsmodels_ols_and_scipy_welch():
    a, da, b, db = _oct_nov(change=6.0, noise=12.0)
    adjusted = per_day_change(a, b, dates_a=da, dates_b=db)
    frame = pd.DataFrame({"y": np.r_[a, b], "nov": np.r_[np.zeros(31), np.ones(30)],
                          "dow": np.r_[da.day_of_week, db.day_of_week]})  # fmt: skip
    fit = smf.ols("y ~ nov + C(dow)", frame).fit()
    assert adjusted.diff_per_day == pytest.approx(fit.params["nov"], rel=1e-10)
    assert adjusted.se == pytest.approx(fit.bse["nov"], rel=1e-10)
    assert adjusted.p_value == pytest.approx(fit.pvalues["nov"], rel=1e-8)
    low, high = fit.conf_int().loc["nov"]
    assert (adjusted.ci_low, adjusted.ci_high) == pytest.approx((low, high), rel=1e-10)
    # Baseline: Oct's level at equal weekday weights.
    base = fit.params["Intercept"] + sum(fit.params.get(f"C(dow)[T.{d}]", 0) for d in range(7)) / 7
    assert adjusted.level_a == pytest.approx(base)
    assert adjusted.relative_pct == pytest.approx(100 * fit.params["nov"] / base)
    # Pin 2's flow estimate stays available: total / calendar days, and their ratio.
    assert adjusted.per_day_a == pytest.approx(a.sum() / 31)
    assert adjusted.raw_relative_pct == pytest.approx(100 * ((b.sum() / 30) / (a.sum() / 31) - 1))
    # TOST on the relative change matches its interval: inside +/-5% <=> tost p < alpha/2.
    rel = adjusted.relative_pct
    ci_level_q = stats.t.isf(0.025, adjusted.df)
    assert adjusted.relative_ci_high_pct == pytest.approx(
        rel + ci_level_q * adjusted.relative_se_pct
    )
    test = tost_normal(rel, adjusted.relative_se_pct, 5.0, df=adjusted.df, alpha=0.025)
    assert (test.ci_low, test.ci_high) == pytest.approx(
        (adjusted.relative_ci_low_pct, adjusted.relative_ci_high_pct)
    )
    welch = per_day_change(a, b)
    ref = stats.ttest_ind(b, a, equal_var=False)
    assert welch.p_value == pytest.approx(ref.pvalue, rel=1e-10)
    ci = ref.confidence_interval()
    assert (welch.ci_low, welch.ci_high) == pytest.approx((ci.low, ci.high), rel=1e-10)
    with pytest.raises(ValueError):
        per_day_change([1.0, np.nan, 3.0], [1.0, 2.0])


# --- 7. Revenue bridge ------------------------------------------------------------------------


def _daily_funnel(rng, days, traffic=150.0, conversion=0.13, aov=80.0):
    sessions = rng.poisson(traffic, days).astype(float)
    orders = rng.binomial(sessions.astype(int), conversion).astype(float)
    revenue = np.array([rng.lognormal(math.log(aov) - 0.32, 0.8, int(k)).sum() for k in orders])
    return sessions, orders, revenue


def test_revenue_bridge_components_sum_to_total():
    rng = np.random.default_rng(SEED)
    a = _daily_funnel(rng, 31)
    b = _daily_funnel(rng, 30, conversion=0.12, aov=85.0)
    bridge = revenue_bridge(*a, *b, n_boot=2000)
    logs = {c.name: c.log_change for c in bridge.components}
    assert sum(logs.values()) == pytest.approx(bridge.total_log_change, abs=1e-12)
    assert bridge.total_log_change == pytest.approx(math.log(b[2].sum() / a[2].sum()))
    assert logs["calendar_days"] == pytest.approx(math.log(30 / 31))
    assert logs["traffic_per_day"] == pytest.approx(math.log((b[0].sum() / 30) / (a[0].sum() / 31)))
    assert logs["conversion"] == pytest.approx(
        math.log((b[1].sum() / b[0].sum()) / (a[1].sum() / a[0].sum()))
    )
    assert logs["aov"] == pytest.approx(
        math.log((b[2].sum() / b[1].sum()) / (a[2].sum() / a[1].sum()))
    )
    days = bridge.components[0]
    assert days.ci_low is None and days.usd_ci_low is None
    assert sum(c.share_of_total for c in bridge.components) == pytest.approx(1.0)
    for c in bridge.components[1:]:
        assert c.ci_low < c.log_change < c.ci_high
    # LMDI: effect_usd = L(R_b, R_a) * log change, L(x, y) = (x - y) / ln(x / y); sums to R_b - R_a.
    total_a, total_b = a[2].sum(), b[2].sum()
    weight = (total_b - total_a) / math.log(total_b / total_a)
    assert bridge.components[2].effect_usd == pytest.approx(weight * logs["conversion"])
    assert sum(c.effect_usd for c in bridge.components) == pytest.approx(total_b - total_a)
    assert bridge.total_usd == pytest.approx(total_b - total_a)


def test_revenue_bridge_net_profit_adds_a_margin_step():
    rng = np.random.default_rng(SEED + 6)
    a, b = _daily_funnel(rng, 31), _daily_funnel(rng, 30, aov=82.0)
    profit_a, profit_b = 0.30 * a[2], 0.27 * b[2]
    bridge = revenue_bridge(*a, *b, profit_a=profit_a, profit_b=profit_b, n_boot=500)
    assert bridge.target == "net_profit"
    assert [c.name for c in bridge.components][-1] == "margin_pct"
    margin = bridge.components[-1]
    assert margin.value_a == pytest.approx(0.30) and margin.value_b == pytest.approx(0.27)
    assert margin.log_change == pytest.approx(math.log(0.27 / 0.30))
    assert sum(c.log_change for c in bridge.components) == pytest.approx(
        math.log(profit_b.sum() / profit_a.sum())
    )
    assert sum(c.effect_usd for c in bridge.components) == pytest.approx(
        profit_b.sum() - profit_a.sum()
    )


def test_revenue_bridge_conversion_interval_matches_day_clustered_delta_method():
    """Delta method per period: Var(log O/S) ~ sum_d (o_d - R s_d)^2 / O^2 over days."""
    rng = np.random.default_rng(SEED + 5)
    a, b = _daily_funnel(rng, 31), _daily_funnel(rng, 30)
    bridge = revenue_bridge(*a, *b, n_boot=8000)

    def var_log_conversion(sessions, orders):
        rate = orders.sum() / sessions.sum()
        return np.sum((orders - rate * sessions) ** 2) / orders.sum() ** 2

    se = math.sqrt(var_log_conversion(a[0], a[1]) + var_log_conversion(b[0], b[1]))
    conversion = bridge.components[2]
    assert (conversion.ci_high - conversion.ci_low) / (2 * 1.96) == pytest.approx(se, rel=0.1)


# --- 8. E-value and Cook's distance -----------------------------------------------------------


def test_e_value_published_example():
    # VanderWeele & Ding (2017): smoking and lung cancer, RR 10.73 (8.02, 14.36) -> 20.95, 15.52.
    result = e_value(10.73, 8.02, 14.36)
    assert result.e_value == pytest.approx(10.73 + math.sqrt(10.73 * 9.73))
    assert result.e_value == pytest.approx(20.95, abs=0.01)
    assert result.e_value_ci == pytest.approx(15.52, abs=0.01)


def test_e_value_protective_null_and_continuous_scales():
    protective = e_value(0.5, 0.3, 0.8)
    assert protective.e_value == pytest.approx(2 + math.sqrt(2))  # RR 0.5 -> 1/0.5 = 2
    assert protective.e_value_ci == pytest.approx(1.25 + math.sqrt(1.25 * 0.25))  # 1/0.8
    assert e_value(1.4, 0.9, 2.1).e_value_ci == 1.0  # interval includes the null
    # A regression coefficient of -$41.41 on an outcome with SD $120: d = -0.345,
    # RR = exp(0.91 d) = 0.730, E = 1/0.730 + sqrt(1/0.730 (1/0.730 - 1)).
    coef = e_value(-41.41, -55.0, -27.8, scale="difference", sd=120.0)
    rr = math.exp(0.91 * -41.41 / 120)
    assert coef.rr == pytest.approx(rr)
    assert coef.e_value == pytest.approx(1 / rr + math.sqrt(1 / rr * (1 / rr - 1)))
    assert coef.e_value_ci == pytest.approx(_e_by_hand(1 / math.exp(0.91 * -27.8 / 120)))
    assert e_value(3.0, scale="or_common").rr == pytest.approx(math.sqrt(3.0))
    hr = e_value(2.0, scale="hr_common").rr
    assert hr == pytest.approx((1 - 0.5 ** math.sqrt(2)) / (1 - 0.5 ** math.sqrt(0.5)))
    with pytest.raises(ValueError):
        e_value(-41.41, scale="difference")


def _e_by_hand(rr):
    return rr + math.sqrt(rr * (rr - 1))


def test_cooks_distance_matches_statsmodels():
    rng = np.random.default_rng(SEED)
    x = rng.normal(size=(80, 2))
    y = 1 + x @ np.array([2.0, -1.0]) + rng.normal(size=80)
    y[7] += 12  # one influential row
    x[7] = [3.0, 3.0]
    result = cooks_distance(x, y)
    fit = sm.OLS(y, sm.add_constant(x)).fit()
    influence = fit.get_influence()
    np.testing.assert_allclose(result.distances, influence.cooks_distance[0], rtol=1e-9)
    np.testing.assert_allclose(result.leverage, influence.hat_matrix_diag, rtol=1e-9)
    assert result.flagged[0] == 7 and result.threshold == pytest.approx(4 / 80)
    assert result.p == 3
    with pytest.raises(ValueError):
        cooks_distance(np.c_[x, x[:, 0]], y)


# --- 9. Skewed data ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sample",
    [
        lambda rng: rng.lognormal(0, 1, 501),
        lambda rng: rng.lognormal(0, 1, 500),
        lambda rng: np.round(rng.lognormal(2, 1, 301)),  # ties at the median
        lambda rng: rng.integers(0, 5, 200).astype(float),
        lambda rng: -rng.lognormal(0, 1, 400),  # left skew
        lambda rng: np.r_[np.zeros(5), np.ones(6), 2.0],
    ],
)
def test_medcouple_matches_statsmodels(sample):
    x = sample(np.random.default_rng(SEED))
    # use_fast=False: statsmodels' fast path is wrong with ties ([2, 2, 2, 2] gives -1, not 0).
    assert medcouple(x) == pytest.approx(float(sm_medcouple(x, use_fast=False)), abs=1e-12)


def test_adjusted_fences_by_hand_and_fewer_false_flags_on_skewed_money():
    x = np.random.default_rng(SEED).lognormal(4, 0.8, 5000)
    result = adjusted_boxplot_fences(x)
    mc = float(sm_medcouple(x, use_fast=False))
    q1, q3 = np.quantile(x, [0.25, 0.75])
    assert result.medcouple == pytest.approx(mc, abs=1e-12)
    assert result.upper == pytest.approx(q3 + 1.5 * math.exp(3 * mc) * (q3 - q1))
    assert result.lower == pytest.approx(q1 - 1.5 * math.exp(-4 * mc) * (q3 - q1))
    assert result.n_above == int(np.sum(x > result.upper))
    # The classic fences flag several percent of perfectly ordinary log-normal orders.
    assert result.n_classic_outside > 3 * (result.n_above + result.n_below)
    left = adjusted_boxplot_fences(-x)
    assert left.lower == pytest.approx(-result.upper) and left.upper == pytest.approx(-result.lower)


def test_concentration_by_hand():
    result = concentration([1, 1, 1, 1, 6], top_pct=(20, 50))
    assert result.top[0].n_rows == 1 and result.top[0].share_pct == pytest.approx(60)
    assert result.top[1].n_rows == 3 and result.top[1].share_pct == pytest.approx(80)
    assert result.gini == pytest.approx(0.4)  # sum |xi - xj| / (2 n^2 mean) = 40 / 100
    assert result.lorenz_population[0] == 0 and result.lorenz_value[-1] == pytest.approx(1)


def test_concentration_gini_matches_mean_absolute_difference():
    x = np.random.default_rng(SEED).lognormal(3, 1.2, 800)
    result = concentration(x, max_points=11)
    mad = np.abs(x[:, None] - x[None, :]).sum() / (2 * x.size**2 * x.mean())
    assert result.gini == pytest.approx(mad, rel=1e-10)
    assert len(result.lorenz_population) == 11
    s = np.sort(x)
    assert result.lorenz_value[5] == pytest.approx(s[:400].sum() / s.sum())
    top = np.sort(x)[::-1][:8].sum() / x.sum()  # top 1% of 800 rows = 8 rows
    assert result.top[1].share_pct == pytest.approx(100 * top)


# --- 10. Moving-block bootstrap ---------------------------------------------------------------


def _ar1(rng, n, phi):
    e = rng.normal(size=n)
    y = np.empty(n)
    y[0] = e[0] / math.sqrt(1 - phi**2)
    for i in range(1, n):
        y[i] = phi * y[i - 1] + e[i]
    return y


def test_cusum_statistic_and_iid_bootstrap_match_a_direct_simulation():
    rng = np.random.default_rng(SEED)
    x = rng.normal(size=300)
    stat = cusum_statistic(x)
    by_hand = np.max(np.abs(np.cumsum(x - x.mean()))) / (x.std(ddof=1) * math.sqrt(300))
    assert stat == pytest.approx(by_hand)
    # Block length 1 is the iid bootstrap; compare with the statistic's null by simulation.
    result = block_bootstrap_test(x, block_length=1, n_resamples=3999)
    null = np.array([cusum_statistic(rng.normal(size=300)) for _ in range(3000)])
    assert result.p_value == pytest.approx(np.mean(null >= stat), abs=0.03)


def test_block_bootstrap_controls_false_positives_under_autocorrelation():
    """AR(1) with phi = 0.7 and no change: iid resampling rejects most series, blocks do not."""
    rng = np.random.default_rng(SEED)
    iid = blocks = 0
    for i in range(200):
        y = _ar1(rng, 365, 0.7)
        iid += block_bootstrap_test(y, block_length=1, n_resamples=199, seed=i).p_value < 0.05
        blocks += block_bootstrap_test(y, n_resamples=199, seed=i).p_value < 0.05
    assert iid / 200 > 0.5
    assert blocks / 200 < 0.12
    # The AR(1) plug-in rule: (6 rho^2 / (1 - rho^2)^2)^(1/3) n^(1/3) ~ 16 at rho 0.7, n 365.
    assert 12 <= block_length_ar1(_ar1(rng, 365, 0.7)) <= 21


def test_block_bootstrap_floor_is_reported():
    rng = np.random.default_rng(SEED)
    step = np.r_[rng.normal(0, 1, 100), rng.normal(3, 1, 100)]
    result = block_bootstrap_test(step, n_resamples=999)
    assert result.hit_floor and result.n_exceed == 0
    assert result.p_value == result.p_floor == pytest.approx(1 / 1000)
    custom = block_bootstrap_test(step, statistic=lambda v: abs(v[:100].mean() - v[100:].mean()))
    assert custom.hit_floor
    with pytest.raises(ValueError):
        block_bootstrap_test(step, block_length=200)


# --- 11. Rate vs mix, sign test, CMH ----------------------------------------------------------

# Six channels, two quarters: every channel improves, yet traffic moves to the weaker ones.
K_A, N_A = np.array([120, 300, 40, 90, 10, 55]), np.array([1000, 2500, 600, 800, 200, 500])
K_B, N_B = np.array([110, 330, 60, 100, 30, 40]), np.array([800, 2400, 900, 820, 500, 300])


def test_rate_mix_breakdown_matches_kitagawa_and_pooled_interval():
    result = rate_mix_breakdown(K_A, N_A, K_B, N_B, segments=list("ABCDEF"), n_boot=4000)
    ref = kitagawa_decomposition(K_A / N_A, N_A, K_B / N_B, N_B)
    assert result.rate_effect_pp == pytest.approx(ref.rate_effect_pp, abs=1e-12)
    assert result.mix_effect_pp == pytest.approx(ref.mix_effect_pp, abs=1e-12)
    assert result.change_pp == pytest.approx(ref.total_change_pp, abs=1e-12)
    assert sum(result.segment_rate_effects_pp) == pytest.approx(result.rate_effect_pp)
    # Resampling sessions: the change's interval is the Wald interval of the pooled rates.
    pa, pb = K_A.sum() / N_A.sum(), K_B.sum() / N_B.sum()
    half = 1.96 * 100 * math.sqrt(pa * (1 - pa) / N_A.sum() + pb * (1 - pb) / N_B.sum())
    assert result.change_ci_high_pp - result.change_ci_low_pp == pytest.approx(2 * half, rel=0.08)
    assert result.rate_ci_low_pp < result.rate_effect_pp < result.rate_ci_high_pp
    assert result.mix_ci_high_pp < 0  # traffic moved to weaker channels


def test_sign_test_six_of_six():
    assert sign_test([0.1, 0.4, 2.0, 0.3, 1.1, 0.2]).p_value == pytest.approx(2 * 0.5**6)
    with_zero = sign_test([1.0, 2.0, 0.0, -1.0])
    assert (with_zero.n_up, with_zero.n_down, with_zero.n_zero) == (2, 1, 1)
    assert with_zero.p_value == pytest.approx(1.0)


@pytest.mark.parametrize("correction", [False, True])
def test_cmh_matches_statsmodels(correction):
    result = cochran_mantel_haenszel(K_A, N_A, K_B, N_B, correction=correction)
    tables = np.stack([[[K_B, N_B - K_B], [K_A, N_A - K_A]]]).reshape(2, 2, -1).astype(float)
    ref = StratifiedTable(tables)
    test = ref.test_null_odds(correction=correction)
    assert result.statistic == pytest.approx(test.statistic, rel=1e-10)
    assert result.p_value == pytest.approx(test.pvalue, rel=1e-10)
    assert result.odds_ratio == pytest.approx(ref.oddsratio_pooled, rel=1e-10)
    low, high = ref.oddsratio_pooled_confint()
    assert (result.or_ci_low, result.or_ci_high) == pytest.approx((low, high), rel=1e-10)


# --- 12. Hierarchical shrinkage ---------------------------------------------------------------


def _campaigns(rng, per_channel=6, tau=0.3):
    channels = np.repeat(list("ABCD"), per_channel)
    level = {"A": -1.5, "B": -2.5, "C": -2.0, "D": -1.8}
    n = rng.integers(20, 2000, channels.size)
    theta = np.array([level[c] for c in channels]) + rng.normal(0, tau, channels.size)
    return rng.binomial(n, special.expit(theta)), n, list(channels)


def _reml_by_hand(y, s2, channels, tau, omega):
    """REML log-likelihood: log N(y; mu^ 1, V) - log(1' V^-1 1) / 2, up to a constant."""
    same = np.equal.outer(channels, channels)
    v = np.diag(s2 + tau**2) + omega**2 * same
    vi = np.linalg.inv(v)
    ones = np.ones(y.size)
    mu = ones @ vi @ y / (ones @ vi @ ones)
    return stats.multivariate_normal(mu * ones, v).logpdf(y) - 0.5 * math.log(ones @ vi @ ones)


def test_hierarchical_variances_are_the_penalized_reml_maximum():
    """tau maximizes REML + log(tau) (Chung et al. 2013), omega maximizes REML; the
    profile-likelihood limits are cut from the plain REML maximum."""
    k, n, channels = _campaigns(np.random.default_rng(SEED))
    result = hierarchical_shrinkage(k, n, channels)
    y, s2 = special.logit((k + 0.5) / (n + 1)), 1 / (k + 0.5) + 1 / (n - k + 0.5)
    chan = np.array(channels)
    best = _reml_by_hand(y, s2, chan, result.tau, result.omega) + math.log(result.tau)
    grid = np.linspace(0.02, 1.5, 40)
    assert best >= max(_reml_by_hand(y, s2, chan, t, o) + math.log(t) for t in grid for o in grid)
    plain = optimize.minimize(
        lambda x: -_reml_by_hand(y, s2, chan, math.exp(x[0]), math.exp(x[1])),
        [math.log(0.3), math.log(0.5)], method="Nelder-Mead",
        options={"xatol": 1e-8, "fatol": 1e-10},
    )  # fmt: skip
    # Well identified: the penalty only nudges tau (here by under 5%), omega is the REML value.
    assert result.tau == pytest.approx(math.exp(plain.x[0]), rel=0.05)
    assert result.omega == pytest.approx(math.exp(plain.x[1]), rel=1e-3)
    # The profile-likelihood limits sit where the REML log-likelihood has dropped by chi2_1/2,
    # with the other variance re-maximized.
    cut = -float(plain.fun) - stats.chi2.isf(0.05, 1) / 2

    def profile_tau(t):
        return optimize.minimize_scalar(
            lambda lo: -_reml_by_hand(y, s2, np.array(channels), t, math.exp(lo)),
            bounds=(math.log(1e-4), math.log(5)), method="bounded",
        ).fun * -1  # fmt: skip

    assert result.tau_ci_low < result.tau < result.tau_ci_high
    p = result.overall_pct / 100
    assert result.tau_pp == pytest.approx(100 * result.tau * p * (1 - p))
    assert result.tau_ci_high_pp == pytest.approx(100 * result.tau_ci_high * p * (1 - p))
    assert profile_tau(result.tau_ci_high) == pytest.approx(cut, abs=2e-3)
    if result.tau_ci_low > 0:
        assert profile_tau(result.tau_ci_low) == pytest.approx(cut, abs=2e-3)


def test_penalized_tau_keeps_campaigns_off_the_boundary():
    """Plain REML returns tau = 0 (the lower bound) for campaigns that vary no more than their
    sampling noise and pools them fully; the penalty returns a small positive tau (W7a)."""
    rng = np.random.default_rng(SEED + 2)
    n = rng.integers(200, 2000, 16)
    k = rng.binomial(n, 0.12)
    groups = list("ABCD" * 4)
    y, s2 = special.logit((k + 0.5) / (n + 1)), 1 / (k + 0.5) + 1 / (n - k + 0.5)
    member = np.unique(groups, return_inverse=True)[1]
    plain_tau = _fit_variances(y, s2, member, None, None)[0]
    assert plain_tau == pytest.approx(1e-4)  # the optimizer's lower bound: variance of zero
    result = hierarchical_shrinkage(k, n, groups)
    assert 0.01 < result.tau < 0.5
    assert result.tau_ci_low == 0.0  # the interval is the plain-REML profile: includes zero
    # Within a channel campaigns now differ, but stay pooled: spread far below the raw spread.
    within = [u.adjusted_pct for u in result.units if u.group == "A"]
    assert len(set(within)) == len(within)
    assert np.ptp(within) < 0.25 * np.ptp(100 * k[::4] / n[::4])
    # A supplied tau is used as given, never penalized.
    fixed = hierarchical_shrinkage(k, n, groups, tau=0.05)
    assert fixed.tau == 0.05 and fixed.tau_ci_low is None


def test_hierarchical_posterior_mean_by_hand_for_one_channel():
    """With one channel and fixed tau, theta_i = (y_i/s_i^2 + mu^/tau^2) / (1/s_i^2 + 1/tau^2),
    mu^ = sum w y / sum w, w = 1/(s^2 + tau^2) (a flat prior on mu)."""
    k, n = np.array([3, 40, 12, 70, 0]), np.array([20, 300, 90, 400, 15])
    result = hierarchical_shrinkage(k, n, ["A"] * 5, tau=0.4, omega=0.5)
    y, s2 = special.logit((k + 0.5) / (n + 1)), 1 / (k + 0.5) + 1 / (n - k + 0.5)
    w = 1 / (s2 + 0.16)
    mu = np.sum(w * y) / np.sum(w)
    theta = (y / s2 + mu / 0.16) / (1 / s2 + 1 / 0.16)
    adjusted = [u.adjusted_pct for u in result.units]
    np.testing.assert_allclose(adjusted, 100 * special.expit(theta), rtol=1e-8)
    assert result.tau_ci_low is None and result.omega_ci_high is None
    for unit in result.units:
        assert unit.ci_low_pct < unit.adjusted_pct < unit.ci_high_pct


def test_hierarchical_shrinks_toward_the_channel_not_the_overall_rate():
    k, n, channels = _campaigns(np.random.default_rng(SEED + 1))
    k, n = np.r_[k, 0], np.r_[n, 12]  # a tiny campaign with no conversions in the best channel
    result = hierarchical_shrinkage(k, n, channels + ["A"])
    tiny = result.units[-1]
    channel_a = next(g for g in result.groups if g.label == "A")
    assert tiny.raw_pct == 0
    assert tiny.adjusted_pct > result.overall_pct  # pulled toward A's ~17%, past the overall ~12%
    assert tiny.adjusted_pct < channel_a.adjusted_pct
    assert tiny.rank_high - tiny.rank_low > 10  # 12 sessions cannot pin down a rank


def test_hierarchical_rank_intervals_collapse_when_units_are_far_apart():
    k, n = np.array([10, 300, 1500, 4000]), np.array([10000] * 4)
    result = hierarchical_shrinkage(k, n, ["A", "A", "B", "B"], n_draws=500)
    assert [u.rank for u in result.units] == [4, 3, 2, 1]
    assert all(u.rank_low == u.rank_high == u.rank for u in result.units)
    again = hierarchical_shrinkage(k, n, ["A", "A", "B", "B"], n_draws=500)
    assert again == result


def test_hierarchical_without_campaign_variation_has_tau_interval_at_zero():
    rng = np.random.default_rng(SEED + 2)
    n = rng.integers(200, 2000, 16)
    k = rng.binomial(n, 0.12)
    result = hierarchical_shrinkage(k, n, list("ABCD" * 4))
    assert result.tau_ci_low == 0.0
    assert result.omega_ci_low == 0.0
    spread = np.ptp([u.adjusted_pct for u in result.units])
    assert spread < np.ptp(100 * k / n)  # strong pooling


# --- Verifier follow-ups ----------------------------------------------------------------------


def test_bca_two_sample_acceleration_uses_scaled_influence():
    """a = sum U^3 / (6 (sum U^2)^1.5) with U_j = (n_j - 1)/n_j (jackknife mean - jackknife)."""
    rng = np.random.default_rng(SEED + 7)
    a, b = _money(rng, 25), _money(rng, 40)
    result = bca_mean_difference(a, b, n_boot=200)
    u_a = -(a - a.mean()) / (a.size - 1) * (a.size - 1) / a.size  # deleting a_i raises the diff
    u_b = (b - b.mean()) / (b.size - 1) * (b.size - 1) / b.size
    u = np.r_[u_a, u_b]
    assert result.acceleration == pytest.approx(np.sum(u**3) / (6 * np.sum(u**2) ** 1.5))


def test_sample_size_when_one_row_is_enough():
    assert sample_size(lambda n: mean_power(100.0, 1.0, n, n)) == 1


def test_medcouple_ties_only():
    assert medcouple([2.0, 2.0, 2.0, 2.0]) == 0.0


def test_block_bootstrap_flags_too_few_blocks():
    rng = np.random.default_rng(SEED)
    short = block_bootstrap_test(_ar1(rng, 90, 0.9), n_resamples=99)
    assert short.few_blocks and 90 / short.block_length < 8
    long = block_bootstrap_test(_ar1(rng, 365, 0.7), n_resamples=99)
    assert not long.few_blocks


def test_revenue_bridge_refuses_a_truncated_bootstrap():
    rng = np.random.default_rng(SEED + 8)
    a, b = _daily_funnel(rng, 31), _daily_funnel(rng, 30)
    # Profit swings around zero day to day: many resampled months have no profit to log.
    profit_a = rng.normal(5.0, 400.0, 31)
    profit_b = rng.normal(5.0, 400.0, 30)
    profit_a[0] += 200 - profit_a.sum()  # positive totals in the observed months
    profit_b[0] += 200 - profit_b.sum()
    with pytest.raises(InsufficientDataError):
        revenue_bridge(*a, *b, profit_a=profit_a, profit_b=profit_b, n_boot=500)


def test_hierarchical_scales_to_hundreds_of_campaigns():
    rng = np.random.default_rng(SEED + 9)
    k, n, channels = _campaigns(rng, per_channel=50)
    result = hierarchical_shrinkage(k, n, channels, n_draws=500)
    assert len(result.units) == 200 and result.tau_ci_low < result.tau < result.tau_ci_high


def test_tost_normal_by_hand():
    # d = 0.8, se = 0.5, delta = 2: p_L = P(Z > 5.6), p_U = P(Z < -2.4).
    result = tost_normal(0.8, 0.5, 2.0)
    assert result.p_lower == pytest.approx(stats.norm.sf(5.6))
    assert result.p_upper == pytest.approx(stats.norm.cdf(-2.4))
    t = tost_normal(0.8, 0.5, 2.0, df=12)
    assert t.p_value == pytest.approx(stats.t.cdf(-2.4, 12))


def test_bootstrap_tost_matches_its_interval():
    """For BCa and percentile intervals: 95% interval inside +/-delta <=> tost_p < 0.025."""
    rng = np.random.default_rng(SEED + 10)
    agree, inside_mean, inside_median = 0, 0, 0
    for i in range(60):
        a = _money(rng, 80)
        b = _money(rng, 90, mu=3.0 + rng.normal(0, 0.15))
        bca = bca_mean_difference(a, b, threshold=15.0, n_boot=2000, seed=i)
        inside = -15.0 < bca.ci_low and bca.ci_high < 15.0
        inside_mean += inside
        agree += inside == (bca.tost_p < 0.025)
        med = quantile_difference(a, b, threshold=9.0, n_boot=2000, seed=i)
        inside = -9.0 < med.ci_low and med.ci_high < 9.0
        inside_median += inside
        agree += inside == (med.tost_p < 0.025)
    assert inside_mean >= 10 and inside_median >= 10  # both outcomes occur: not vacuous
    assert agree >= 118  # Monte Carlo quantile interpolation may flip a knife-edge case
    plain = bca_mean_difference(a, b, n_boot=200)
    assert plain.tost_p is None and plain.threshold is None


# --- Gemini review follow-ups -----------------------------------------------------------------


@pytest.mark.parametrize(
    "counts", [(100, 1000, 105, 1000, 0.5), (10, 100, 15, 100, 5.0), (12, 100, 125, 1000, 0.5)]
)
def test_newcombe_tost_when_the_difference_equals_the_threshold(counts):
    # d equals the margin up to rounding: the one-sided p at that margin is 0.5.
    result = tost_proportions(*counts)
    assert result.p_value == pytest.approx(0.5, abs=1e-6)
    assert not result.equivalent


def test_per_day_change_with_zero_variance_is_a_certain_change():
    result = per_day_change([100.0] * 4, [120.0] * 4)
    assert result.diff_per_day == 20 and result.se == 0
    assert result.statistic == math.inf and result.p_value == 0.0
    assert result.ci_low == result.ci_high == 20
    same = per_day_change([100.0] * 4, [100.0] * 4)
    assert same.statistic == 0.0 and same.p_value == 1.0


def test_tost_and_cmh_validate_their_inputs():
    with pytest.raises(ValueError):
        tost_means([1.0, 2.0, 3.0], [2.0, 3.0, 4.0], 1.0, alpha=0.5)
    with pytest.raises(ValueError):
        tost_normal(0.1, 0.2, 1.0, alpha=0.6)
    with pytest.raises(ValueError):
        tost_proportions(*OCT, *NOV, 0.5, alpha=0.5)
    with pytest.raises(ValueError):
        tost_proportions(*OCT, *NOV, 100.0)
    for bad in ([1.5, 2], [-1, 2], [np.nan, 2], [30, 2]):  # non-integer, negative, missing, k > n
        with pytest.raises(ValueError):
            cochran_mantel_haenszel(bad, [20, 20], [3, 4], [20, 20])
    with pytest.raises(ValueError):
        score_z(1.5, 10, 2, 10)
    with pytest.raises(ValueError):
        hierarchical_shrinkage([1.5, 2, 3], [10, 10, 10], ["A", "A", "B"])
    with pytest.raises(ValueError):
        e_value(2.0, scale="hazard")  # type: ignore[arg-type]
    with pytest.raises(InsufficientDataError):
        cooks_distance(np.ones((2, 2)), [1.0, 2.0])


def test_proportion_mde_near_zero_names_the_detectable_direction():
    result = proportion_mde(0.01, 500, 500)
    assert result.mde_decrease is None  # even 1% -> 0% is not detectable 80% of the time
    assert result.direction == "increase" and result.mde == result.mde_increase
    assert math.isfinite(result.mde) and math.isfinite(result.relative_pct)
    assert proportion_power(0.01, result.mde, 500, 500) == pytest.approx(0.8, abs=1e-8)
    sentence = mde_sentence(result)
    assert "detect increases of" in sentence and "cannot" not in sentence
    hopeless = proportion_mde(0.5, 2, 2)
    assert hopeless.mde is None and hopeless.direction is None
    assert "cannot reliably detect any change" in mde_sentence(hopeless)


def test_sample_size_returns_the_smallest_n():
    def power_at(n):
        return proportion_power(0.13, 2.0, n, n)

    n = sample_size(power_at)
    assert power_at(n) >= 0.8 > power_at(n - 1)


def test_cluster_ratio_t_interval_with_few_clusters():
    """With 12 customers the t(G-1) interval covers better than the normal one (88.3% vs
    86.2% here), though with so few, strongly clustered customers both undercover."""
    rng = np.random.default_rng(SEED)
    truth = 0.5 / 3.5
    covered_t = covered_z = 0
    for _ in range(1000):
        y, ids, _ = _clustered_sessions(rng, clusters=12, anonymous=0)
        result = cluster_ratio(y, cluster=ids)
        covered_t += result.ci_low <= truth <= result.ci_high
        covered_z += abs(result.ratio - truth) <= 1.959964 * result.se
    assert result.df == 11
    assert covered_t > covered_z
    assert covered_t / 1000 >= 0.87


def test_hierarchical_two_channel_posterior_matches_the_mixed_model_formulas():
    """Fixed tau and omega, flat prior on mu. With V = S + G, G = tau^2 I + omega^2 Z Z':
    mu^ = 1'V^-1 y / 1'V^-1 1, theta^ = mu^ 1 + G V^-1 (y - mu^ 1), and the prediction-error
    covariance G - G V^-1 G + (1 - G V^-1 1)(1'V^-1 1)^-1 (1 - G V^-1 1)' (Henderson 1975)."""
    k = np.array([3, 40, 12, 70, 0, 25, 9])
    n = np.array([20, 300, 90, 400, 15, 120, 60])
    channels = np.array(["A", "A", "A", "B", "B", "B", "B"])
    tau, omega = 0.35, 0.6
    result = hierarchical_shrinkage(k, n, list(channels), tau=tau, omega=omega)
    y, s2 = special.logit((k + 0.5) / (n + 1)), 1 / (k + 0.5) + 1 / (n - k + 0.5)
    g = tau**2 * np.eye(7) + omega**2 * np.equal.outer(channels, channels)
    vi = np.linalg.inv(np.diag(s2) + g)
    one = np.ones(7)
    mu = one @ vi @ y / (one @ vi @ one)
    theta = mu + g @ vi @ (y - mu)
    lever = one - g @ vi @ one
    pev = g - g @ vi @ g + np.outer(lever, lever) / (one @ vi @ one)
    adjusted = special.logit(np.array([u.adjusted_pct for u in result.units]) / 100)
    np.testing.assert_allclose(adjusted, theta, rtol=1e-8)
    low = special.logit(np.array([u.ci_low_pct for u in result.units]) / 100)
    high = special.logit(np.array([u.ci_high_pct for u in result.units]) / 100)
    np.testing.assert_allclose((high - low) / (2 * 1.959964), np.sqrt(np.diag(pev)), rtol=1e-6)


def test_per_day_change_ignores_rounding_noise_in_an_exact_fit():
    d_a, d_b = pd.date_range("2026-10-01", periods=14), pd.date_range("2026-11-01", periods=14)
    flat = per_day_change([100.0] * 14, [100.0] * 14, dates_a=d_a, dates_b=d_b)
    assert flat.diff_per_day == 0.0 and flat.p_value == 1.0
    pattern = 100 + 30 * (d_a.day_of_week >= 5)
    same = per_day_change(pattern, 100 + 30 * (d_b.day_of_week >= 5), dates_a=d_a, dates_b=d_b)
    assert same.p_value == 1.0
    assert per_day_change([0.1] * 3, [0.1] * 4).p_value == 1.0


def test_cluster_ratio_interval_uses_t_with_g_minus_1_df():
    rng = np.random.default_rng(SEED + 11)
    y, ids, _ = _clustered_sessions(rng, clusters=15, anonymous=0)
    result = cluster_ratio(y, cluster=ids)
    q = stats.t.isf(0.025, 14)
    assert result.df == 14
    assert (result.ci_low, result.ci_high) == pytest.approx(
        (result.ratio - q * result.se, result.ratio + q * result.se)
    )


def test_newcombe_tost_keeps_precision_for_tiny_p():
    result = tost_proportions(72, 73, 190, 344, 0.5)
    low = confint_proportions_2indep(190, 344, 72, 73, method="newcomb", alpha=2 * result.p_upper)
    assert 100 * low[1] == pytest.approx(0.5, abs=1e-6)


# --- 13. Wild cluster bootstrap (few clusters) ----------------------------------------------


def _exact_rademacher_p(y, post, n_boot_unused=None):
    """Null-imposed wild p-value by enumerating all 2^G sign vectors (Welch t of each)."""
    y, post = np.asarray(y, float), np.asarray(post, bool)
    g = y.size

    def welch(v):
        b, a = v[post], v[~post]
        se = math.sqrt(b.var(ddof=1) / b.size + a.var(ddof=1) / a.size)
        return (b.mean() - a.mean()) / se

    resid = y - y.mean()
    t_obs = welch(y)
    count = 0
    for code in range(2**g):
        signs = np.array([1.0 if code >> i & 1 else -1.0 for i in range(g)])
        count += abs(welch(y.mean() + signs * resid)) >= abs(t_obs) - 1e-12
    return count / 2**g


def test_wild_bootstrap_p_matches_full_enumeration_of_rademacher_signs():
    rng = np.random.default_rng(SEED)
    y = rng.normal(0, 1, 6) + np.array([0, 0, 0, 1.5, 1.5, 1.5])
    post = np.array([False] * 3 + [True] * 3)
    exact = _exact_rademacher_p(y, post)
    result = wild_cluster_bootstrap_diff(y, post, weights="rademacher")
    assert result.p_value == pytest.approx(exact, abs=0.01)  # 9,999 draws: SE 0.002
    assert result.estimate == pytest.approx(y[post].mean() - y[~post].mean())
    se = math.sqrt(y[post].var(ddof=1) / 3 + y[~post].var(ddof=1) / 3)
    assert result.se == pytest.approx(se) and result.t_stat == pytest.approx(result.estimate / se)


def test_wild_bootstrap_interval_is_the_set_the_test_does_not_reject():
    rng = np.random.default_rng(SEED + 5)
    y = rng.normal(0, 1, 9) + np.r_[np.zeros(4), np.full(5, 2.0)]
    post = np.r_[np.zeros(4, bool), np.ones(5, bool)]
    result = wild_cluster_bootstrap_diff(y, post)
    assert result.weights == "webb" and result.n_clusters == 9  # fewer than 10: six-point weights
    assert result.ci_low < result.estimate < result.ci_high
    # Shifting the post clusters by the interval's ends puts the data on the test's boundary:
    # re-testing "difference = end" gives p ~ alpha (to the draws' resolution).
    for end in (result.ci_low, result.ci_high):
        shifted = y - end * post  # now the data say "difference 0" exactly at `end`
        again = wild_cluster_bootstrap_diff(shifted, post)
        assert again.estimate == pytest.approx(result.estimate - end)
        assert 0.04 < again.p_value <= 0.05  # on the test's boundary, just rejected
    # p < alpha exactly when the interval excludes zero.
    assert (result.p_value < 0.05) == (not result.ci_low <= 0 <= result.ci_high)
    wider = wild_cluster_bootstrap_diff(y, post, alpha=0.01)
    assert wider.ci_low < result.ci_low and wider.ci_high > result.ci_high


def test_wild_bootstrap_is_seeded_and_picks_weights_by_cluster_count():
    rng = np.random.default_rng(SEED)
    y11, y10 = rng.normal(size=11), rng.normal(size=10)
    post11 = np.arange(11) >= 5
    post10 = np.arange(10) >= 5
    assert wild_cluster_bootstrap_diff(y11, post11).weights == "rademacher"
    assert wild_cluster_bootstrap_diff(y10, post10).weights == "rademacher"
    assert wild_cluster_bootstrap_diff(y10[:9], post10[:9]).weights == "webb"
    assert wild_cluster_bootstrap_diff(y10, post10, weights="webb").weights == "webb"
    first = wild_cluster_bootstrap_diff(y11, post11, n_boot=999)
    assert first == wild_cluster_bootstrap_diff(y11, post11, n_boot=999)
    assert first != wild_cluster_bootstrap_diff(y11, post11, n_boot=999, seed=1)
    assert first.p_value >= 1 / 1000  # floored at 1 / (B + 1)


def test_wild_bootstrap_size_is_near_nominal_where_welch_t_is_conservative():
    rng = np.random.default_rng(SEED + 9)
    g, reps = 8, 500
    post = np.arange(g) >= g // 2
    wild = welch = 0
    for i in range(reps):
        y = rng.standard_t(5, g)  # heavy tails, no effect
        wild += wild_cluster_bootstrap_diff(y, post, n_boot=399, seed=i).p_value < 0.05
        welch += stats.ttest_ind(y[post], y[~post], equal_var=False).pvalue < 0.05
    # Binomial noise at 500 draws is about 1 point; simulated 2026-12: wild 5.8%, Welch 3.7%.
    assert 0.03 < wild / reps < 0.085
    assert welch / reps < wild / reps


def test_wild_tost_is_the_larger_one_sided_bootstrap_p():
    rng = np.random.default_rng(SEED + 2)
    y = rng.normal(0, 0.3, 8)
    post = np.arange(8) >= 4
    equivalent = wild_cluster_tost_p(y, post, 3.0)  # far wider than the noise
    assert equivalent < 0.05
    assert wild_cluster_tost_p(y, post, 0.05) > 0.2  # a margin below the noise: not equivalent
    big = y + 5.0 * post  # a large effect is never equivalent to zero
    assert wild_cluster_tost_p(big, post, 1.0) > 0.9
    with pytest.raises(ValueError):
        wild_cluster_tost_p(y, post, 0.0)


def test_wild_bootstrap_refuses_too_few_or_constant_clusters():
    with pytest.raises(InsufficientDataError):
        wild_cluster_bootstrap_diff([1.0, 2.0, 3.0], [False, True, True])
    with pytest.raises(InsufficientDataError):
        wild_cluster_bootstrap_diff([1.0] * 6, [False] * 3 + [True] * 3)
    with pytest.raises(ValueError):
        wild_cluster_bootstrap_diff([1.0, 2.0, 3.0, 4.0], [False, False, True])


def test_wild_bootstrap_rejects_non_finite_values():
    post = [False, False, False, True, True, True]
    with pytest.raises(ValueError):
        wild_cluster_bootstrap_diff([1.0, 2.0, float("nan"), 4.0, 5.0, 7.0], post)
    with pytest.raises(ValueError):
        wild_cluster_tost_p([1.0, 2.0, float("inf"), 4.0, 5.0, 7.0], post, 1.0)


def test_wild_tost_agrees_with_the_wild_interval():
    """p < alpha/2 exactly when the 1 - alpha interval lies inside +/- threshold."""
    rng = np.random.default_rng(SEED + 11)
    post = np.arange(8) >= 4
    inside_seen = outside_seen = 0
    for i in range(150):
        y = rng.normal(0, 1, 8) + rng.uniform(-1.5, 1.5) * post
        threshold = float(rng.uniform(0.3, 3.0))
        ci = wild_cluster_bootstrap_diff(y, post, n_boot=999, seed=i)
        p = wild_cluster_tost_p(y, post, threshold, n_boot=999, seed=i)
        inside = -threshold < ci.ci_low and ci.ci_high < threshold
        assert (p < 0.025) == inside, (i, p, ci.ci_low, ci.ci_high, threshold)
        inside_seen += inside
        outside_seen += not inside
    assert inside_seen > 20 and outside_seen > 20


@pytest.mark.parametrize("alpha", [0.05, 0.4, 0.5, 0.9])
def test_penalized_tau_stays_inside_its_interval_at_any_alpha(alpha):
    # No real campaign variation: plain REML sits on the bound, the penalized tau does not.
    rng = np.random.default_rng(SEED + 2)
    n = rng.integers(200, 2000, 16)
    result = hierarchical_shrinkage(
        rng.binomial(n, 0.12), n, list("ABCD" * 4), alpha=alpha, n_draws=500
    )
    assert result.tau_ci_low <= result.tau <= result.tau_ci_high
    assert result.omega_ci_low <= result.omega <= result.omega_ci_high
