# ruff: noqa: E501  (scenario descriptions are prose; they read better unwrapped)
"""Detectors: Simpson's paradox, level shifts (changepoints) and the Explore scan's BH-FDR.

Each check feeds simulated data to the function the product runs: `blindspots.simpson` (the
Simpson card), `timeseries.stl_decompose` + `cusum_changepoints` (STL + block-bootstrap CUSUM, as
`blindspots.latency_shifts` runs them for the Time Series studio and the Lens changepoint), `insights_explore.analytic_level_shift` (the Explore changepoint scan) and
`insights_explore.segment_vs_rest_candidates` + `finalize_explore_response` (the Explore scan with
one global Benjamini-Hochberg pass).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

import numpy as np
import pandas as pd
from scipy import stats
from scipy.signal import lfilter

from app.schemas import Filters
from app.services import InsufficientDataError
from app.services.blindspots import Period, simpson
from app.services.hypothesis import bh_fdr
from app.services.insights_explore import (
    analytic_level_shift,
    finalize_explore_response,
    segment_vs_rest_candidates,
)
from app.services.timeseries import FREQUENCIES, cusum_changepoints, stl_decompose
from app.validation.core import (
    CheckFn,
    CheckResult,
    Context,
    mean_result,
    rate_result,
    rep_rng,
    rep_seed,
)

MODULE_SIMPSON = "Simpson detector"
MODULE_CP = "Changepoint detector"
MODULE_FDR = "Explore scan (BH-FDR)"
SEARCH_Q = 0.05


# --- Simpson's paradox ------------------------------------------------------------------------

CHANNEL_RATES = np.array([0.08, 0.05, 0.04, 0.03, 0.025, 0.02])  # six channels, as NovaCart
Q2_SHARES = np.array([0.30, 0.25, 0.20, 0.10, 0.08, 0.07])
Q3_SHIFTED = np.array([0.10, 0.12, 0.18, 0.22, 0.20, 0.18])  # traffic moves to weak channels
SESSIONS = 60_000
CHANNELS = [f"ch{i}" for i in range(len(CHANNEL_RATES))]
QUARTERS = (
    Period("2026-Q2", dt.date(2026, 4, 1), dt.date(2026, 6, 30)),
    Period("2026-Q3", dt.date(2026, 7, 1), dt.date(2026, 9, 30)),
)


def _funnel(
    rng: np.random.Generator, rates_q2: np.ndarray, rates_q3: np.ndarray, shares_q3: np.ndarray
) -> pd.DataFrame:
    """A `get_channel_funnel`-shaped frame: fixed traffic per channel, binomial orders."""
    rows = []
    totals = {q.label: [0, 0] for q in QUARTERS}
    for period, shares, rates in (
        (QUARTERS[0], Q2_SHARES, rates_q2),
        (QUARTERS[1], shares_q3, rates_q3),
    ):
        for channel, share, rate in zip(CHANNELS, shares, rates, strict=True):
            sessions = int(round(SESSIONS * share))
            orders = int(rng.binomial(sessions, rate))
            totals[period.label][0] += sessions
            totals[period.label][1] += orders
            rows.append((channel, period.label, False, sessions, orders))
    for label, (sessions, orders) in totals.items():
        rows.append(("Overall", label, True, sessions, orders))
    frame = pd.DataFrame(rows, columns=["channel", "quarter", "is_overall", "sessions", "orders"])
    frame["conversion_pct"] = 100 * frame["orders"] / frame["sessions"]
    frame["revenue"] = 0.0
    frame["spend"] = 0.0
    return frame


def check_simpson(ctx: Context) -> list[CheckResult]:
    """Detection rate when Simpson's paradox is planted; false alarms when it is not."""
    method = "Rate-vs-mix paradox rule (every channel one way, total the other)"
    n_reps = ctx.reps()
    out: list[CheckResult] = []

    def run(check_id: str, make: Callable[[np.random.Generator], pd.DataFrame]) -> np.ndarray:
        return np.array(
            [simpson(make(rep_rng(check_id, r)), QUARTERS, {}) is not None for r in range(n_reps)]
        )

    planted_true = float(Q3_SHIFTED @ (CHANNEL_RATES * 1.25))
    q2_true = float(Q2_SHARES @ CHANNEL_RATES)
    flags = run(
        "simpson-planted", lambda rng: _funnel(rng, CHANNEL_RATES, CHANNEL_RATES * 1.25, Q3_SHIFTED)
    )
    out.append(
        rate_result(
            ctx, id="simpson-planted", module=MODULE_SIMPSON, method=method, metric="detection",
            scenario=f"Planted: all 6 channels +25% while traffic moves to weak channels "
            f"(overall {100 * q2_true:.2f}% to {100 * planted_true:.2f}%), 60,000 sessions per quarter",
            outcomes=flags, band=(0.80, 1.0),
        )
    )  # fmt: skip
    flags = run(
        "simpson-none-mix", lambda rng: _funnel(rng, CHANNEL_RATES, CHANNEL_RATES, Q3_SHIFTED)
    )
    out.append(
        rate_result(
            ctx, id="simpson-none-mix", module=MODULE_SIMPSON, method=method, metric="fpr",
            scenario="Not planted: no channel changed, only the traffic mix moved",
            outcomes=flags, band=(0.0, 0.05),
            note="By chance all 6 channels rise with probability 1/64 (1.6%).",
        )
    )  # fmt: skip
    flags = run(
        "simpson-none-rise",
        lambda rng: _funnel(rng, CHANNEL_RATES, CHANNEL_RATES * 1.25, Q2_SHARES),
    )
    out.append(
        rate_result(
            ctx, id="simpson-none-rise", module=MODULE_SIMPSON, method=method, metric="fpr",
            scenario="Not planted: all 6 channels +25% and the mix unchanged (the total rises too)",
            outcomes=flags, band=(0.0, 0.05),
        )
    )  # fmt: skip
    mixed = CHANNEL_RATES * np.array([1.25, 1.25, 1.25, 0.8, 0.8, 0.8])
    flags = run("simpson-none-mixed", lambda rng: _funnel(rng, CHANNEL_RATES, mixed, Q3_SHIFTED))
    out.append(
        rate_result(
            ctx, id="simpson-none-mixed", module=MODULE_SIMPSON, method=method, metric="fpr",
            scenario="Not planted: 3 channels up 25%, 3 down 20%, mix shifted",
            outcomes=flags, band=(0.0, 0.05),
        )
    )  # fmt: skip
    return out


# --- Changepoints -----------------------------------------------------------------------------

N_DAYS = 180
BREAK_DAY = 100
LOCATE_WITHIN = 7  # a detection counts only if it dates the break within a week
LEVEL, NOISE_SD = 200.0, 10.0  # a latency-like level and day-to-day noise
SEASON = np.tile([6.0, 3.0, 0.0, -3.0, -6.0, 0.0, 0.0], 26)[:N_DAYS]  # +/-0.6 SD weekly pattern


def _series(
    rng: np.random.Generator, *, step_sd: float = 0.0, trend_sd: float = 0.0, phi: float = 0.0
) -> pd.Series:
    """Daily series: level + weekly pattern + AR(1) noise; optionally a step or a linear trend.

    `step_sd` is the planted step at day 100 and `trend_sd` the total drift over the series, both
    in noise standard deviations.
    """
    eps = rng.normal(0, 1, N_DAYS + 50)
    noise = lfilter([1.0], [1.0, -phi], eps)[50:] * np.sqrt(1 - phi**2) if phi else eps[50:]
    values = LEVEL + SEASON + NOISE_SD * noise + NOISE_SD * trend_sd * np.arange(N_DAYS) / N_DAYS
    values[BREAK_DAY:] += NOISE_SD * step_sd
    return pd.Series(values, index=pd.date_range("2026-01-01", periods=N_DAYS, freq="D"))


def _stl_cusum_shifts(series: pd.Series, seed: int) -> list[dt.date]:
    """The stages `blindspots.latency_shifts` runs (STL, then block-bootstrap CUSUM on the
    seasonally adjusted series, with the same period, block and segment settings), with the
    bootstrap seeded per replicate: `latency_shifts` itself takes no seed, so it would reuse one
    permutation stream for every replicate."""
    period, _, block, min_segment = FREQUENCIES["D"]
    try:
        stl = stl_decompose(series, period)
        if len(stl.points) < 2 * min_segment:
            return []
        result = cusum_changepoints(
            stl.resid, level=stl.deseasonalized, block_length=block, min_segment=min_segment,
            seed=seed,
        )  # fmt: skip
    except InsufficientDataError:
        return []
    return [s.date for s in result.changepoints if s.magnitude != 0]


def _explore_alarm(series: pd.Series, seed: int) -> list[dt.date]:
    try:
        step = analytic_level_shift(series, n_sim=399, seed=seed)
    except InsufficientDataError:
        return []
    return [step.split_date] if step.p_value < 0.05 else []


def _near_break(dates: list[dt.date]) -> bool:
    truth = dt.date(2026, 1, 1) + dt.timedelta(days=BREAK_DAY)
    return any(abs((d - truth).days) <= LOCATE_WITHIN for d in dates)


def check_changepoint_stl(ctx: Context) -> list[CheckResult]:
    """STL + moving-block-bootstrap CUSUM (Time Series studio, Lens changepoint)."""
    method = "STL + block-bootstrap CUSUM"
    rows = _changepoint_rows(
        ctx, prefix="cp-stl", method=method, detect=_stl_cusum_shifts, speed="slow"
    )
    n_reps = ctx.reps("slow")
    # The floors are what a step alone against a straight line, with no margin, detected here.
    for step, trend, floor in ((1.5, 2.0, 0.70), (3.0, 4.0, 0.87)):
        cid = f"cp-stl-trend-step{step:g}"
        hits = np.array(
            [
                _near_break(
                    _stl_cusum_shifts(
                        _series(rep_rng(cid, r), step_sd=step, trend_sd=trend), rep_seed(cid, r)
                    )
                )
                for r in range(n_reps)
            ]
        )
        rows.append(
            rate_result(
                ctx, id=f"{cid}-det", module=MODULE_CP, method=method, metric="detection",
                scenario=f"Planted step of {step:g} SD at day {BREAK_DAY} of 180 on a steady drift "
                f"of {trend:g} SD, dated within {LOCATE_WITHIN} days",
                outcomes=hits, band=(floor, 1.0),
            )
        )  # fmt: skip
    return rows


def check_changepoint_explore(ctx: Context) -> list[CheckResult]:
    """Sup-t level-shift scan with a simulated critical value (Explore changepoint family)."""
    return _changepoint_rows(
        ctx, prefix="cp-scan", method="Level-shift scan (sup-t, simulated p)",
        detect=_explore_alarm, speed="cheap",
    )  # fmt: skip


def _changepoint_rows(
    ctx: Context,
    *,
    prefix: str,
    method: str,
    detect: Callable[[pd.Series, int], list[dt.date]],
    speed: str,
) -> list[CheckResult]:
    n_reps = ctx.reps(speed)  # type: ignore[arg-type]
    out: list[CheckResult] = []
    nulls = (
        ("flat", "No break: flat level, weekly pattern, independent noise", {}),
        ("trend", "No break: steady upward drift of 2 SD in total", {"trend_sd": 2.0}),
        ("ar1", "No break: autocorrelated noise (AR(1), phi = 0.5)", {"phi": 0.5}),
    )
    for key, scenario, kwargs in nulls:
        cid = f"{prefix}-{key}"
        alarms = np.array(
            [
                bool(detect(_series(rep_rng(cid, r), **kwargs), rep_seed(cid, r)))
                for r in range(n_reps)
            ]
        )
        out.append(
            rate_result(
                ctx, id=f"{cid}-fa", module=MODULE_CP, method=method, metric="fpr",
                scenario=scenario + ", 180 days", outcomes=alarms, band=(0.0, 0.06),
                note="False alarm = any break reported on a series with none.",
            )
        )  # fmt: skip
    for step in (1.5, 3.0):
        cid = f"{prefix}-step{step:g}"
        hits = np.array(
            [
                _near_break(detect(_series(rep_rng(cid, r), step_sd=step), rep_seed(cid, r)))
                for r in range(n_reps)
            ]
        )
        out.append(
            rate_result(
                ctx, id=f"{cid}-det", module=MODULE_CP, method=method, metric="detection",
                scenario=f"Planted step of {step:g} SD at day {BREAK_DAY} of 180, dated within "
                f"{LOCATE_WITHIN} days",
                outcomes=hits, band=(0.80, 1.0),
            )
        )  # fmt: skip
    return out


# --- Explore scan: BH-FDR ---------------------------------------------------------------------

N_SEGMENTS, SEGMENT_N = 40, 800
N_ALTERNATIVE = 8  # half lift the rate, half lower it, so a null segment's "rest" has no drift
LIFT = 0.04
BASE_RATE = 0.10


def _agg_binary(rng: np.random.Generator, truth: np.ndarray) -> pd.DataFrame:
    n = SEGMENT_N
    k = rng.binomial(n, np.clip(BASE_RATE + truth * LIFT, 0, 1))
    p = k / n
    return pd.DataFrame(
        {"segment": [f"s{i:02d}" for i in range(N_SEGMENTS)], "n": n, "total_val": k.astype(float),
         "mean_val": p, "var_val": p * (1 - p) * n / (n - 1)}
    )  # fmt: skip


def _agg_numeric(rng: np.random.Generator, truth: np.ndarray) -> pd.DataFrame:
    n = SEGMENT_N
    cells = [rng.normal(0.17 * t, 1.0, n) for t in truth]  # 0.17 SD: z about 3.4 per segment
    return pd.DataFrame(
        {"segment": [f"s{i:02d}" for i in range(N_SEGMENTS)], "n": n,
         "total_val": [c.sum() for c in cells], "mean_val": [c.mean() for c in cells],
         "var_val": [c.var(ddof=1) for c in cells]}
    )  # fmt: skip


def _scan(agg: pd.DataFrame, *, binary: bool) -> set[str]:
    """Segments the Explore engine reports as significant after its global BH-FDR pass."""
    candidates = segment_vs_rest_candidates(
        dataset="synthetic", filters=Filters(dataset="synthetic"), metric="m", is_binary=binary,
        unit="pp" if binary else "units", dimension="d", agg_frame=agg, sql=[],
    )  # fmt: skip
    response = finalize_explore_response(
        dataset="synthetic", comparison_window=None, alpha=SEARCH_Q, min_n=30,
        max_findings=10_000, candidates=candidates, top_sql=[],
    )  # fmt: skip
    return {f.segment for f in response.findings if f.significant_after_fdr and f.segment}


def _truth_vector(rng: np.random.Generator, n_alt: int) -> np.ndarray:
    """+1 for lifted segments, -1 for lowered ones, 0 for nulls; positions shuffled."""
    truth = np.zeros(N_SEGMENTS)
    truth[: n_alt // 2], truth[n_alt // 2 : n_alt] = 1, -1
    return rng.permutation(truth)


def check_explore_fdr(ctx: Context) -> list[CheckResult]:
    """Realized false discovery rate of the Explore scan, with a mixed null/alternative table."""
    method = "Segment-vs-rest scan, one global BH pass (q = 0.05)"
    n_reps = ctx.reps("medium")
    out: list[CheckResult] = []

    for key, binary, make, label in (
        (
            "explore-fdr-rate",
            True,
            _agg_binary,
            "40 segments of 800 sessions; 8 differ by +/-4 pp (10% base rate)",
        ),
        (
            "explore-fdr-mean",
            False,
            _agg_numeric,
            "40 segments of 800 rows; 8 differ by +/-0.17 SD (numeric metric)",
        ),
    ):
        fdp, power = [], []
        for r in range(n_reps):
            rng = rep_rng(key, r)
            truth = _truth_vector(rng, N_ALTERNATIVE)
            found = _scan(make(rng, truth), binary=binary)
            real = {f"s{i:02d}" for i in np.flatnonzero(truth != 0)}
            false = len(found - real)
            fdp.append(false / max(len(found), 1))
            power.append(len(found & real) / N_ALTERNATIVE)
        out.append(
            mean_result(
                ctx, id=key, module=MODULE_FDR, method=method, metric="fdr", scenario=label,
                values=fdp, band=(0.0, SEARCH_Q), detail={"true_discovery_rate": float(np.mean(power))},
                note="Realized FDR = average share of reported segments that are really null.",
            )
        )  # fmt: skip

    cid = "explore-fdr-global-null"
    any_found = []
    for r in range(n_reps):
        rng = rep_rng(cid, r)
        any_found.append(bool(_scan(_agg_binary(rng, np.zeros(N_SEGMENTS)), binary=True)))
    out.append(
        rate_result(
            ctx, id=cid, module=MODULE_FDR, method=method, metric="fpr",
            scenario="Pure noise: 40 identical segments, share of scans that report anything",
            outcomes=np.array(any_found), band=(0.0, SEARCH_Q),
            note="Under a global null, BH controls the chance of any false discovery at q.",
        )
    )  # fmt: skip

    # The shared BH-FDR routine on its own, independent and positively correlated test statistics.
    for key, rho, label in (
        ("bh-independent", 0.0, "100 independent z-tests, 70 null / 30 shifted by 3"),
        ("bh-correlated", 0.5, "100 equicorrelated z-tests (rho = 0.5), 70 null / 30 shifted by 3"),
    ):
        fdp = []
        for r in range(n_reps):
            rng = rep_rng(key, r)
            shift = np.r_[np.zeros(70), np.full(30, 3.0)]
            common = rng.normal()
            z = shift + np.sqrt(rho) * common + np.sqrt(1 - rho) * rng.normal(size=100)
            result = bh_fdr(2 * stats.norm.sf(np.abs(z)), q=SEARCH_Q)
            rejected = np.array(result.rejected)
            fdp.append(float(rejected[:70].sum()) / max(int(rejected.sum()), 1))
        out.append(
            mean_result(
                ctx, id=key, module=MODULE_FDR, method="bh_fdr (services/hypothesis.py)",
                metric="fdr", scenario=label, values=fdp, band=(0.0, SEARCH_Q),
            )
        )  # fmt: skip
    return out


CHECKS: list[CheckFn] = [
    check_simpson,
    check_changepoint_stl,
    check_changepoint_explore,
    check_explore_fdr,
]
