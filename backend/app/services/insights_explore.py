"""Multi-family dataset-wide BH-FDR Explore engine (L-INSIGHTS; API.md Wave 6 pin 2a).

Pure function module (no FastAPI imports). Scans NovaCart or any uploaded CSV across four
families using fast analytic tests (disclosed in `verdict.method`):
- `rate_mix`: analytic Kitagawa mix-effect test across every eligible dimension
- `segment_diff`: period-over-period shifts, campaign shrinkage/small-cell checks (NovaCart),
  and segment-vs-rest Welch / Newcombe comparisons
- `changepoint`: sup-t level-shift scan on the detrended, day-of-week-adjusted series with a
  seeded AR(1)-simulated critical value (search- and autocorrelation-aware) + OLS step fit with
  HAC SEs
- `association`: fast OLS / HC3 / customer-clustered adjusted associations

Applies ONE global Benjamini-Hochberg FDR pass (`services.hypothesis.bh_fdr`) across all `n_tests`,
protects small cells (`n < min_n`) with hierarchical/EB `adjusted_estimate`, attaches exact
`SqlTrace` and runnable `StatLabPreset` to every finding, and ranks `significant_after_fdr` first,
then `|dollar_impact.per_month|` descending when available else `|standardized effect|` descending.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from scipy.signal import lfilter

from app.schemas import (
    DollarImpact,
    EvidenceLevel,
    ExploreFamily,
    ExploreFinding,
    ExploreResponse,
    Filters,
    SqlTraceEntry,
    StatLabPreset,
    Verdict,
    VerdictBasis,
    VerdictUnit,
)
from app.services import InsufficientDataError
from app.services import inference as inf
from app.services.comparison import ResolvedComparisonWindow
from app.services.hypothesis import bh_fdr
from app.services.modeling import eb_beta_binomial_shrink, naive_vs_adjusted

CI_LEVEL = 0.95
MINUS = "−"
P_MIN_ANALYTIC = 1e-300


@dataclass
class ScanCandidate:
    """Intermediate finding before global BH-FDR adjustment and ranking."""

    id: str
    family: ExploreFamily
    title: str
    summary: str
    metric: str
    dimension: str | None
    segment: str | None
    verdict: Verdict
    evidence_level: EvidenceLevel
    p_value: float | None
    dollar_impact: DollarImpact | None
    standardized_effect: float
    small_cell: bool
    adjusted_estimate: float | None
    investigate: StatLabPreset
    sql: list[SqlTraceEntry]


def _clamp_p(p: float) -> float:
    if not math.isfinite(p):
        return 1.0
    if p <= 0.0:
        return P_MIN_ANALYTIC
    return float(min(p, 1.0))


def _fmt_signed(value: float, unit: str = "", digits: int = 2) -> str:
    sign = MINUS if value < 0 else "+"
    mag = abs(value)
    if unit == "usd":
        return f"{sign}${mag:,.{digits}f}"
    if unit:
        return f"{sign}{mag:,.{digits}f} {unit}"
    return f"{sign}{mag:,.{digits}f}"


SEED = 20261203
CHANGEPOINT_METHOD = (
    "Level-shift scan: largest step t-statistic over all split dates in a regression with trend "
    "and day-of-week terms; p-value from 999 seeded AR(1) simulations of the same scan "
    "(search- and autocorrelation-aware); effect from the same regression with HAC standard "
    "errors, whose interval ignores the search over dates"
)
CHANGEPOINT_EDGE_DAYS = 30
CHANGEPOINT_N_SIM = 999
_PHI_BIAS = 0.06  # small-sample bias allowance for the AR(1) coefficient (null calibration)


@dataclass(frozen=True)
class AnalyticStepResult:
    """Result of a fast level-shift scan (sup-t, simulated critical value) on one daily series."""

    split_date: dt.date
    split_index: int
    estimate: float
    ci_low: float
    ci_high: float
    relative_pct: float | None
    p_value: float
    sup_stat: float
    phi: float
    standardized_effect: float
    n_days: int
    pre_days: int
    post_days: int


def _nuisance_basis(n: int, dow: np.ndarray | None) -> np.ndarray:
    """Orthonormal basis of the nuisance space: intercept, linear trend, day-of-week dummies."""
    cols = [np.ones(n), (np.arange(n, dtype=float) - (n - 1) / 2.0) / n]
    if dow is not None:
        cols.extend((dow == d).astype(float) for d in range(1, 7))
    q, _ = np.linalg.qr(np.column_stack(cols))
    return q


def _step_regressors(
    basis: np.ndarray, margin: int, n: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Step dummies for every admissible split, residualized on the nuisance basis.

    Returns `(ks, residualized_steps, squared_norms)` (Frisch-Waugh: the t statistic of a step
    dummy in `y ~ intercept + trend + day-of-week + step_k` depends only on these).
    """
    ks = np.arange(margin, n - margin + 1)
    steps = (np.arange(n)[None, :] >= ks[:, None]).astype(float)
    steps -= (steps @ basis) @ basis.T
    return ks, steps, np.einsum("ij,ij->i", steps, steps)


def _sup_step_t(
    resid: np.ndarray, steps: np.ndarray, norms2: np.ndarray, df: int
) -> tuple[np.ndarray, np.ndarray]:
    """Row-wise sup over split points of |t| for the step dummy (joint regression), and arg-max.

    `resid` holds nuisance-residualized series (one per row); the step's t statistic uses the
    residual variance of the full model (nuisance + that step).
    """
    num = resid @ steps.T
    explained = num**2 / norms2[None, :]
    rss = np.einsum("ij,ij->i", resid, resid)[:, None]
    sigma2 = np.maximum(rss - explained, 1e-300) / df
    t_abs = np.sqrt(explained / sigma2)
    return t_abs.max(axis=1), t_abs.argmax(axis=1)


def analytic_level_shift(
    series: pd.Series,
    *,
    alpha: float = 0.05,
    min_margin: int = CHANGEPOINT_EDGE_DAYS,
    n_sim: int = CHANGEPOINT_N_SIM,
    seed: int = SEED,
) -> AnalyticStepResult:
    """Level-shift scan with a search-, trend- and autocorrelation-aware simulated p-value.

    The statistic is the supremum, over all admissible split dates (at least `min_margin` days
    from either edge), of the |t| of a step dummy in the regression `y ~ 1 + trend + day-of-week
    + step_k` (trend and step are fitted jointly, so a trend is not mistaken for a step and a
    step is not absorbed by the trend). Its null distribution is simulated by running the
    identical scan on `n_sim` seeded AR(1) noise series whose coefficient is estimated from the
    residuals of the fitted step model, so the p-value accounts for the search over split dates,
    for trends and for autocorrelation. The reported effect and CI come from the OLS step fit
    with Newey-West HAC standard errors (the interval does not account for the date search).
    The p-value is floored at `1 / (n_sim + 1)`.
    """
    clean = series.dropna().sort_index()
    n = len(clean)
    margin = max(int(min_margin), int(0.08 * n))
    if n < 2 * margin + 2:
        raise InsufficientDataError(
            f"need at least {2 * margin + 2} observations for changepoint scan"
        )

    dates = pd.DatetimeIndex(clean.index)
    y = clean.to_numpy(dtype=float)
    if float(np.std(y)) <= 1e-12:
        raise InsufficientDataError("series is constant")

    dow = dates.day_of_week.to_numpy()
    has_dow = n >= 28 and len(set(dow.tolist())) == 7
    basis = _nuisance_basis(n, dow if has_dow else None)

    detrended = y - basis @ (basis.T @ y)
    if float(np.std(detrended)) <= 1e-12:
        raise InsufficientDataError("series is constant after detrending")
    ks, steps, norms2 = _step_regressors(basis, margin, n)
    df_resid = n - basis.shape[1] - 1
    sup_obs, best = _sup_step_t(detrended[None, :], steps, norms2, df_resid)
    split_idx = int(ks[best[0]])
    split_date = dates[split_idx].date()

    # OLS step fit (trend + day-of-week) with Newey-West HAC SEs for the effect and its CI.
    step = (np.arange(n) >= split_idx).astype(float)
    t_centered = (np.arange(n, dtype=float) - (n - 1) / 2.0) / max(n, 1)
    cols = [np.ones(n), step, t_centered]
    if has_dow:
        cols.extend((dow == d).astype(float) for d in range(1, 7))
    design = np.column_stack(cols)
    maxlags = min(max(1, int(4.0 * (n / 100.0) ** (2.0 / 9.0))), max(1, n // 4))
    fit = sm.OLS(y, design).fit(cov_type="HAC", cov_kwds={"maxlags": maxlags})
    estimate = float(fit.params[1])
    se_hac = float(fit.bse[1])
    z_crit = float(stats.norm.isf(alpha / 2.0))
    ci_low = estimate - z_crit * se_hac
    ci_high = estimate + z_crit * se_hac
    resid_step = np.asarray(fit.resid, dtype=float)

    # AR(1) coefficient from the step-model residuals (a true step does not inflate it).
    denom = float(np.dot(resid_step, resid_step))
    phi_hat = float(np.dot(resid_step[1:], resid_step[:-1]) / denom) if denom > 0 else 0.0
    phi_hat *= n / max(n - design.shape[1], 1)
    phi = float(min(max(phi_hat + _PHI_BIAS, 0.0), 0.95))

    rng = np.random.default_rng(seed)
    burn = 50
    eps = rng.standard_normal((n_sim, n + burn))
    noise = lfilter([1.0], [1.0, -phi], eps, axis=1)[:, burn:]
    noise = noise - (noise @ basis) @ basis.T
    sup_null, _ = _sup_step_t(noise, steps, norms2, df_resid)
    p_value = float((1 + int(np.sum(sup_null >= sup_obs[0]))) / (n_sim + 1))

    pre_mean = float(y[:split_idx].mean())
    rel_pct = (100.0 * estimate / abs(pre_mean)) if abs(pre_mean) > 1e-12 else None
    resid_sd = float(np.std(resid_step, ddof=1))
    std_eff = abs(estimate) / resid_sd if resid_sd > 1e-12 else 0.0

    return AnalyticStepResult(
        split_date=split_date,
        split_index=split_idx,
        estimate=estimate,
        ci_low=ci_low,
        ci_high=ci_high,
        relative_pct=rel_pct,
        p_value=p_value,
        sup_stat=float(sup_obs[0]),
        phi=phi,
        standardized_effect=std_eff,
        n_days=n,
        pre_days=split_idx,
        post_days=n - split_idx,
    )


def changepoint_caveat(step: AnalyticStepResult) -> str:
    """Plain-language edge / seasonality caveat for a detected level shift ("" when none)."""
    notes: list[str] = []
    near_edge = min(step.pre_days, step.post_days)
    if near_edge < 60:
        side = "start" if step.pre_days < step.post_days else "end"
        notes.append(
            f"it sits only {near_edge} days from the {side} of the data, so the "
            "comparison period on that side is short"
        )
    day = step.split_date
    if (day.month == 12 and day.day >= 20) or (day.month == 1 and day.day <= 10):
        notes.append(
            "it coincides with the New Year holiday, and with under two years of history a "
            "seasonal dip cannot be separated from a lasting step"
        )
    if not notes:
        return ""
    return "Caution: " + "; ".join(notes) + "."


@dataclass(frozen=True)
class CampaignConversionTest:
    """One campaign's conversion against all the other campaigns' sessions, clustered by customer.

    `diff_pp` is campaign minus rest. `design_effect` is the cluster-robust variance over the
    binomial variance, floored at 1 (None when the data cannot be clustered and the sessions are
    treated as independent); `n_clusters` is the number of customers (or anonymous sessions) in
    the union.
    """

    diff_pp: float
    ci_low_pp: float
    ci_high_pp: float
    p_value: float
    tost_p: float | None
    relative_pct: float | None
    statistic: float
    design_effect: float | None
    n_clusters: int | None
    method: str


def _customer_ids(column: pd.Series) -> list[Any]:
    """Customer ids as plain objects, with None for anonymous sessions."""
    return [None if pd.isna(v) else int(v) for v in column.tolist()]


def campaign_vs_rest_clustered(
    clusters: pd.DataFrame,
    campaign_id: int,
    *,
    alpha: float = 0.05,
    threshold_pp: float | None = None,
) -> CampaignConversionTest:
    """Customer-clustered conversion of one campaign against the other campaigns (W7a).

    `clusters` is a `bi_queries.get_campaign_conversion_clusters` frame. Sessions of one customer
    are not independent, and a customer reached through two campaigns sits on both sides of the
    comparison, so the standard error is the cluster-robust delta-method one from
    `inference.cluster_ratio_difference` (clusters shared across the two groups). It is turned into
    a design effect (floored at 1) that scales the counts, and the interval, p-value and TOST are
    the Newcombe hybrid score ones on those effective counts, exactly as the KPI conversion card
    does (`kpi_stats.conversion_verdict`), so the interval and p always agree. Falls back to the
    independent-sessions Newcombe test when there are fewer than two clusters. Raises
    InsufficientDataError when either side has no sessions.
    """
    ids = clusters["campaign_id"].to_numpy()
    rest, mine = clusters[ids != campaign_id], clusters[ids == campaign_id]
    ka, na = int(rest["orders"].sum()), int(rest["sessions"].sum())
    kb, nb = int(mine["orders"].sum()), int(mine["sessions"].sum())
    if min(na, nb) < 1:
        raise InsufficientDataError("a campaign comparison needs sessions on both sides")
    pa, pb = ka / na, kb / nb
    try:
        cluster = inf.cluster_ratio_difference(
            rest["orders"].to_numpy(dtype=float),
            mine["orders"].to_numpy(dtype=float),
            n_a=rest["sessions"].to_numpy(dtype=float),
            n_b=mine["sessions"].to_numpy(dtype=float),
            cluster_a=_customer_ids(rest["customer_id"]),
            cluster_b=_customer_ids(mine["customer_id"]),
            alpha=alpha,
        )
    except InsufficientDataError:
        cluster = None
    binomial = pa * (1 - pa) / na + pb * (1 - pb) / nb
    deff: float | None = None
    if cluster is not None and binomial > 0 and math.isfinite(cluster.se):
        deff = max(1.0, cluster.se**2 / binomial)
    scale = deff or 1.0
    eff = (ka / scale, na / scale, kb / scale, nb / scale)
    low, high = inf._newcombe(*eff, alpha)
    p_value = _clamp_p(inf._newcombe_p(*eff))
    tost_p = None
    if threshold_pp is not None:
        delta = threshold_pp / 100.0
        tost_p = max(
            inf._newcombe_tail(*eff, -delta), inf._newcombe_tail(*eff, delta, complement=True)
        )
    if deff is None:
        how = "sessions treated as independent (no cluster variation to estimate)"
    else:
        how = (
            f"clustered by customer (anonymous sessions count alone): design effect {deff:.3f}, "
            f"{cluster.n_clusters:,} clusters, effective sessions {na / scale:,.0f} vs "
            f"{nb / scale:,.0f}"
        )
    statistic = (
        cluster.statistic
        if cluster is not None and math.isfinite(cluster.statistic)
        else float(stats.norm.isf(p_value / 2.0))
    )
    return CampaignConversionTest(
        diff_pp=100.0 * (pb - pa),
        ci_low_pp=100.0 * low,
        ci_high_pp=100.0 * high,
        p_value=p_value,
        tost_p=tost_p,
        relative_pct=100.0 * (pb / pa - 1.0) if pa > 0 else None,
        statistic=statistic,
        design_effect=deff,
        n_clusters=None if cluster is None else cluster.n_clusters,
        method=f"Newcombe hybrid score interval and test (campaign vs the others; {how})",
    )


def analytic_rate_mix_candidate(
    *,
    finding_id: str,
    dimension: str,
    metric: str,
    is_binary: bool,
    unit: VerdictUnit,
    threshold: float | None,
    frame: pd.DataFrame,
    window: ResolvedComparisonWindow,
    investigate: StatLabPreset,
    sql: list[SqlTraceEntry],
    alpha: float = 0.05,
    monthly_volume: float | None = None,
    aov_usd: float | None = None,
) -> ScanCandidate | None:
    """Fast analytic Kitagawa mix-effect test (delta-method multinomial SE) for one dimension."""
    if frame.empty:
        return None
    segments = sorted(str(s) for s in frame["segment"].unique())
    if len(segments) < 2:
        return None
    by_key = {(str(r["segment"]), str(r["period_tag"])): r for r in frame.to_dict("records")}

    n_a = np.array(
        [int(by_key.get((s, "previous"), {}).get("n", 0)) for s in segments], dtype=float
    )
    n_b = np.array([int(by_key.get((s, "current"), {}).get("n", 0)) for s in segments], dtype=float)
    total_a, total_b = float(n_a.sum()), float(n_b.sum())
    if total_a < 2 or total_b < 2:
        return None

    scale = 100.0 if is_binary else 1.0
    if is_binary:
        k_a = np.array(
            [int(by_key.get((s, "previous"), {}).get("successes", 0)) for s in segments],
            dtype=float,
        )
        k_b = np.array(
            [int(by_key.get((s, "current"), {}).get("successes", 0)) for s in segments],
            dtype=float,
        )
        r_a_raw = np.where(n_a > 0, k_a / np.maximum(n_a, 1.0), 0.0)
        r_b_raw = np.where(n_b > 0, k_b / np.maximum(n_b, 1.0), 0.0)
        var_r_a = np.where(n_a > 0, r_a_raw * (1.0 - r_a_raw) / np.maximum(n_a, 1.0), 0.0)
        var_r_b = np.where(n_b > 0, r_b_raw * (1.0 - r_b_raw) / np.maximum(n_b, 1.0), 0.0)
    else:
        r_a_raw = np.array(
            [float(by_key.get((s, "previous"), {}).get("mean_val", 0.0) or 0.0) for s in segments],
            dtype=float,
        )
        r_b_raw = np.array(
            [float(by_key.get((s, "current"), {}).get("mean_val", 0.0) or 0.0) for s in segments],
            dtype=float,
        )
        va = np.array(
            [float(by_key.get((s, "previous"), {}).get("var_val", 0.0) or 0.0) for s in segments],
            dtype=float,
        )
        vb = np.array(
            [float(by_key.get((s, "current"), {}).get("var_val", 0.0) or 0.0) for s in segments],
            dtype=float,
        )
        var_r_a = np.where(n_a > 1, np.maximum(va, 0.0) / np.maximum(n_a, 1.0), 0.0)
        var_r_b = np.where(n_b > 1, np.maximum(vb, 0.0) / np.maximum(n_b, 1.0), 0.0)

    r_a = np.where(n_a > 0, r_a_raw, np.where(n_b > 0, r_b_raw, 0.0))
    r_b = np.where(n_b > 0, r_b_raw, r_a)
    s_a = n_a / total_a
    s_b = n_b / total_b
    r_bar = 0.5 * (r_a + r_b)
    ds = s_b - s_a
    dr = r_b - r_a

    mix_eff = float(np.sum(ds * r_bar))
    rate_eff = float(np.sum(dr * 0.5 * (s_a + s_b)))
    total_eff = mix_eff + rate_eff

    # Delta-method variance of mix_eff = sum (s_b - s_a) * r_bar:
    # Var(s_a) = (diag(s_a) - s_a s_a^T) / N_a => r_bar^T Sigma_a r_bar.
    var_sa = max(float(np.sum(s_a * r_bar**2) - float(np.dot(s_a, r_bar)) ** 2), 0.0) / total_a
    var_sb = max(float(np.sum(s_b * r_bar**2) - float(np.dot(s_b, r_bar)) ** 2), 0.0) / total_b
    var_rate_part = 0.25 * float(np.sum((ds**2) * (var_r_a + var_r_b)))
    var_mix = var_sa + var_sb + var_rate_part

    mix_scaled = scale * mix_eff
    rate_scaled = scale * rate_eff
    total_scaled = scale * total_eff
    se_scaled = scale * math.sqrt(max(var_mix, 0.0))

    if se_scaled > 1e-12:
        z_stat = mix_scaled / se_scaled
        p_val = _clamp_p(float(2.0 * stats.norm.sf(abs(z_stat))))
        z_crit = float(stats.norm.isf(alpha / 2.0))
        ci_lo = mix_scaled - z_crit * se_scaled
        ci_hi = mix_scaled + z_crit * se_scaled
        tost_p = (
            inf.tost_normal(mix_scaled, se_scaled, threshold, alpha=alpha / 2.0).p_value
            if threshold is not None
            else None
        )
    else:
        z_stat = 0.0
        p_val = 1.0
        ci_lo = ci_hi = mix_scaled
        tost_p = (
            0.0
            if (threshold is not None and abs(mix_scaled) < threshold)
            else (1.0 if threshold is not None else None)
        )

    v_res = inf.verdict(mix_scaled, ci_lo, ci_hi, threshold, p_val, tost_p, ci_level=1.0 - alpha)
    verdict_obj = Verdict(
        state=v_res.state,
        estimate=v_res.estimate,
        ci_low=v_res.ci_low,
        ci_high=v_res.ci_high,
        ci_level=1.0 - alpha,
        relative_pct=None,
        unit=unit,
        threshold=threshold,
        p_value=p_val,
        tost_p=tost_p,
        method=f"Kitagawa mix-effect z-test with multinomial standard errors, by {dimension}",
        basis="rate" if is_binary else "mean",
    )

    # Identify top share-shifting segment for plain-language copy.
    top_idx = int(np.argmax(np.abs(ds)))
    top_seg = segments[top_idx]
    top_share_delta_pp = 100.0 * float(ds[top_idx])

    dollar: DollarImpact | None = None
    if is_binary and monthly_volume is not None and aov_usd is not None and monthly_volume > 0:
        factor = (monthly_volume / 100.0) * aov_usd
        dollar = DollarImpact(
            per_month=mix_scaled * factor,
            ci_low=ci_lo * factor,
            ci_high=ci_hi * factor,
        )
    elif not is_binary and unit == "usd" and monthly_volume is not None and monthly_volume > 0:
        dollar = DollarImpact(
            per_month=mix_scaled * monthly_volume,
            ci_low=ci_lo * monthly_volume,
            ci_high=ci_hi * monthly_volume,
        )

    unit_lbl = "pp" if unit == "pp" else ("" if unit == "usd" else unit)
    if unit == "pp":
        title = (
            f"{top_seg} share shift: {dimension} mix effect of "
            f"{_fmt_signed(mix_scaled, 'pp')} on {metric} ({window.label})"
        )
    else:
        title = (
            f"{dimension.capitalize()} mix shift of {_fmt_signed(mix_scaled, unit_lbl)} "
            f"in {metric} ({window.label})"
        )
    summary = (
        f"Across {window.label}, {top_seg}'s share moved "
        f"{_fmt_signed(top_share_delta_pp, 'pp', 1)} "
        f"(mix effect {_fmt_signed(mix_scaled, unit_lbl)}, 95% CI "
        f"[{_fmt_signed(ci_lo, unit_lbl)}, {_fmt_signed(ci_hi, unit_lbl)}]; "
        f"within-segment rate effect {_fmt_signed(rate_scaled, unit_lbl)}; "
        f"overall change {_fmt_signed(total_scaled, unit_lbl)})."
    )

    return ScanCandidate(
        id=finding_id,
        family="rate_mix",
        title=title,
        summary=summary,
        metric=metric,
        dimension=dimension,
        segment=top_seg,
        verdict=verdict_obj,
        evidence_level="descriptive",
        p_value=p_val,
        dollar_impact=dollar,
        standardized_effect=abs(z_stat),
        small_cell=False,
        adjusted_estimate=None,
        investigate=investigate,
        sql=sql,
    )


def segment_vs_rest_candidates(
    *,
    dataset: str,
    filters: Filters,
    metric: str,
    is_binary: bool,
    unit: VerdictUnit,
    dimension: str,
    agg_frame: pd.DataFrame,
    sql: list[SqlTraceEntry],
    alpha: float = 0.05,
    min_n: int = 30,
    threshold: float | None = None,
) -> list[ScanCandidate]:
    """Fast analytic segment-vs-rest scan over a grouped aggregation frame for uploads/slices."""
    if agg_frame.empty or len(agg_frame) < 2:
        return []
    rows = agg_frame.to_dict("records")
    total_n = sum(int(r["n"]) for r in rows)
    if total_n < 4:
        return []
    total_sum = sum(float(r["total_val"] or 0.0) for r in rows)
    overall_mean = total_sum / total_n
    overall_pct = 100.0 * overall_mean

    # Precompute EB shrinkage for binary metrics, only when some segment is below the sample floor.
    shrunk_map: dict[str, float] = {}
    if is_binary and len(rows) >= 2 and any(int(r["n"]) < min_n for r in rows):
        try:
            ks = np.array([int(round(float(r["total_val"] or 0.0))) for r in rows], dtype=float)
            ns = np.array([int(r["n"]) for r in rows], dtype=float)
            eb = eb_beta_binomial_shrink(ks, ns, labels=[str(r["segment"]) for r in rows])
            shrunk_map = {row.label: row.shrunk_pct for row in eb.rows}
        except (InsufficientDataError, ValueError):
            shrunk_map = {}

    # Compute pooled second moment for rest-of-table variance in O(1) per segment:
    # sum_{i in seg} (x_i - m_seg)^2 = (n_seg - 1) * var_seg
    # sum_{i in seg} x_i^2 = (n_seg - 1) * var_seg + n_seg * m_seg^2
    total_sum_sq = 0.0
    for r in rows:
        ni = int(r["n"])
        mi = float(r["mean_val"] or 0.0)
        vi = max(float(r["var_val"] or 0.0), 0.0)
        total_sum_sq += max(ni - 1, 0) * vi + ni * (mi**2)

    largest_seg = str(rows[0]["segment"])
    second_seg = str(rows[1]["segment"])
    candidates: list[ScanCandidate] = []

    for r in rows:
        seg = str(r["segment"])
        n_seg = int(r["n"])
        n_rest = total_n - n_seg
        if n_seg < 2 or n_rest < 2:
            continue
        is_small = n_seg < min_n
        mean_seg = float(r["mean_val"] or 0.0)
        var_seg = max(float(r["var_val"] or 0.0), 0.0)
        sum_seg = float(r["total_val"] or 0.0)
        mean_rest = (total_sum - sum_seg) / n_rest

        if is_binary:
            k_seg = int(round(sum_seg))
            k_rest = int(round(total_sum - sum_seg))
            k_seg = max(0, min(k_seg, n_seg))
            k_rest = max(0, min(k_rest, n_rest))
            pd_res = inf.proportion_difference(k_rest, n_rest, k_seg, n_seg, alpha=alpha)
            est, lo, hi, p_val = pd_res.diff_pp, pd_res.ci_low_pp, pd_res.ci_high_pp, pd_res.p_value
            p_val = _clamp_p(p_val)
            tost_p = (
                inf.tost_proportions(
                    k_rest, n_rest, k_seg, n_seg, threshold, alpha=alpha / 2.0
                ).p_value
                if threshold is not None
                else None
            )
            rel_pct = pd_res.relative_pct
            std_eff = abs(pd_res.z) if math.isfinite(pd_res.z) else 0.0
            adj_est = (
                shrunk_map.get(
                    seg,
                    (n_seg / (n_seg + min_n)) * (100.0 * mean_seg)
                    + (min_n / (n_seg + min_n)) * overall_pct,
                )
                if is_small
                else None
            )
            method = (
                "Newcombe score interval and test (segment vs rest; rows treated as independent)"
            )
            basis: VerdictBasis = "rate"
        else:
            seg_sum_sq = max(n_seg - 1, 0) * var_seg + n_seg * (mean_seg**2)
            rest_ss = max(total_sum_sq - seg_sum_sq - n_rest * (mean_rest**2), 0.0)
            var_rest = rest_ss / max(n_rest - 1, 1)
            va = var_rest / n_rest
            vb = var_seg / n_seg
            se = math.sqrt(max(va + vb, 0.0))
            est = mean_seg - mean_rest
            if se > 1e-12:
                denom = (va**2 / max(n_rest - 1, 1)) + (vb**2 / max(n_seg - 1, 1))
                df = (va + vb) ** 2 / denom if denom > 0 else float(n_seg + n_rest - 2)
                half = float(stats.t.isf(alpha / 2.0, df)) * se
                lo, hi = est - half, est + half
                t_stat = est / se
                p_val = _clamp_p(float(2.0 * stats.t.sf(abs(t_stat), df)))
                tost_p = (
                    inf.tost_normal(est, se, threshold, df=df, alpha=alpha / 2.0).p_value
                    if threshold is not None
                    else None
                )
                std_eff = abs(t_stat)
            else:
                lo = hi = est
                p_val = 1.0 if abs(est) <= 1e-12 else P_MIN_ANALYTIC
                tost_p = (
                    0.0
                    if (threshold is not None and abs(est) < threshold)
                    else (1.0 if threshold is not None else None)
                )
                std_eff = 0.0
            rel_pct = (100.0 * est / abs(mean_rest)) if abs(mean_rest) > 1e-12 else None
            adj_est = (
                float(
                    (n_seg / (n_seg + min_n)) * mean_seg + (min_n / (n_seg + min_n)) * overall_mean
                )
                if is_small
                else None
            )
            method = "Welch two-sample t-test (segment vs rest; rows treated as independent)"
            basis = "mean"

        v_res = inf.verdict(est, lo, hi, threshold, p_val, tost_p, ci_level=1.0 - alpha)
        verdict_obj = Verdict(
            state=v_res.state,
            estimate=v_res.estimate,
            ci_low=v_res.ci_low,
            ci_high=v_res.ci_high,
            ci_level=1.0 - alpha,
            relative_pct=rel_pct,
            unit=unit,
            threshold=threshold,
            p_value=p_val,
            tost_p=tost_p,
            method=method,
            basis=basis,
        )

        # Build a runnable HypothesisRequest preset.
        peer = second_seg if seg == largest_seg else largest_seg
        params: dict[str, Any] = {"metric": metric, "group_by": dimension}
        if not is_binary:
            params["groups"] = [peer, seg]
        else:
            params["groups"] = [peer, seg]
        preset = StatLabPreset(
            module="hypothesis",
            params=params,
            filters=filters.model_copy(update={"dataset": dataset}),
        )

        if is_small and adj_est is not None:
            raw_disp = f"{100.0 * mean_seg:.1f}%" if is_binary else f"{mean_seg:.3g}"
            adj_disp = f"{adj_est:.1f}%" if is_binary else f"{adj_est:.3g}"
            title = (
                f"{dimension} = {seg} ({raw_disp}) has only n = {n_seg} < {min_n} — "
                f"adjusted to {adj_disp}"
            )
            summary = (
                f"This slice is below the minimum sample floor (n = {n_seg} < {min_n}). "
                f"Small-sample shrinkage pulls its estimate toward the overall "
                f"average ({adj_disp})."
            )
        else:
            unit_lbl = "pp" if unit == "pp" else ("" if unit == "usd" else unit)
            dir_word = "higher" if est >= 0 else "lower"
            title = (
                f"{dimension} = {seg} averaged {_fmt_signed(est, unit_lbl)} "
                f"({dir_word}) on {metric} vs other segments"
            )
            summary = (
                f"{seg} (n = {n_seg:,}) differed by {_fmt_signed(est, unit_lbl)} "
                f"(95% CI [{_fmt_signed(lo, unit_lbl)}, {_fmt_signed(hi, unit_lbl)}]) "
                f"compared with the rest of {dimension} (n = {n_rest:,})."
            )

        candidates.append(
            ScanCandidate(
                id=f"exp-seg-{dimension}-{seg}".lower().replace(" ", "-"),
                family="segment_diff",
                title=title,
                summary=summary,
                metric=metric,
                dimension=dimension,
                segment=seg,
                verdict=verdict_obj,
                evidence_level="descriptive",
                p_value=p_val,
                dollar_impact=None,
                standardized_effect=std_eff,
                small_cell=is_small,
                adjusted_estimate=adj_est,
                investigate=preset,
                sql=sql,
            )
        )
    return candidates


def numeric_association_candidate(
    *,
    dataset: str,
    filters: Filters,
    outcome_name: str,
    outcome_binary: bool,
    predictor_name: str,
    frame: pd.DataFrame,
    sql: list[SqlTraceEntry],
    alpha: float = 0.05,
) -> ScanCandidate | None:
    """Fast analytic OLS slope test (HC3 robust SEs) between two numeric columns on an upload."""
    if len(frame) < 10:
        return None
    y = frame["y"].to_numpy(dtype=float)
    x = frame["x"].to_numpy(dtype=float)
    keep = np.isfinite(y) & np.isfinite(x)
    y, x = y[keep], x[keep]
    if y.size < 10 or float(np.std(x)) <= 1e-12 or float(np.std(y)) <= 1e-12:
        return None

    # Standardize x to 1-SD steps so slope is scale-invariant and readable.
    x_sd = float(np.std(x, ddof=1))
    y_sd = float(np.std(y, ddof=1))
    x_std = (x - float(x.mean())) / x_sd
    design = np.column_stack([np.ones(y.size), x_std])
    fit = sm.OLS(y, design).fit(cov_type="HC3")
    est = float(fit.params[1])
    se = float(fit.bse[1])
    p_val = _clamp_p(float(fit.pvalues[1]))
    t_stat = abs(est / se) if se > 1e-12 else 0.0
    z_crit = float(stats.norm.isf(alpha / 2.0))
    lo, hi = est - z_crit * se, est + z_crit * se
    r_corr = float(np.corrcoef(x, y)[0, 1])

    v_res = inf.verdict(est, lo, hi, None, p_val, None, ci_level=1.0 - alpha)
    verdict_obj = Verdict(
        state=v_res.state,
        estimate=v_res.estimate,
        ci_low=v_res.ci_low,
        ci_high=v_res.ci_high,
        ci_level=1.0 - alpha,
        relative_pct=None,
        unit="units",
        threshold=None,
        p_value=p_val,
        tost_p=None,
        method="OLS slope per 1 SD with HC3 robust standard errors (rows treated as independent)",
        basis="mean",
    )
    preset = StatLabPreset(
        module="regression",
        params={
            "outcome": outcome_name,
            "predictors": [predictor_name],
            "controls": [],
            "family": "logit" if outcome_binary else "ols",
        },
        filters=filters.model_copy(update={"dataset": dataset}),
    )
    dir_word = "positively" if est >= 0 else "negatively"
    title = (
        f"{predictor_name} is {dir_word} associated with {outcome_name} "
        f"(r = {r_corr:+.2f}, {_fmt_signed(est)} per 1 SD)"
    )
    summary = (
        f"Across {y.size:,} rows, a +1 SD increase in {predictor_name} (+{x_sd:.3g}) "
        f"corresponds to {_fmt_signed(est)} in {outcome_name} (95% CI [{_fmt_signed(lo)}, "
        f"{_fmt_signed(hi)}], HC3 robust SEs; standardized β = {est / y_sd:+.2f})."
    )
    return ScanCandidate(
        id=f"exp-assoc-{outcome_name}-{predictor_name}".lower().replace(" ", "-"),
        family="association",
        title=title,
        summary=summary,
        metric=outcome_name,
        dimension=predictor_name,
        segment=None,
        verdict=verdict_obj,
        evidence_level="descriptive",
        p_value=p_val,
        dollar_impact=None,
        standardized_effect=t_stat,
        small_cell=False,
        adjusted_estimate=None,
        investigate=preset,
        sql=sql,
    )


def novacart_promo_association_candidate(
    *,
    filters: Filters,
    frame: pd.DataFrame,
    sql: list[SqlTraceEntry],
    alpha: float = 0.05,
    months_in_range: float = 12.0,
) -> ScanCandidate | None:
    """Adjusted SAVE20 → net_margin association using customer-clustered OLS (T5 flagship)."""
    if len(frame) < 30 or "promo" not in frame.columns or "net_margin" not in frame.columns:
        return None
    controls = [c for c in ("tenure_days", "tier") if c in frame.columns]
    if not controls:
        return None
    clusters = frame["customer_id"] if "customer_id" in frame.columns else None
    try:
        comp = naive_vs_adjusted(
            frame,
            outcome="net_margin",
            treatment=["promo"],
            controls=controls,
            family="ols",
            alpha=alpha,
            unit="usd",
            clusters=clusters,
            huber=False,
        )
    except (InsufficientDataError, ValueError):
        return None

    adj = comp.treatment
    naive = next((c for c in comp.naive if c.term == comp.primary_term), comp.naive[0])
    p_val = _clamp_p(adj.p_value)
    threshold = 5.0
    se = (adj.ci_high - adj.ci_low) / (2.0 * float(stats.norm.isf(alpha / 2.0)))
    tost_p = (
        inf.tost_normal(adj.estimate, se, threshold, alpha=alpha / 2.0).p_value
        if se > 1e-12
        else (0.0 if abs(adj.estimate) < threshold else 1.0)
    )
    v_res = inf.verdict(
        adj.estimate, adj.ci_low, adj.ci_high, threshold, p_val, tost_p, ci_level=1.0 - alpha
    )
    verdict_obj = Verdict(
        state=v_res.state,
        estimate=v_res.estimate,
        ci_low=v_res.ci_low,
        ci_high=v_res.ci_high,
        ci_level=1.0 - alpha,
        relative_pct=None,
        unit="usd",
        threshold=threshold,
        p_value=p_val,
        tost_p=tost_p,
        method="Customer-clustered OLS adjusted for customer tier and tenure",
        basis="mean",
    )

    n_promo = int(pd.Series(frame["promo"]).astype(bool).sum())
    monthly_promo = n_promo / max(months_in_range, 1.0)
    dollar = (
        DollarImpact(
            per_month=adj.estimate * monthly_promo,
            ci_low=adj.ci_low * monthly_promo,
            ci_high=adj.ci_high * monthly_promo,
        )
        if monthly_promo > 0
        else None
    )
    std_eff = abs(adj.estimate / se) if se > 1e-12 else 0.0

    title = (
        f"SAVE20 promo is associated with {_fmt_signed(adj.estimate, 'usd')} net profit per order "
        "after adjusting for tier and tenure"
    )
    summary = (
        f"Unadjusted averages make SAVE20 look higher ({_fmt_signed(naive.estimate, 'usd')}/order) "
        f"because VIP customers redeem it far more often; adjusting for tier and tenure reverses "
        f"the association to {_fmt_signed(adj.estimate, 'usd')}/order "
        f"(95% CI [{_fmt_signed(adj.ci_low, 'usd')}, {_fmt_signed(adj.ci_high, 'usd')}])."
    )
    preset = StatLabPreset(
        module="regression",
        params={
            "outcome": "net_margin",
            "predictors": ["promo"],
            "controls": controls,
            "family": "ols",
        },
        filters=filters.model_copy(),
    )
    return ScanCandidate(
        id="exp-confounding-promo",
        family="association",
        title=title,
        summary=summary,
        metric="net_margin",
        dimension="promo",
        segment="SAVE20",
        verdict=verdict_obj,
        evidence_level="adjusted_association",
        p_value=p_val,
        dollar_impact=dollar,
        standardized_effect=std_eff,
        small_cell=False,
        adjusted_estimate=None,
        investigate=preset,
        sql=sql,
    )


def fdr_adjusted_verdict(verdict: Verdict, *, significant: bool, n_tests: int) -> Verdict:
    """Make a verdict honest about multiplicity: a raw `clear_change` that did not survive the
    BH-FDR pass is reported as `inconclusive`, and the method discloses the correction."""
    state = verdict.state
    if state == "clear_change" and not significant:
        state = "inconclusive"
    note = f"BH-FDR over {n_tests} tests (valid for independent or positively dependent tests)" + (
        "" if significant or verdict.state != "clear_change" else "; did not clear BH-FDR"
    )
    return verdict.model_copy(update={"state": state, "method": f"{verdict.method}; {note}"})


def finalize_explore_response(
    *,
    dataset: str,
    comparison_window: str | None,
    alpha: float,
    min_n: int,
    max_findings: int,
    candidates: list[ScanCandidate],
    top_sql: list[SqlTraceEntry],
) -> ExploreResponse:
    """Apply ONE global BH-FDR pass across all candidates, rank, and truncate to `max_findings`."""
    n_tests = len(candidates)
    small_cells_suppressed = sum(1 for c in candidates if c.small_cell)

    p_indices: dict[int, int] = {}
    p_vec: list[float] = []
    for idx, cand in enumerate(candidates):
        if cand.p_value is not None and math.isfinite(cand.p_value):
            p_indices[idx] = len(p_vec)
            p_vec.append(float(cand.p_value))

    q_vec: list[float | None] = []
    if p_vec:
        q_vec = bh_fdr(p_vec, q=alpha).q_values

    findings: list[ExploreFinding] = []
    for idx, cand in enumerate(candidates):
        q_val: float | None = None
        if idx in p_indices:
            raw_q = q_vec[p_indices[idx]]
            q_val = float(raw_q) if raw_q is not None else None
        sig = q_val is not None and q_val < alpha and not cand.small_cell

        if cand.dollar_impact is not None and math.isfinite(cand.dollar_impact.per_month):
            rank_score = float(abs(cand.dollar_impact.per_month))
        else:
            rank_score = float(max(cand.standardized_effect, 0.0))

        findings.append(
            ExploreFinding(
                id=cand.id,
                family=cand.family,
                title=cand.title,
                summary=cand.summary,
                metric=cand.metric,
                dimension=cand.dimension,
                segment=cand.segment,
                verdict=fdr_adjusted_verdict(cand.verdict, significant=sig, n_tests=n_tests),
                evidence_level=cand.evidence_level,
                p_value=cand.p_value,
                q_value=q_val,
                significant_after_fdr=sig,
                dollar_impact=cand.dollar_impact,
                effect_rank_score=round(rank_score, 4),
                small_cell=cand.small_cell,
                adjusted_estimate=cand.adjusted_estimate,
                investigate=cand.investigate,
                sql=cand.sql,
            )
        )

    n_significant = sum(1 for f in findings if f.significant_after_fdr)

    # Decision 1 ranking: significant_after_fdr first, non-small-cell before small-cell,
    # then |$/month| descending when available else |standardized effect| descending.
    findings.sort(
        key=lambda f: (
            not f.significant_after_fdr,
            f.small_cell,
            0 if f.dollar_impact is not None else 1,
            -f.effect_rank_score,
            f.p_value if f.p_value is not None else 1.0,
            f.id,
        )
    )

    if len(findings) > max_findings:
        small_list = [f for f in findings if f.small_cell]
        regular_list = [f for f in findings if not f.small_cell]
        # Keep up to 2 small-cell warnings visible at the bottom when max_findings allows,
        # never displacing significant findings.
        n_sig_regular = sum(1 for f in regular_list if f.significant_after_fdr)
        spare = max(0, max_findings - n_sig_regular)
        keep_small = min(len(small_list), 2, spare)
        trimmed = regular_list[: max_findings - keep_small] + small_list[:keep_small]
    else:
        trimmed = findings

    return ExploreResponse(
        dataset=dataset,
        comparison_window=comparison_window,
        fdr_method="bh",
        alpha=alpha,
        n_tests=n_tests,
        n_significant=n_significant,
        min_n=min_n,
        small_cells_suppressed=small_cells_suppressed,
        findings=trimmed,
        sql=top_sql,
    )
