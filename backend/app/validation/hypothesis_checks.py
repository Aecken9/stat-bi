# ruff: noqa: E501  (scenario descriptions are prose; they read better unwrapped)
"""Hypothesis studio: false-positive rate, interval coverage, power and the three-state verdict.

Every replicate calls `services.hypothesis.run_hypothesis_test`, the function behind
`POST /api/statlab/hypothesis`, so the p-value, interval and verdict are the ones a user sees.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import numpy as np
from scipy import stats
from statsmodels.stats.power import NormalIndPower, TTestIndPower

from app.services import inference
from app.services.hypothesis import HypothesisAnalysis, run_hypothesis_test
from app.validation.core import (
    COVERAGE_BAND,
    FPR_BAND,
    NULL_COVERAGE_BAND,
    CheckFn,
    CheckResult,
    Context,
    covers,
    rate_result,
    rep_rng,
    rep_seed,
)

MODULE = "Hypothesis studio"

Sample = tuple[np.ndarray, np.ndarray, dict[str, Any]]  # a, b, extra keyword arguments


class Run:
    """The scored outcomes of one scenario, one entry per replicate."""

    def __init__(self, rejected: np.ndarray, covered: np.ndarray, states: np.ndarray) -> None:
        self.rejected, self.covered, self.states = rejected, covered, states


def simulate(
    ctx: Context,
    check_id: str,
    n_reps: int,
    draw: Callable[[np.random.Generator], Sample],
    *,
    truth: float,
    method: dict[str, Any] | None = None,
    threshold: float | None = None,
    is_binary: bool | None = None,
) -> Run:
    """Draw `n_reps` datasets, run the production test on each, and record the outcomes.

    `truth` is the true difference (b - a) in the units of the interval (pp for rates, metric units
    for means, rank-biserial r for Mann-Whitney).
    """
    rejected, covered, states = [], [], []
    for r in range(n_reps):
        rng = rep_rng(check_id, r)
        a, b, extra = draw(rng)
        result: HypothesisAnalysis = run_hypothesis_test(
            a,
            b,
            is_binary=is_binary,
            threshold=threshold,
            n_boot=ctx.n_boot,
            seed=rep_seed(check_id, r),
            **(method or {}),
            **extra,
        )
        rejected.append(bool(result.result["significant"]))
        covered.append(covers(truth, result.verdict.ci_low, result.verdict.ci_high))
        states.append(result.verdict.state)
    return Run(np.array(rejected), np.array(covered), np.array(states))


def _row(
    ctx: Context, run: Run, *, id: str, method: str, scenario: str, **kwargs: Any
) -> list[CheckResult]:
    """The false-positive-rate row and the coverage row of a null scenario."""
    base = {"module": MODULE, "method": method, "scenario": scenario}
    role = kwargs.pop("role", "guarantee")
    fpr_band = kwargs.pop("fpr_band", FPR_BAND)
    cov_band = kwargs.pop("cov_band", NULL_COVERAGE_BAND)
    note = kwargs.pop("note", "")
    return [
        rate_result(
            ctx, id=f"{id}-fpr", metric="fpr", outcomes=run.rejected, band=fpr_band,
            role=role, note=note, **base,
        ),
        rate_result(
            ctx, id=f"{id}-cov", metric="coverage", outcomes=run.covered, band=cov_band,
            role=role, note=note, **base,
        ),
    ]  # fmt: skip


# --- Samples ----------------------------------------------------------------------------------


def _binary(rng: np.random.Generator, p_a: float, p_b: float, n: int) -> Sample:
    return rng.binomial(1, p_a, n).astype(float), rng.binomial(1, p_b, n).astype(float), {}


def _clustered_binary(
    rng: np.random.Generator,
    *,
    first_id: int,
    n_customers: int,
    mean_p: float,
    rho: float,
    mean_sessions: float = 4.0,
    anonymous_ratio: float = 0.64,
) -> tuple[np.ndarray, np.ndarray]:
    """Customers with a shared propensity (intra-cluster correlation `rho`), plus anonymous rows.

    Customer propensities are Beta with mean `mean_p` and ICC `rho` (a + b = 1/rho - 1). The
    anonymous rows (64% of the customer rows by default, 39% of all rows as in NovaCart) are independent,
    each its own cluster, as the production code treats a missing id.
    """
    total = 1 / rho - 1
    propensity = rng.beta(mean_p * total, (1 - mean_p) * total, n_customers)
    sizes = 1 + rng.poisson(mean_sessions - 1, n_customers)
    ids = np.repeat(np.arange(n_customers) + first_id, sizes).astype(object)
    values = (rng.random(ids.size) < np.repeat(propensity, sizes)).astype(float)
    n_anonymous = int(rng.poisson(anonymous_ratio * ids.size))
    anonymous = (rng.random(n_anonymous) < mean_p).astype(float)
    return np.r_[values, anonymous], np.r_[ids, np.full(n_anonymous, None, dtype=object)]


def _clustered_normal(
    rng: np.random.Generator,
    *,
    first_id: int,
    n_customers: int,
    mean: float,
    rho: float,
    mean_sessions: float = 4.0,
    anonymous_ratio: float = 0.64,
) -> tuple[np.ndarray, np.ndarray]:
    """Unit-variance values with a customer effect: ICC `rho`; anonymous rows are independent."""
    effects = rng.normal(0, math.sqrt(rho), n_customers)
    sizes = 1 + rng.poisson(mean_sessions - 1, n_customers)
    ids = np.repeat(np.arange(n_customers) + first_id, sizes).astype(object)
    values = mean + np.repeat(effects, sizes) + rng.normal(0, math.sqrt(1 - rho), ids.size)
    n_anonymous = int(rng.poisson(anonymous_ratio * ids.size))
    anonymous = mean + rng.normal(0, 1, n_anonymous)
    return np.r_[values, anonymous], np.r_[ids, np.full(n_anonymous, None, dtype=object)]


def _lognormal_mean(mu: float, sigma: float) -> float:
    return math.exp(mu + sigma**2 / 2)


def _pareto_mean(alpha: float) -> float:
    """Mean of numpy's `Generator.pareto(alpha)` (Lomax): 1 / (alpha - 1)."""
    return 1 / (alpha - 1)


# --- Checks -----------------------------------------------------------------------------------


def check_two_proportion(ctx: Context) -> list[CheckResult]:
    """Newcombe score interval + matching test for the difference of two rates."""
    method = "Two-proportion (Newcombe score)"
    out: list[CheckResult] = []
    n_reps = ctx.reps()

    cid = "prop-null"
    run = simulate(ctx, cid, n_reps, lambda rng: _binary(rng, 0.08, 0.08, 2000), truth=0.0)
    out += _row(
        ctx,
        run,
        id=cid,
        method=method,
        scenario="No true difference: 8% vs 8%, n = 2,000 per group",
    )

    cid = "prop-null-rare"
    run = simulate(ctx, cid, n_reps, lambda rng: _binary(rng, 0.03, 0.03, 300), truth=0.0)
    out += _row(
        ctx,
        run,
        id=cid,
        method=method,
        scenario="No true difference, rare event: 3% vs 3%, n = 300 per group",
    )

    cid = "prop-alt"
    run = simulate(ctx, cid, n_reps, lambda rng: _binary(rng, 0.08, 0.10, 2000), truth=2.0)
    out += [
        rate_result(
            ctx, id=f"{cid}-cov", module=MODULE, method=method, metric="coverage",
            scenario="True difference +2 pp: 8% vs 10%, n = 2,000 per group",
            outcomes=run.covered, band=COVERAGE_BAND,
        )
    ]  # fmt: skip

    # Power curve against the normal-approximation answer (Cohen's h, as the engine plans with).
    for lift in (1.0, 1.5, 2.0, 2.5):
        cid = f"prop-power-{lift:g}"
        p_b = 0.10 + lift / 100
        run = simulate(
            ctx, cid, n_reps, lambda rng, p_b=p_b: _binary(rng, 0.10, p_b, 3000), truth=lift
        )
        h = 2 * math.asin(math.sqrt(p_b)) - 2 * math.asin(math.sqrt(0.10))
        analytic = float(NormalIndPower().power(abs(h), 3000, 0.05))
        out.append(
            rate_result(
                ctx, id=cid, module=MODULE, method=method, metric="power",
                scenario=f"Power curve: 10% baseline, +{lift:g} pp, n = 3,000 per group",
                outcomes=run.rejected, band=(max(0.0, analytic - 0.05), min(1.0, analytic + 0.05)),
                curve="Two-proportion, 10% baseline, n = 3,000 per group", effect=lift,
                effect_unit="pp", detail={"analytic_power": analytic},
                note="Band = the textbook normal-approximation power +/- 5 points.",
            )
        )  # fmt: skip
    return out


def check_clustered_proportion(ctx: Context) -> list[CheckResult]:
    """Customer-clustered rates: ignoring clusters over-rejects, the clustered interval holds."""
    method = "Two-proportion, cluster-robust (delta method)"
    n_reps = ctx.reps()
    out: list[CheckResult] = []

    def draw_randomized(rng: np.random.Generator, clustered: bool) -> Sample:
        a, ca = _clustered_binary(rng, first_id=0, n_customers=100, mean_p=0.10, rho=0.2)
        b, cb = _clustered_binary(rng, first_id=10_000, n_customers=100, mean_p=0.10, rho=0.2)
        extra = {"cluster_a": ca, "cluster_b": cb, "cluster_by": "customer_id"} if clustered else {}
        return a, b, extra

    scenario = "Customers assigned whole to one group, ICC 0.2, no true difference"
    out += _row(
        ctx,
        simulate(ctx, "clus-prop", n_reps, lambda rng: draw_randomized(rng, True), truth=0.0),
        id="clus-prop", method=method, scenario=scenario + " (cluster-robust)",
    )  # fmt: skip
    out += _row(
        ctx,
        simulate(ctx, "clus-prop-naive", n_reps, lambda rng: draw_randomized(rng, False), truth=0.0),
        id="clus-prop-naive", method="Two-proportion (Newcombe), clusters ignored",
        scenario=scenario + " (clusters ignored)", role="contrast",
        fpr_band=(0.08, 1.0), cov_band=(0.0, 0.92),
        note="A contrast, not a guarantee: it shows how far a test that treats sessions as "
        "independent over-rejects when repeat customers share outcomes.",
    )  # fmt: skip

    def draw_crossed(rng: np.random.Generator) -> Sample:
        """The same customers in both periods (before/after): clustering lowers the variance."""
        total = 1 / 0.2 - 1
        n_customers = 200
        propensity = rng.beta(0.10 * total, 0.90 * total, n_customers)
        sizes_a, sizes_b = (1 + rng.poisson(1.5, n_customers) for _ in range(2))
        ids_a = np.repeat(np.arange(n_customers), sizes_a).astype(object)
        ids_b = np.repeat(np.arange(n_customers), sizes_b).astype(object)
        a = (rng.random(ids_a.size) < np.repeat(propensity, sizes_a)).astype(float)
        b = (rng.random(ids_b.size) < np.repeat(propensity, sizes_b)).astype(float)
        return a, b, {"cluster_a": ids_a, "cluster_b": ids_b, "cluster_by": "customer_id"}

    out += _row(
        ctx,
        simulate(ctx, "clus-prop-crossed", n_reps, draw_crossed, truth=0.0),
        id="clus-prop-crossed", method=method,
        scenario="Same 200 customers in both periods, ICC 0.2, no true difference",
    )  # fmt: skip
    return out


def check_welch_bca(ctx: Context) -> list[CheckResult]:
    """Mean difference with a BCa bootstrap interval, from light to heavy tails."""
    method = "Welch mean difference, BCa bootstrap"
    n_reps = ctx.reps()
    out: list[CheckResult] = []

    cid = "welch-normal"
    run = simulate(ctx, 
        cid, n_reps,
        lambda rng: (rng.normal(0, 1, 100), rng.normal(0, 1, 100), {}), truth=0.0,
    )  # fmt: skip
    out += _row(
        ctx,
        run,
        id=cid,
        method=method,
        scenario="Normal data, no true difference, n = 100 per group",
    )

    cid = "welch-lognormal"
    sigma = 1.0
    # The excess here is small (about 7% against 6%), too small to see in a few hundred replicates,
    # so this scenario never runs on fewer than 1,000 (the full run already uses 2,000).
    run = simulate(ctx, 
        cid, max(n_reps, 1000),
        lambda rng: (rng.lognormal(3, sigma, 200), rng.lognormal(3, sigma, 200), {}), truth=0.0,
    )  # fmt: skip
    out += _row(
        ctx, run, id=cid, method=method,
        scenario="Order-value-like lognormal (sigma 1.0, skew 6), no true difference, n = 200 per group",
    )  # fmt: skip

    cid = "welch-lognormal-alt"
    true_diff = _lognormal_mean(3.2, sigma) - _lognormal_mean(3.0, sigma)
    run = simulate(ctx, 
        cid, n_reps,
        lambda rng: (rng.lognormal(3.0, sigma, 300), rng.lognormal(3.2, sigma, 300), {}),
        truth=true_diff,
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id=f"{cid}-cov", module=MODULE, method=method, metric="coverage",
            scenario=f"Lognormal, true mean difference +${true_diff:.2f} (22% higher), n = 300 per group",
            outcomes=run.covered, band=COVERAGE_BAND,
        )
    )  # fmt: skip

    cid = "welch-pareto"
    alpha = 2.5
    run = simulate(ctx, 
        cid, n_reps,
        lambda rng: (rng.pareto(alpha, 500), rng.pareto(alpha, 500), {}), truth=0.0,
    )  # fmt: skip
    out += _row(
        ctx, run, id=cid, method=method,
        scenario=f"Pareto tail (index {alpha:g}, infinite 3rd moment), no true difference, n = 500 per group",
    )  # fmt: skip

    cid = "welch-pareto-alt"
    true_diff = _pareto_mean(alpha) * 0.25
    run = simulate(ctx, 
        cid, n_reps,
        lambda rng: (rng.pareto(alpha, 500), 1.25 * rng.pareto(alpha, 500), {}), truth=true_diff,
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id=f"{cid}-cov", module=MODULE, method=method, metric="coverage",
            scenario=f"Pareto tail (index {alpha:g}), true mean difference +25%, n = 500 per group",
            outcomes=run.covered, band=COVERAGE_BAND,
        )
    )  # fmt: skip

    # Power curve: standardized shift d at n = 150 per group, against the t-test answer.
    for d in (0.15, 0.25, 0.35, 0.45):
        cid = f"welch-power-{d:g}"
        run = simulate(ctx, 
            cid, n_reps,
            lambda rng, d=d: (rng.normal(0, 1, 150), rng.normal(d, 1, 150), {}), truth=d,
        )  # fmt: skip
        analytic = float(TTestIndPower().power(d, 150, 0.05))
        out.append(
            rate_result(
                ctx, id=cid, module=MODULE, method=method, metric="power",
                scenario=f"Power curve: normal data, shift {d:g} SD, n = 150 per group",
                outcomes=run.rejected, band=(max(0.0, analytic - 0.05), min(1.0, analytic + 0.05)),
                curve="Welch / BCa, normal data, n = 150 per group", effect=d, effect_unit="SD",
                detail={"analytic_power": analytic},
                note="Band = the t-test power +/- 5 points.",
            )
        )  # fmt: skip
    return out


def check_welch_large(ctx: Context) -> list[CheckResult]:
    """The same mean difference at the size of a NovaCart quarter: more data helps, not enough."""
    cid, alpha = "welch-pareto-large", 2.5
    # The excess is small, so this scenario never runs on fewer than 1,000 replicates.
    run = simulate(ctx,
        cid, max(ctx.reps(), 1000),
        lambda rng: (rng.pareto(alpha, 2000), rng.pareto(alpha, 2000), {}), truth=0.0,
    )  # fmt: skip
    return _row(
        ctx, run, id=cid, method="Welch mean difference, BCa bootstrap",
        scenario="Pareto tail (index 2.5), no true difference, n = 2,000 per group",
    )  # fmt: skip


def check_welch_unbalanced(ctx: Context) -> list[CheckResult]:
    """Very unequal groups of skewed values: the known limit of the t interval for a mean."""
    method = "Welch t (cluster-robust t when clustered)"
    note = (
        "A known limit: with a small group beside a large one, skew no longer cancels and the "
        "interval is too narrow. The Stat Lab adds a caution to such comparisons."
    )
    cases = (
        ("welch-lognormal-unbal", lambda rng: rng.lognormal(3, 1.0, 40),
         lambda rng: rng.lognormal(3, 1.0, 400),
         "Order-value-like lognormal (sigma 1.0), no true difference, n = 40 vs 400"),
        ("welch-pareto-unbal", lambda rng: rng.pareto(2.5, 50), lambda rng: rng.pareto(2.5, 1000),
         "Pareto tail (index 2.5), no true difference, n = 50 vs 1,000"),
    )  # fmt: skip
    out: list[CheckResult] = []
    for cid, small, large, scenario in cases:
        run = simulate(ctx,
            cid, ctx.reps(),
            lambda rng, small=small, large=large: (small(rng), large(rng), {}), truth=0.0,
        )  # fmt: skip
        out += _row(ctx, run, id=cid, method=method, scenario=scenario, note=note)
    return out


def check_median(ctx: Context) -> list[CheckResult]:
    """The median difference (quantile method) on skewed money."""
    method = "Median difference, percentile bootstrap"
    n_reps = ctx.reps()
    out: list[CheckResult] = []
    sigma = 1.0
    cid = "median-lognormal"
    run = simulate(ctx, 
        cid, n_reps,
        lambda rng: (rng.lognormal(3, sigma, 200), rng.lognormal(3, sigma, 200), {}),
        truth=0.0, method={"continuous_method": "quantile"},
    )  # fmt: skip
    out += _row(
        ctx, run, id=cid, method=method, scenario="Lognormal, no true difference, n = 200 per group"
    )

    cid = "median-lognormal-alt"
    true_diff = math.exp(3.2) - math.exp(3.0)  # lognormal medians are exp(mu)
    run = simulate(ctx, 
        cid, n_reps,
        lambda rng: (rng.lognormal(3.0, sigma, 300), rng.lognormal(3.2, sigma, 300), {}),
        truth=true_diff, method={"continuous_method": "quantile"},
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id=f"{cid}-cov", module=MODULE, method=method, metric="coverage",
            scenario=f"Lognormal, true median difference +${true_diff:.2f}, n = 300 per group",
            outcomes=run.covered, band=COVERAGE_BAND,
        )
    )  # fmt: skip
    return out


def check_mean_ci_heavy_tails(ctx: Context) -> list[CheckResult]:
    """BCa interval for one group's mean (the AOV level), on lognormal and Pareto money."""
    method = "Single-group mean, BCa bootstrap"
    n_reps = ctx.reps()
    out: list[CheckResult] = []
    cases = (
        ("bcamean-lognormal", "Lognormal order values (sigma 0.9), n = 300",
         lambda rng: rng.lognormal(3.5, 0.9, 300), _lognormal_mean(3.5, 0.9)),
        ("bcamean-pareto", "Pareto-tailed order values (index 3), n = 500",
         lambda rng: rng.pareto(3.0, 500), _pareto_mean(3.0)),
    )  # fmt: skip
    for cid, scenario, draw, truth in cases:
        flags = []
        for r in range(n_reps):
            interval = inference.bca_mean(
                draw(rep_rng(cid, r)), n_boot=ctx.n_boot, seed=rep_seed(cid, r)
            )
            flags.append(covers(truth, interval.ci_low, interval.ci_high))
        out.append(
            rate_result(
                ctx, id=cid, module=MODULE, method=method, metric="coverage",
                scenario=scenario, outcomes=np.array(flags), band=COVERAGE_BAND,
            )
        )  # fmt: skip
    return out


def check_mann_whitney(ctx: Context) -> list[CheckResult]:
    """Rank test (Brunner-Munzel inference on the rank-biserial correlation)."""
    method = "Mann-Whitney / Brunner-Munzel"
    n_reps = ctx.reps()
    mw = {"continuous_method": "mann_whitney"}
    out: list[CheckResult] = []

    cid = "mw-null"
    run = simulate(ctx, 
        cid, n_reps,
        lambda rng: (rng.lognormal(3, 1, 100), rng.lognormal(3, 1, 100), {}), truth=0.0, method=mw,
    )  # fmt: skip
    out += _row(
        ctx, run, id=cid, method=method, scenario="Identical lognormal groups, n = 100 per group"
    )

    cid = "mw-unequal-spread"
    run = simulate(ctx, 
        cid, n_reps,
        lambda rng: (rng.normal(0, 1, 60), rng.normal(0, 3, 60), {}), truth=0.0, method=mw,
    )  # fmt: skip
    out += _row(
        ctx, run, id=cid, method=method,
        scenario="Same center, spread 1 vs 3 (P(B > A) = 0.5), n = 60 per group",
    )  # fmt: skip

    cid = "mw-alt"
    theta = float(stats.norm.cdf((3.3 - 3.0) / (1.0 * math.sqrt(2))))  # P(B > A), lognormals
    run = simulate(ctx, 
        cid, n_reps,
        lambda rng: (rng.lognormal(3.0, 1, 150), rng.lognormal(3.3, 1, 150), {}),
        truth=2 * theta - 1, method=mw,
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id=f"{cid}-cov", module=MODULE, method=method, metric="coverage",
            scenario=f"Lognormal shift, true rank-biserial r = {2 * theta - 1:.3f}, n = 150 per group",
            outcomes=run.covered, band=COVERAGE_BAND,
        )
    )  # fmt: skip

    for d in (0.15, 0.25, 0.35, 0.45):
        cid = f"mw-power-{d:g}"
        theta_d = float(stats.norm.cdf(d / math.sqrt(2)))
        run = simulate(ctx, 
            cid, n_reps,
            lambda rng, d=d: (rng.normal(0, 1, 150), rng.normal(d, 1, 150), {}),
            truth=2 * theta_d - 1, method=mw,
        )  # fmt: skip
        analytic = float(TTestIndPower().power(d, 150, 0.05))
        out.append(
            rate_result(
                ctx, id=cid, module=MODULE, method=method, metric="power",
                scenario=f"Power curve: normal data, shift {d:g} SD, n = 150 per group",
                outcomes=run.rejected, band=(max(0.0, analytic - 0.12), 1.0),
                curve="Mann-Whitney, normal data, n = 150 per group", effect=d, effect_unit="SD",
                detail={"t_test_power": analytic},
                note="Lower bound = the t-test power - 12 points (the rank test is nearly as "
                "efficient on normal data).",
            )
        )  # fmt: skip
    return out


def check_clustered_mean(ctx: Context) -> list[CheckResult]:
    """Customer-clustered means (cluster-level BCa bootstrap)."""
    method = "Mean difference, cluster-level BCa"
    n_reps = ctx.reps()

    def draw(rng: np.random.Generator, clustered: bool) -> Sample:
        a, ca = _clustered_normal(rng, first_id=0, n_customers=100, mean=10.0, rho=0.3)
        b, cb = _clustered_normal(rng, first_id=10_000, n_customers=100, mean=10.0, rho=0.3)
        extra = {"cluster_a": ca, "cluster_b": cb, "cluster_by": "customer_id"} if clustered else {}
        return a, b, extra

    scenario = "Customers assigned whole to one group, ICC 0.3, no true difference"
    out = _row(
        ctx, simulate(ctx, "clus-mean", n_reps, lambda rng: draw(rng, True), truth=0.0),
        id="clus-mean", method=method, scenario=scenario + " (cluster-robust)",
    )  # fmt: skip
    out += _row(
        ctx, simulate(ctx, "clus-mean-naive", n_reps, lambda rng: draw(rng, False), truth=0.0),
        id="clus-mean-naive", method="Mean difference, BCa, clusters ignored",
        scenario=scenario + " (clusters ignored)", role="contrast",
        fpr_band=(0.08, 1.0), cov_band=(0.0, 0.92),
        note="A contrast, not a guarantee: the cost of treating repeat customers as independent.",
    )  # fmt: skip
    return out


def check_three_state_verdict(ctx: Context) -> list[CheckResult]:
    """Clear change / Inconclusive / No meaningful change, with the user's threshold."""
    method = "Three-state verdict (interval + TOST)"
    n_reps = ctx.reps()
    out: list[CheckResult] = []

    def rate(p_b: float) -> Callable[[np.random.Generator], Sample]:
        return lambda rng: _binary(rng, 0.10, p_b, 7200)  # SE of the difference = 0.5 pp

    cases = (
        ("verdict-null", 0.10, 0.0, "no true change (10% vs 10%)"),
        ("verdict-edge", 0.12, 2.0, "true change exactly at the threshold (+2 pp)"),
        ("verdict-big", 0.14, 4.0, "true change twice the threshold (+4 pp)"),
    )
    runs = {
        cid: simulate(ctx, cid, n_reps, rate(p_b), truth=truth, threshold=2.0)
        for cid, p_b, truth, _ in cases
    }
    head = "Rates, threshold 2 pp, n = 7,200 per group, "
    out.append(
        rate_result(
            ctx, id="verdict-null-nmc", module=MODULE, method=method, metric="detection",
            scenario=head + "no true change: share called 'No meaningful change'",
            outcomes=runs["verdict-null"].states == "no_meaningful_change", band=(0.90, 1.0),
        )
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id="verdict-null-false-clear", module=MODULE, method=method, metric="fpr",
            scenario=head + "no true change: share wrongly called 'Clear change'",
            outcomes=runs["verdict-null"].states == "clear_change", band=(0.0, 0.05),
        )
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id="verdict-edge-false-equivalence", module=MODULE, method=method, metric="fpr",
            scenario=head + "change exactly at the threshold: share wrongly called 'No meaningful change'",
            outcomes=runs["verdict-edge"].states == "no_meaningful_change", band=(0.0, 0.05),
            note="Equivalence is only claimed when the whole interval sits inside the threshold, "
            "so a change at the threshold should almost never be waved through (about 2.5%).",
        )
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id="verdict-big-clear", module=MODULE, method=method, metric="detection",
            scenario=head + "true change twice the threshold: share called 'Clear change'",
            outcomes=runs["verdict-big"].states == "clear_change", band=(0.95, 1.0),
        )
    )  # fmt: skip

    cid = "verdict-mean-null"
    run = simulate(ctx, 
        cid, n_reps,
        lambda rng: (rng.normal(0, 1, 128), rng.normal(0, 1, 128), {}), truth=0.0, threshold=0.5,
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id=f"{cid}-nmc", module=MODULE, method=method, metric="detection",
            scenario="Means (BCa), threshold 0.5 SD, n = 128 per group, no true change: "
            "share called 'No meaningful change'",
            outcomes=run.states == "no_meaningful_change", band=(0.90, 1.0),
        )
    )  # fmt: skip
    cid = "verdict-mean-big"
    run = simulate(ctx, 
        cid, n_reps,
        lambda rng: (rng.normal(0, 1, 128), rng.normal(1.0, 1, 128), {}), truth=1.0, threshold=0.5,
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id=f"{cid}-clear", module=MODULE, method=method, metric="detection",
            scenario="Means (BCa), threshold 0.5 SD, n = 128 per group, true change 1 SD: "
            "share called 'Clear change'",
            outcomes=run.states == "clear_change", band=(0.95, 1.0),
        )
    )  # fmt: skip
    return out


CHECKS: list[CheckFn] = [
    check_two_proportion,
    check_clustered_proportion,
    check_welch_bca,
    check_welch_large,
    check_welch_unbalanced,
    check_median,
    check_mean_ci_heavy_tails,
    check_mann_whitney,
    check_clustered_mean,
    check_three_state_verdict,
]
