"""The Wave 5 inference toolkit against independent calculations (scipy, statsmodels, by hand).

Audit recomputations (docs/stats-audit.md) are asserted where the brief names them.
"""

import math

import numpy as np
import pytest
import statsmodels.api as sm
from scipy import optimize, stats
from statsmodels.stats.proportion import confint_proportions_2indep
from statsmodels.stats.weightstats import ttost_ind

from app.services import SEED, InsufficientDataError
from app.services.inference import (
    cluster_ratio,
    cluster_ratio_difference,
    proportion_difference,
    score_z,
    tost_means,
    tost_proportions,
    verdict,
)

# Oct -> Nov conversion in the audits: 600 orders / 4,620 sessions, then 550 / 4,480.
OCT, NOV = (600, 4620), (550, 4480)


# --- 1. Verdict and TOST ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ci", "expected", "within"),
    [
        ((0.2, 1.4), "clear_change", False),  # excludes 0
        ((-1.4, -0.1), "clear_change", False),
        ((0.05, 0.3), "clear_change", True),  # clear, but smaller than the threshold
        ((-0.3, 0.4), "no_meaningful_change", True),
        ((-2.08, 0.66), "inconclusive", False),  # the audit's Nov conversion change, 0.5 pp
        ((-0.5, 0.2), "inconclusive", False),  # touching the threshold is not inside it
    ],
)
def test_verdict_three_states(ci, expected, within):
    result = verdict(sum(ci) / 2, *ci, threshold=0.5)
    assert result.verdict == expected
    assert result.within_threshold is within


def test_verdict_cross_checks_p_values():
    agree = verdict(-0.71, -2.08, 0.66, 0.5, p_value=0.308, tost_p=0.6)
    assert agree.p_agrees and agree.tost_agrees
    disagree = verdict(0.8, 0.1, 1.5, 0.5, p_value=0.2)
    assert disagree.p_agrees is False
    with pytest.raises(ValueError):
        verdict(0.0, 1.0, -1.0, 0.5)
    with pytest.raises(ValueError):
        verdict(0.0, -1.0, 1.0, 0.0)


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
    wide = tost_proportions(*OCT, *NOV, 2.5)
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
    assert result.p_value == pytest.approx(0.308, abs=1e-3)
    low, high = confint_proportions_2indep(*NOV, *OCT, method="newcomb")
    assert (result.ci_low_pp, result.ci_high_pp) == pytest.approx((100 * low, 100 * high), abs=1e-9)
    # Close to the audit's Wald interval, -2.08 to +0.65 pp.
    assert result.ci_low_pp == pytest.approx(-2.08, abs=0.01)
    assert result.ci_high_pp == pytest.approx(0.65, abs=0.01)
    assert result.consistent
    assert result.p_value_interval == pytest.approx(result.p_value, abs=1e-3)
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
        assert (result.p_value_interval < 0.05) == excludes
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
    assert result.p_value == pytest.approx(2 * stats.norm.sf(abs(result.diff / result.se)))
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
