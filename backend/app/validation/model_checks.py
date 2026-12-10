# ruff: noqa: E501  (scenario descriptions are prose; they read better unwrapped)
"""Regression driver (confounding recovery) and Event Impact difference-in-differences.

`modeling.naive_vs_adjusted` is the function behind the Driver studio; `did.weekly_cells` and
`did.estimate_did` are the Event Impact engine (binning daily rows into relative weeks, then the
pinned estimate).
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd
from scipy import stats
from scipy.signal import lfilter

from app.services import did
from app.services.modeling import ModelComparison, naive_vs_adjusted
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
)

MODULE_DRIVER = "Driver (regression)"
MODULE_DID = "Event Impact (difference-in-differences)"


# --- Regression driver ------------------------------------------------------------------------


def _confounded(
    rng: np.random.Generator, beta: float, *, n: int = 1500, hetero: bool = False
) -> pd.DataFrame:
    """Treatment `t` is chosen by the confounder `x` (selection), and `x` also moves `y`.

    x ~ N(0, 1); t = 1 when 0.8 x + N(0, 1) > 0; y = beta t + 3 x + noise (sd 2, or 2 (1 + |x|) / 1.6
    when `hetero`). A naive comparison of treated and untreated is biased by about +3.
    """
    x = rng.normal(0, 1, n)
    t = (0.8 * x + rng.normal(0, 1, n) > 0).astype(float)
    sd = 2.0 * (1 + np.abs(x)) / 1.6 if hetero else 2.0
    return pd.DataFrame({"y": beta * t + 3.0 * x + rng.normal(0, 1, n) * sd, "t": t, "x": x})


def _clustered_confounded(rng: np.random.Generator, beta: float) -> tuple[pd.DataFrame, np.ndarray]:
    """Customer-level treatment and confounder, repeated orders, a customer effect (ICC 0.3)."""
    customers = 300
    x = rng.normal(0, 1, customers)
    t = (0.8 * x + rng.normal(0, 1, customers) > 0).astype(float)
    sizes = 1 + rng.poisson(3, customers)
    cluster = np.repeat(np.arange(customers), sizes)
    effect = rng.normal(0, math.sqrt(0.3 / 0.7) * 2.0, customers)
    y = beta * t[cluster] + 3.0 * x[cluster] + effect[cluster] + rng.normal(0, 2.0, cluster.size)
    return pd.DataFrame({"y": y, "t": t[cluster], "x": x[cluster]}), cluster


def _fit(frame: pd.DataFrame, **kwargs: object) -> ModelComparison:
    return naive_vs_adjusted(frame, "y", "t", ["x"], **kwargs)  # type: ignore[arg-type]


def _terms(fit: ModelComparison) -> tuple[object, object]:
    naive = next(c for c in fit.naive if c.term == fit.primary_term)
    adjusted = next(c for c in fit.adjusted if c.term == fit.primary_term)
    return naive, adjusted


def check_driver(ctx: Context) -> list[CheckResult]:
    """Does the adjusted coefficient recover a known effect that a naive comparison misses?"""
    method = "Adjusted association (OLS; robust SEs if heteroskedastic)"
    n_reps = ctx.reps()
    out: list[CheckResult] = []
    beta = -2.0

    def run(cid: str, truth: float, draw):  # noqa: ANN001, ANN202
        naive_cov, adj_cov, naive_rej, adj_rej, naive_est, adj_est = [], [], [], [], [], []
        for r in range(n_reps):
            naive, adjusted = _terms(_fit(draw(rep_rng(cid, r))))
            naive_cov.append(covers(truth, naive.ci_low, naive.ci_high))
            adj_cov.append(covers(truth, adjusted.ci_low, adjusted.ci_high))
            naive_rej.append(naive.p_value < 0.05)
            adj_rej.append(adjusted.p_value < 0.05)
            naive_est.append(naive.estimate)
            adj_est.append(adjusted.estimate)
        return (
            np.array(naive_cov), np.array(adj_cov), np.array(naive_rej), np.array(adj_rej),
            float(np.mean(naive_est)), float(np.mean(adj_est)),
        )  # fmt: skip

    nc, ac, _, _, naive_mean, adj_mean = run(
        "driver-confounded", beta, lambda rng: _confounded(rng, beta)
    )
    scenario = f"Confounded: true effect {beta:g}, x drives treatment and outcome, n = 1,500"
    out.append(
        rate_result(
            ctx, id="driver-confounded-adj-cov", module=MODULE_DRIVER, method=method,
            metric="coverage", scenario=scenario + " (adjusted)", outcomes=ac, band=COVERAGE_BAND,
            detail={"mean_estimate": adj_mean, "truth": beta},
        )
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id="driver-confounded-naive-cov", module=MODULE_DRIVER,
            method="Naive comparison (no controls)", metric="coverage",
            scenario=scenario + " (naive)", outcomes=nc, band=(0.0, 0.5), role="contrast",
            detail={"mean_estimate": naive_mean, "truth": beta},
            note=f"A contrast: the naive estimate averages {naive_mean:+.2f} against a true "
            f"{beta:g}, the wrong sign, which is why the studio reports both side by side.",
        )
    )  # fmt: skip

    nc, ac, nr, ar, _, _ = run("driver-null", 0.0, lambda rng: _confounded(rng, 0.0))
    scenario = "Confounded, true effect 0, n = 1,500"
    out.append(
        rate_result(
            ctx, id="driver-null-adj-fpr", module=MODULE_DRIVER, method=method, metric="fpr",
            scenario=scenario + " (adjusted)", outcomes=ar, band=FPR_BAND,
        )
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id="driver-null-naive-fpr", module=MODULE_DRIVER,
            method="Naive comparison (no controls)", metric="fpr",
            scenario=scenario + " (naive)", outcomes=nr, band=(0.5, 1.0), role="contrast",
            note="A contrast: confounding alone makes the naive comparison 'significant'.",
        )
    )  # fmt: skip

    _, ac, _, _, _, _ = run("driver-hetero", beta, lambda rng: _confounded(rng, beta, hetero=True))
    out.append(
        rate_result(
            ctx, id="driver-hetero-adj-cov", module=MODULE_DRIVER, method=method, metric="coverage",
            scenario=f"Confounded, true effect {beta:g}, noise grows with |x| (non-constant variance)",
            outcomes=ac, band=COVERAGE_BAND,
            note="Breusch-Pagan switches the tables to HC3 robust errors when variance is unequal.",
        )
    )  # fmt: skip

    cid = "driver-clustered"
    cluster_adj, cluster_naive = [], []
    for r in range(n_reps):
        frame, cluster = _clustered_confounded(rep_rng(cid, r), beta)
        with_clusters = _terms(_fit(frame, clusters=cluster))[1]
        ignoring = _terms(_fit(frame))[1]
        cluster_adj.append(covers(beta, with_clusters.ci_low, with_clusters.ci_high))
        cluster_naive.append(covers(beta, ignoring.ci_low, ignoring.ci_high))
    scenario = f"Customer-level treatment, repeat orders, ICC 0.3, true effect {beta:g}"
    out.append(
        rate_result(
            ctx, id="driver-clustered-adj-cov", module=MODULE_DRIVER,
            method="Adjusted association, customer-clustered SEs", metric="coverage",
            scenario=scenario + " (clustered by customer)", outcomes=np.array(cluster_adj),
            band=COVERAGE_BAND,
        )
    )  # fmt: skip
    out.append(
        rate_result(
            ctx, id="driver-clustered-ignored-cov", module=MODULE_DRIVER,
            method="Adjusted association, clusters ignored", metric="coverage",
            scenario=scenario + " (clusters ignored)", outcomes=np.array(cluster_naive),
            band=(0.0, 0.92), role="contrast",
            note="A contrast: repeat orders from one customer are not independent evidence.",
        )
    )  # fmt: skip
    return out


# --- Event Impact -----------------------------------------------------------------------------

EVENT = dt.date(2026, 8, 12)
DAILY_ROWS = 500  # rows behind each arm-day mean
DAILY_SD = 10.0  # standard deviation of an arm-day mean
SHOCK_SD = 2.0  # arm-specific weekly noise, on top of the daily noise
BASELINE = 100.0
DOW = np.array([3.0, 1.0, 0.0, -1.0, -2.0, 0.0, 2.0])  # weekday pattern shared by both arms


def _daily(
    rng: np.random.Generator,
    *,
    pre_weeks: int,
    post_weeks: int,
    effect: float = 0.0,
    differential_trend: float = 0.0,
    phi: float = 0.0,
) -> pd.DataFrame:
    """Daily mean of a metric for a treated and a control arm around an event.

    Both arms share the weekday pattern and a common weekly shock (which the gap cancels). Each arm
    has its own weekly noise (AR(1) with coefficient `phi`) and daily noise. `effect` is added to
    the treated arm after the event; `differential_trend` is a per-week drift of the treated arm
    relative to control that breaks the parallel-trends assumption.
    """
    weeks = pre_weeks + post_weeks
    days = 7 * weeks
    dates = pd.date_range(EVENT - dt.timedelta(days=7 * pre_weeks), periods=days, freq="D")
    week_index = np.arange(days) // 7
    common = rng.normal(0, 4.0, weeks)[week_index]
    rows = []
    for arm in ("treated", "control"):
        eps = rng.normal(0, 1, weeks + 30)
        weekly = lfilter([1.0], [1.0, -phi], eps)[30:] * np.sqrt(1 - phi**2) if phi else eps[30:]
        value = BASELINE + np.tile(DOW, weeks) + common + SHOCK_SD * weekly[week_index]
        value = value + rng.normal(0, DAILY_SD, days)
        if arm == "treated":
            value = value + differential_trend * (week_index - pre_weeks)
            value = value + effect * (dates >= pd.Timestamp(EVENT))
        rows.append(
            pd.DataFrame({"date": dates, "arm": arm, "n": DAILY_ROWS, "total": value * DAILY_ROWS})
        )
    return pd.concat(rows, ignore_index=True)


def _did(daily: pd.DataFrame, pre_weeks: int, post_weeks: int) -> did.DidEstimate:
    span = (daily["date"].min().date(), daily["date"].max().date())
    cells = did.weekly_cells(daily, EVENT, pre_weeks, post_weeks, kind="mean", span=span)
    return did.estimate_did(cells)


def _gap_sd(phi_free_shock: float = SHOCK_SD) -> float:
    """Standard deviation of one weekly treated-minus-control gap (iid weekly noise)."""
    return math.sqrt(2 * (DAILY_SD**2 / 7 + phi_free_shock**2))


def check_event_impact(ctx: Context) -> list[CheckResult]:
    """False positives and coverage of the weekly-gap DiD, and its parallel-trends check."""
    method = (
        "Difference-in-differences on weekly gaps, t(G - 1) with the SE widened for AR(1) weeks; "
        "G - 2 df for balanced windows under 12 weeks"
    )
    n_reps = ctx.reps()
    out: list[CheckResult] = []

    def run(cid: str, pre: int, post: int, truth: float, **kwargs: float) -> list[did.DidEstimate]:
        return [_did(_daily(rep_rng(cid, r), pre_weeks=pre, post_weeks=post, **kwargs), pre, post)
                for r in range(n_reps)]  # fmt: skip

    cases = (
        ("did-null", 8, 8, 0.0, {}, "No event effect, parallel trends, 8 weeks before and after"),
        ("did-null-ar1", 8, 8, 0.0, {"phi": 0.5},
         "No event effect, parallel trends, weekly noise autocorrelated (AR(1), phi = 0.5), 8 + 8 weeks"),
        ("did-null-short", 3, 3, 0.0, {}, "No event effect, parallel trends, only 3 weeks before and after"),
    )  # fmt: skip
    notes = {
        "did-null-ar1": "Improved, target not met. Widening the standard error for AR(1) weeks "
        "took false positives from 8.7% to about 6.5% (target 4-6%): this row passes only inside "
        "the simulation-error allowance. Lowering the degrees of freedom too gives 6.1%; reaching "
        "6% also needed a larger bias correction, which pushed the independent-week rows out of "
        "band. Windows under 12 weeks get no "
        "correction (about 18% at 4 + 4 weeks if the whole weekly gap is AR(1) 0.5).",
    }
    for cid, pre, post, truth, kwargs, scenario in cases:
        fits = run(cid, pre, post, truth, **kwargs)
        note = notes.get(cid, "")
        out.append(
            rate_result(
                ctx, id=f"{cid}-fpr", module=MODULE_DID, method=method, metric="fpr",
                scenario=scenario, outcomes=[f.p_value < 0.05 for f in fits], band=FPR_BAND,
                note=note,
            )
        )  # fmt: skip
        out.append(
            rate_result(
                ctx, id=f"{cid}-cov", module=MODULE_DID, method=method, metric="coverage",
                scenario=scenario, outcomes=[covers(truth, f.ci_low, f.ci_high) for f in fits],
                band=NULL_COVERAGE_BAND, note=note,
            )
        )  # fmt: skip

    effect = 10.0
    fits = run("did-effect", 8, 8, effect, effect=effect)
    out.append(
        rate_result(
            ctx, id="did-effect-cov", module=MODULE_DID, method=method, metric="coverage",
            scenario=f"Planted event effect +{effect:g} (10% of baseline), parallel trends, 8 + 8 weeks",
            outcomes=[covers(effect, f.ci_low, f.ci_high) for f in fits], band=COVERAGE_BAND,
        )
    )  # fmt: skip
    sd = _gap_sd()
    se = sd * math.sqrt(2 / 8)
    critical = stats.t.isf(0.025, 15)
    analytic = float(
        stats.nct.sf(critical, 15, effect / se) + stats.nct.cdf(-critical, 15, effect / se)
    )
    out.append(
        rate_result(
            ctx, id="did-effect-power", module=MODULE_DID, method=method, metric="power",
            scenario=f"Planted event effect +{effect:g}, parallel trends, 8 + 8 weeks",
            outcomes=[f.p_value < 0.05 for f in fits],
            band=(max(0.0, analytic - 0.07), min(1.0, analytic + 0.07)),
            detail={"analytic_power": analytic},
            note="Band = noncentral-t power from the known gap noise +/- 7 points.",
        )
    )  # fmt: skip

    pre_x = np.arange(-8, 0, dtype=float)
    pre_se = sd / math.sqrt(float(((pre_x - pre_x.mean()) ** 2).sum()))
    pre_critical = stats.t.isf(0.025, 6)
    for trend in (1.0, 3.0):
        fits = run(f"did-trend-{trend:g}", 8, 8, 0.0, differential_trend=trend)
        scenario = (
            f"No event effect, but the treated arm drifts {trend:g} per week "
            f"({trend:g}% of baseline) against control, 8 + 8 weeks"
        )
        out.append(
            rate_result(
                ctx, id=f"did-trend-{trend:g}-fpr", module=MODULE_DID, method=method,
                metric="fpr", scenario=scenario, outcomes=[f.p_value < 0.05 for f in fits],
                band=(0.5, 1.0), role="contrast",
                note="A contrast: with non-parallel trends the estimate is biased "
                f"(by about {8 * trend:g}, against a baseline of 100), so the page relies on "
                "the pre-trend check below to warn the reader.",
            )
        )  # fmt: skip
        analytic = float(
            stats.nct.sf(pre_critical, 6, trend / pre_se)
            + stats.nct.cdf(-pre_critical, 6, trend / pre_se)
        )
        out.append(
            rate_result(
                ctx, id=f"did-trend-{trend:g}-pretest", module=MODULE_DID,
                method="Pre-trend check (slope of pre-event gaps)", metric="power",
                scenario=f"Treated arm drifts {trend:g} per week against control, 8 weeks before "
                "the event: share where the pre-trend check fails",
                outcomes=[not f.pre_trend.passed for f in fits],
                band=(max(0.0, analytic - 0.07), min(1.0, analytic + 0.07)),
                detail={"analytic_power": analytic},
                note="Band = the slope test's own power from the known weekly noise +/- 7 points. "
                "With noisy weeks and only 8 before the event, the check is blunt: it catches "
                "large drifts, not small ones.",
            )
        )  # fmt: skip
    fits = run("did-parallel-pretest", 8, 8, 0.0)
    out.append(
        rate_result(
            ctx, id="did-parallel-pretest-fpr", module=MODULE_DID,
            method="Pre-trend check (slope of pre-event gaps)", metric="fpr",
            scenario="Parallel trends, 8 weeks before the event: share where the pre-trend check fails",
            outcomes=[not f.pre_trend.passed for f in fits], band=FPR_BAND,
        )
    )  # fmt: skip
    return out


CHECKS: list[CheckFn] = [check_driver, check_event_impact]
