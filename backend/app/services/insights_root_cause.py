"""Automated multi-dimension root cause via Kitagawa rate-and-mix decomposition (L-INSIGHTS).

Pure function module (no FastAPI imports). Implements API.md Wave 6 pin 2c:
- Generalized Kitagawa decomposition across every eligible dimension (`channel`, `device`,
  `region`, `tier` on NovaCart; categorical columns with 2-50 values on uploaded CSVs).
- Binary metrics use `services.inference.rate_mix_breakdown`, `proportion_difference`,
  `tost_proportions`, `sign_test`, `cochran_mantel_haenszel`, and `verdict`.
- Continuous metrics use the symmetric Kitagawa mean-and-mix identity with seeded vectorized
  bootstrap CIs (`SEED = 20261203`), Welch per-segment intervals, `sign_test`, and `verdict`.
- Small-cell protection (`n < 30`) dims sparse segments and provides an empirical-Bayes /
  shrinkage `adjusted_value`.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats

from app.schemas import (
    ComparisonMode,
    ComparisonWindowSpec,
    Filters,
    RootCauseDimension,
    RootCauseResponse,
    RootCauseSegmentDriver,
    SqlTraceEntry,
    StatLabPreset,
    Verdict,
    VerdictBasis,
    VerdictUnit,
)
from app.services import SEED, InsufficientDataError
from app.services import inference as inf
from app.services.comparison import ResolvedComparisonWindow, resolve_comparison_window
from app.services.modeling import eb_beta_binomial_shrink

SMALL_CELL_N = 30
CI_LEVEL = 0.95
N_BOOT_BINARY = 2000
N_BOOT_CONTINUOUS = 1000

NOVACART_RC_METRICS: dict[str, tuple[bool, VerdictUnit, VerdictBasis, float]] = {
    # metric: (is_binary, unit, basis, threshold)
    "converted": (True, "pp", "rate", 0.5),
    "aov": (False, "usd", "mean", 5.0),
    "gross_revenue": (False, "usd", "mean", 5.0),
    "net_margin": (False, "usd", "mean", 5.0),
    "checkout_latency_ms": (False, "ms", "mean", 25.0),
}


@dataclass(frozen=True)
class DimensionFrame:
    """Aggregated segment-by-period frame plus exact SQL trace for one dimension."""

    dimension: str
    frame: pd.DataFrame
    sql: list[SqlTraceEntry]


def resolve_insights_window(
    mode: ComparisonMode | None,
    window: ComparisonWindowSpec | None,
    date_min: dt.date,
    date_max: dt.date,
    *,
    default_mode: str = "qoq",
    allow_half_split_fallback: bool = False,
) -> ResolvedComparisonWindow:
    """Resolve comparison window via `services.comparison.resolve_comparison_window`.

    For uploaded CSVs with shorter date spans when `mode is None`, `allow_half_split_fallback`
    tries `default_mode`, then `"mom"`, then splits `[date_min, date_max]` at its midpoint.
    """
    if mode is not None or not allow_half_split_fallback:
        return resolve_comparison_window(
            mode,
            window,
            date_min,
            date_max,
            default_mode="mom" if default_mode == "mom" else "qoq",
        )
    order: tuple[str, ...] = ("qoq", "mom") if default_mode == "qoq" else ("mom", "qoq")
    for candidate in order:
        try:
            return resolve_comparison_window(
                None,
                None,
                date_min,
                date_max,
                default_mode="mom" if candidate == "mom" else "qoq",
            )
        except InsufficientDataError:
            continue
    span_days = (date_max - date_min).days
    if span_days < 3:
        raise InsufficientDataError(
            "the date range needs at least 4 calendar days for a period comparison"
        )
    mid = date_min + dt.timedelta(days=span_days // 2)
    spec = ComparisonWindowSpec(
        previous_from=date_min,
        previous_to=mid,
        current_from=mid + dt.timedelta(days=1),
        current_to=date_max,
    )
    return resolve_comparison_window("custom", spec, date_min, date_max)


def _period_preset(
    *,
    dataset: str,
    filters: Filters,
    metric: str,
    dimension: str,
    window: ResolvedComparisonWindow,
    date_col_name: str | None = None,
    top_segments: list[str] | None = None,
) -> StatLabPreset:
    """Build a valid, runnable StatLabPreset for a Root Cause dimension."""
    hyp_metric = "gross_revenue" if (dataset == "novacart" and metric == "aov") else metric
    base_filters = filters.model_copy(update={"dataset": dataset})

    if window.mode == "mom":
        prev_label = f"{window.previous_from.year:04d}-{window.previous_from.month:02d}"
        curr_label = f"{window.current_from.year:04d}-{window.current_from.month:02d}"
        group_by = "month" if dataset == "novacart" else f"{date_col_name}:month"
        return StatLabPreset(
            module="hypothesis",
            params={"metric": hyp_metric, "group_by": group_by, "groups": [prev_label, curr_label]},
            filters=base_filters,
        )
    if window.mode == "qoq":
        prev_q = f"{window.previous_from.year:04d}-Q{(window.previous_from.month - 1) // 3 + 1}"
        curr_q = f"{window.current_from.year:04d}-Q{(window.current_from.month - 1) // 3 + 1}"
        group_by = "quarter" if dataset == "novacart" else f"{date_col_name}:quarter"
        return StatLabPreset(
            module="hypothesis",
            params={"metric": hyp_metric, "group_by": group_by, "groups": [prev_q, curr_q]},
            filters=base_filters,
        )
    # Custom window: compare the two largest segments in the current window.
    window_filters = base_filters.model_copy(
        update={
            "date_from": min(window.previous_from, window.current_from),
            "date_to": max(window.previous_to, window.current_to),
        }
    )
    if top_segments and len(top_segments) >= 2:
        return StatLabPreset(
            module="hypothesis",
            params={"metric": hyp_metric, "group_by": dimension, "groups": top_segments[:2]},
            filters=window_filters,
        )
    return StatLabPreset(
        module="distribution",
        params={"metric": hyp_metric, "trim_pct": 0},
        filters=window_filters,
    )


def _simpson_flag(
    present_a: np.ndarray,
    present_b: np.ndarray,
    values_a: np.ndarray,
    values_b: np.ndarray,
    total_change: float,
) -> bool:
    """Matches `services.modeling.kitagawa_decomposition` Simpson's paradox criterion."""
    both = present_a & present_b
    moves = (values_b - values_a)[both]
    tol = 1e-12
    same_segments = bool((present_a == present_b).all())
    comparable = same_segments and moves.size >= 2
    all_up = comparable and bool((moves > tol).all())
    all_down = comparable and bool((moves < -tol).all())
    return bool((all_up and total_change < -1e-10) or (all_down and total_change > 1e-10))


def _welch_from_moments(
    mean_a: float, var_a: float, n_a: int, mean_b: float, var_b: float, n_b: int, alpha: float
) -> tuple[float, float, float, float, float]:
    """Return `(se, df, ci_low, ci_high, p_value)` from summary moments."""
    va = var_a / n_a if n_a > 1 and var_a > 0 else 0.0
    vb = var_b / n_b if n_b > 1 and var_b > 0 else 0.0
    se = math.sqrt(va + vb)
    diff = mean_b - mean_a
    if se <= 0:
        p = 1.0 if abs(diff) <= 1e-12 else 0.0
        return 0.0, float(max(n_a + n_b - 2, 1)), diff, diff, p
    denom = (va**2 / max(n_a - 1, 1)) + (vb**2 / max(n_b - 1, 1))
    df = (va + vb) ** 2 / denom if denom > 0 else float(max(n_a + n_b - 2, 1))
    half = float(stats.t.isf(alpha / 2, df)) * se
    p_value = float(2 * stats.t.sf(abs(diff / se), df))
    return se, float(df), diff - half, diff + half, p_value


def _decompose_binary_dimension(
    dim: DimensionFrame,
    *,
    dataset: str,
    filters: Filters,
    metric: str,
    threshold: float | None,
    window: ResolvedComparisonWindow,
    date_col_name: str | None = None,
) -> tuple[RootCauseDimension, float, float]:
    """Run Kitagawa decomposition for a binary metric on one dimension."""
    alpha = 1.0 - CI_LEVEL
    df = dim.frame
    if df.empty:
        raise InsufficientDataError(f"no observations for dimension {dim.dimension!r}")

    segments = sorted(str(s) for s in df["segment"].unique())
    by_key = {(str(r["segment"]), str(r["period_tag"])): r for r in df.to_dict("records")}

    k_a = np.array(
        [int(by_key.get((s, "previous"), {}).get("successes", 0)) for s in segments], dtype=float
    )
    n_a = np.array(
        [int(by_key.get((s, "previous"), {}).get("n", 0)) for s in segments], dtype=float
    )
    k_b = np.array(
        [int(by_key.get((s, "current"), {}).get("successes", 0)) for s in segments], dtype=float
    )
    n_b = np.array([int(by_key.get((s, "current"), {}).get("n", 0)) for s in segments], dtype=float)

    total_n_a, total_n_b = int(n_a.sum()), int(n_b.sum())
    total_k_a, total_k_b = int(k_a.sum()), int(k_b.sum())
    if total_n_a == 0 or total_n_b == 0:
        raise InsufficientDataError(
            f"dimension {dim.dimension!r} is empty in one of the comparison periods"
        )

    breakdown = inf.rate_mix_breakdown(
        k_a, n_a, k_b, n_b, segments=segments, n_boot=N_BOOT_BINARY, alpha=alpha, seed=SEED
    )

    # Small-cell EB shrinkage on current-period rates (when >= 2 segments have current data).
    shrunk_map: dict[str, float] = {}
    pop_curr = n_b > 0
    if int(pop_curr.sum()) >= 2:
        try:
            eb = eb_beta_binomial_shrink(
                k_b[pop_curr],
                n_b[pop_curr],
                labels=[segments[i] for i in range(len(segments)) if pop_curr[i]],
            )
            shrunk_map = {row.label: row.shrunk_pct for row in eb.rows}
        except (InsufficientDataError, ValueError):
            shrunk_map = {}

    overall_prev_pct = 100.0 * total_k_a / total_n_a
    overall_curr_pct = 100.0 * total_k_b / total_n_b

    drivers: list[RootCauseSegmentDriver] = []
    seg_changes: list[float] = []
    small_cell_count = 0

    for i, seg in enumerate(segments):
        na_i, nb_i = int(n_a[i]), int(n_b[i])
        ka_i, kb_i = int(k_a[i]), int(k_b[i])
        prev_val = 100.0 * ka_i / na_i if na_i > 0 else (100.0 * kb_i / nb_i if nb_i > 0 else 0.0)
        curr_val = 100.0 * kb_i / nb_i if nb_i > 0 else prev_val
        diff_pp = curr_val - prev_val
        change_ci: tuple[float, float] | None = None
        if na_i > 0 and nb_i > 0:
            pd_res = inf.proportion_difference(ka_i, na_i, kb_i, nb_i, alpha=alpha)
            change_ci = (pd_res.ci_low_pp, pd_res.ci_high_pp)
            seg_changes.append(pd_res.diff_pp)

        is_small = na_i < SMALL_CELL_N or nb_i < SMALL_CELL_N
        adj_val: float | None = None
        if is_small:
            small_cell_count += 1
            if seg in shrunk_map:
                adj_val = shrunk_map[seg]
            else:
                w = nb_i / (nb_i + SMALL_CELL_N) if nb_i > 0 else 0.0
                adj_val = w * curr_val + (1.0 - w) * overall_curr_pct

        drivers.append(
            RootCauseSegmentDriver(
                segment=seg,
                n_previous=na_i,
                n_current=nb_i,
                previous_value=prev_val,
                current_value=curr_val,
                change=diff_pp,
                change_ci=change_ci,
                previous_share_pct=100.0 * na_i / total_n_a,
                current_share_pct=100.0 * nb_i / total_n_b,
                rate_effect=breakdown.segment_rate_effects_pp[i],
                mix_effect=breakdown.segment_mix_effects_pp[i],
                small_cell=is_small,
                adjusted_value=adj_val,
            )
        )

    present_a, present_b = n_a > 0, n_b > 0
    rates_a = np.where(present_a, k_a / np.maximum(n_a, 1), 0.0)
    rates_b = np.where(present_b, k_b / np.maximum(n_b, 1), 0.0)
    simpson = _simpson_flag(present_a, present_b, rates_a, rates_b, breakdown.change_pp)

    # Note: for sign test count segments_up as positive changes among segments present in both.
    segments_up = sum(1 for c in seg_changes if c > 1e-12)
    segments_total = len(segments)
    try:
        st = inf.sign_test(seg_changes)
        sign_p: float | None = st.p_value
    except (InsufficientDataError, ValueError):
        sign_p = None

    try:
        cmh = inf.cochran_mantel_haenszel(k_a, n_a, k_b, n_b, alpha=alpha)
        cmh_p: float | None = cmh.p_value
    except (InsufficientDataError, ValueError):
        cmh_p = None

    # Overall verdict on the total conversion change.
    overall_pd = inf.proportion_difference(total_k_a, total_n_a, total_k_b, total_n_b, alpha=alpha)
    tost_p: float | None = None
    if threshold is not None:
        tost_p = inf.tost_proportions(
            total_k_a, total_n_a, total_k_b, total_n_b, threshold, alpha=alpha / 2
        ).p_value
    v_res = inf.verdict(
        overall_pd.diff_pp,
        overall_pd.ci_low_pp,
        overall_pd.ci_high_pp,
        threshold,
        overall_pd.p_value,
        tost_p,
        ci_level=CI_LEVEL,
    )
    dim_verdict = Verdict(
        state=v_res.state,
        estimate=v_res.estimate,
        ci_low=v_res.ci_low,
        ci_high=v_res.ci_high,
        ci_level=CI_LEVEL,
        relative_pct=overall_pd.relative_pct,
        unit="pp",
        threshold=threshold,
        p_value=max(min(overall_pd.p_value, 1.0), 0.0),
        tost_p=tost_p,
        method=(
            f"Kitagawa rate-and-mix decomposition by {dim.dimension} with "
            f"{N_BOOT_BINARY:,} bootstrap resamples"
        ),
        basis="rate",
    )

    denom = abs(breakdown.rate_effect_pp) + abs(breakdown.mix_effect_pp)
    mix_share = (100.0 * abs(breakdown.mix_effect_pp) / denom) if denom > 1e-12 else None

    top_segs = [
        d.segment
        for d in sorted(drivers, key=lambda d: d.n_previous + d.n_current, reverse=True)
        if d.segment not in ("Anonymous", "Missing", "Unknown")
    ]
    preset = _period_preset(
        dataset=dataset,
        filters=filters,
        metric=metric,
        dimension=dim.dimension,
        window=window,
        date_col_name=date_col_name,
        top_segments=top_segs,
    )

    return (
        RootCauseDimension(
            dimension=dim.dimension,
            total_change=breakdown.change_pp,
            total_change_ci=(breakdown.change_ci_low_pp, breakdown.change_ci_high_pp),
            rate_effect=breakdown.rate_effect_pp,
            rate_effect_ci=(breakdown.rate_ci_low_pp, breakdown.rate_ci_high_pp),
            mix_effect=breakdown.mix_effect_pp,
            mix_effect_ci=(breakdown.mix_ci_low_pp, breakdown.mix_ci_high_pp),
            mix_share_pct=mix_share,
            simpson_detected=simpson,
            segments_up=segments_up,
            segments_total=segments_total,
            sign_test_p=sign_p,
            cmh_p=cmh_p,
            small_cells=small_cell_count,
            drivers=drivers,
            verdict=dim_verdict,
            evidence_level="descriptive",
            investigate=preset,
            sql=dim.sql,
        ),
        overall_prev_pct,
        overall_curr_pct,
    )


def _decompose_continuous_dimension(
    dim: DimensionFrame,
    *,
    dataset: str,
    filters: Filters,
    metric: str,
    unit: VerdictUnit,
    threshold: float | None,
    window: ResolvedComparisonWindow,
    date_col_name: str | None = None,
) -> tuple[RootCauseDimension, float, float]:
    """Run Kitagawa mean-and-mix decomposition for a continuous metric on one dimension."""
    alpha = 1.0 - CI_LEVEL
    df = dim.frame
    if df.empty:
        raise InsufficientDataError(f"no observations for dimension {dim.dimension!r}")

    segments = sorted(str(s) for s in df["segment"].unique())
    by_key = {(str(r["segment"]), str(r["period_tag"])): r for r in df.to_dict("records")}

    n_a = np.array(
        [int(by_key.get((s, "previous"), {}).get("n", 0)) for s in segments], dtype=float
    )
    n_b = np.array([int(by_key.get((s, "current"), {}).get("n", 0)) for s in segments], dtype=float)
    m_a_raw = np.array(
        [float(by_key.get((s, "previous"), {}).get("mean_val", 0.0) or 0.0) for s in segments],
        dtype=float,
    )
    m_b_raw = np.array(
        [float(by_key.get((s, "current"), {}).get("mean_val", 0.0) or 0.0) for s in segments],
        dtype=float,
    )
    v_a = np.array(
        [float(by_key.get((s, "previous"), {}).get("var_val", 0.0) or 0.0) for s in segments],
        dtype=float,
    )
    v_b = np.array(
        [float(by_key.get((s, "current"), {}).get("var_val", 0.0) or 0.0) for s in segments],
        dtype=float,
    )

    total_n_a, total_n_b = int(n_a.sum()), int(n_b.sum())
    if total_n_a == 0 or total_n_b == 0:
        raise InsufficientDataError(
            f"dimension {dim.dimension!r} is empty in one of the comparison periods"
        )

    present_a, present_b = n_a > 0, n_b > 0
    m_a = np.where(present_a, m_a_raw, np.where(present_b, m_b_raw, 0.0))
    m_b = np.where(present_b, m_b_raw, m_a)

    s_a = n_a / n_a.sum()
    s_b = n_b / n_b.sum()
    seg_rate = (m_b - m_a) * (s_a + s_b) / 2.0
    seg_mix = (s_b - s_a) * (m_a + m_b) / 2.0

    overall_prev = float(s_a @ m_a)
    overall_curr = float(s_b @ m_b)
    total_change = overall_curr - overall_prev
    rate_effect = float(seg_rate.sum())
    mix_effect = float(seg_mix.sum())

    # Seeded parametric/multinomial bootstrap preserving exact rate + mix == total in every draw.
    rng = np.random.default_rng(SEED)
    bn_a = rng.multinomial(total_n_a, s_a, size=N_BOOT_CONTINUOUS).astype(float)
    bn_b = rng.multinomial(total_n_b, s_b, size=N_BOOT_CONTINUOUS).astype(float)
    se_a = np.where(n_a > 1, np.sqrt(np.maximum(v_a, 0.0) / np.maximum(n_a, 1.0)), 0.0)
    se_b = np.where(n_b > 1, np.sqrt(np.maximum(v_b, 0.0) / np.maximum(n_b, 1.0)), 0.0)
    bm_a = m_a + rng.standard_normal((N_BOOT_CONTINUOUS, len(segments))) * se_a
    bm_b = m_b + rng.standard_normal((N_BOOT_CONTINUOUS, len(segments))) * se_b
    bs_a = bn_a / total_n_a
    bs_b = bn_b / total_n_b
    bm_a_eff = np.where(bn_a > 0, bm_a, np.where(bn_b > 0, bm_b, 0.0))
    bm_b_eff = np.where(bn_b > 0, bm_b, bm_a_eff)
    b_rate = ((bm_b_eff - bm_a_eff) * (bs_a + bs_b) / 2.0).sum(axis=1)
    b_mix = ((bs_b - bs_a) * (bm_a_eff + bm_b_eff) / 2.0).sum(axis=1)
    b_total = b_rate + b_mix

    ch_lo, ch_hi = (float(x) for x in np.quantile(b_total, [alpha / 2, 1 - alpha / 2]))
    r_lo, r_hi = (float(x) for x in np.quantile(b_rate, [alpha / 2, 1 - alpha / 2]))
    m_lo, m_hi = (float(x) for x in np.quantile(b_mix, [alpha / 2, 1 - alpha / 2]))

    # Overall pooled variance within each period via law of total variance:
    # Var(Y) = E[Var(Y|S)] + Var(E[Y|S]).
    var_prev_within = float(np.sum(np.maximum(n_a - 1, 0) * v_a))
    var_prev_between = float(np.sum(n_a * (m_a - overall_prev) ** 2))
    overall_var_a = (var_prev_within + var_prev_between) / max(total_n_a - 1, 1)

    var_curr_within = float(np.sum(np.maximum(n_b - 1, 0) * v_b))
    var_curr_between = float(np.sum(n_b * (m_b - overall_curr) ** 2))
    overall_var_b = (var_curr_within + var_curr_between) / max(total_n_b - 1, 1)

    overall_se, overall_df, ov_lo, ov_hi, overall_p = _welch_from_moments(
        overall_prev, overall_var_a, total_n_a, overall_curr, overall_var_b, total_n_b, alpha
    )
    tost_p: float | None = None
    if threshold is not None and overall_se > 0:
        tost_p = inf.tost_normal(
            total_change, overall_se, threshold, df=overall_df, alpha=alpha / 2
        ).p_value
    elif threshold is not None:
        tost_p = 0.0 if abs(total_change) < threshold else 1.0

    v_res = inf.verdict(total_change, ov_lo, ov_hi, threshold, overall_p, tost_p, ci_level=CI_LEVEL)
    rel_pct = 100.0 * total_change / abs(overall_prev) if abs(overall_prev) > 1e-12 else None
    dim_verdict = Verdict(
        state=v_res.state,
        estimate=v_res.estimate,
        ci_low=v_res.ci_low,
        ci_high=v_res.ci_high,
        ci_level=CI_LEVEL,
        relative_pct=rel_pct,
        unit=unit,
        threshold=threshold,
        p_value=max(min(overall_p, 1.0), 0.0),
        tost_p=tost_p,
        method=(
            f"Kitagawa mean-and-mix decomposition by {dim.dimension} with "
            f"{N_BOOT_CONTINUOUS:,} bootstrap resamples and Welch overall test"
        ),
        basis="mean",
    )

    drivers: list[RootCauseSegmentDriver] = []
    seg_changes: list[float] = []
    small_cell_count = 0

    for i, seg in enumerate(segments):
        na_i, nb_i = int(n_a[i]), int(n_b[i])
        diff = float(m_b[i] - m_a[i])
        change_ci: tuple[float, float] | None = None
        if na_i > 0 and nb_i > 0:
            _, _, slo, shi, _ = _welch_from_moments(
                float(m_a[i]), float(v_a[i]), na_i, float(m_b[i]), float(v_b[i]), nb_i, alpha
            )
            change_ci = (slo, shi)
            seg_changes.append(diff)

        is_small = na_i < SMALL_CELL_N or nb_i < SMALL_CELL_N
        adj_val: float | None = None
        if is_small:
            small_cell_count += 1
            w = nb_i / (nb_i + SMALL_CELL_N) if nb_i > 0 else 0.0
            adj_val = float(w * m_b[i] + (1.0 - w) * overall_curr)

        drivers.append(
            RootCauseSegmentDriver(
                segment=seg,
                n_previous=na_i,
                n_current=nb_i,
                previous_value=float(m_a[i]),
                current_value=float(m_b[i]),
                change=diff,
                change_ci=change_ci,
                previous_share_pct=100.0 * na_i / total_n_a,
                current_share_pct=100.0 * nb_i / total_n_b,
                rate_effect=float(seg_rate[i]),
                mix_effect=float(seg_mix[i]),
                small_cell=is_small,
                adjusted_value=adj_val,
            )
        )

    simpson = _simpson_flag(present_a, present_b, m_a, m_b, total_change)
    segments_up = sum(1 for c in seg_changes if c > 1e-12)
    try:
        sign_p: float | None = inf.sign_test(seg_changes).p_value
    except (InsufficientDataError, ValueError):
        sign_p = None

    denom = abs(rate_effect) + abs(mix_effect)
    mix_share = (100.0 * abs(mix_effect) / denom) if denom > 1e-12 else None

    top_segs = [
        d.segment
        for d in sorted(drivers, key=lambda d: d.n_previous + d.n_current, reverse=True)
        if d.segment not in ("Anonymous", "Missing", "Unknown")
    ]
    preset = _period_preset(
        dataset=dataset,
        filters=filters,
        metric=metric,
        dimension=dim.dimension,
        window=window,
        date_col_name=date_col_name,
        top_segments=top_segs,
    )

    return (
        RootCauseDimension(
            dimension=dim.dimension,
            total_change=total_change,
            total_change_ci=(ch_lo, ch_hi),
            rate_effect=rate_effect,
            rate_effect_ci=(r_lo, r_hi),
            mix_effect=mix_effect,
            mix_effect_ci=(m_lo, m_hi),
            mix_share_pct=mix_share,
            simpson_detected=simpson,
            segments_up=segments_up,
            segments_total=len(segments),
            sign_test_p=sign_p,
            cmh_p=None,
            small_cells=small_cell_count,
            drivers=drivers,
            verdict=dim_verdict,
            evidence_level="descriptive",
            investigate=preset,
            sql=dim.sql,
        ),
        overall_prev,
        overall_curr,
    )


def build_root_cause(
    *,
    dataset: str,
    metric: str,
    is_binary: bool,
    unit: VerdictUnit,
    threshold: float | None,
    filters: Filters,
    window: ResolvedComparisonWindow,
    dimension_frames: list[DimensionFrame],
    overall_sql: list[SqlTraceEntry],
    date_col_name: str | None = None,
) -> RootCauseResponse:
    """Assemble a complete `RootCauseResponse` across all provided dimension frames."""
    dims: list[RootCauseDimension] = []
    overall_prev: float | None = None
    overall_curr: float | None = None

    for dim_frame in dimension_frames:
        try:
            if is_binary:
                dim_obj, prev_v, curr_v = _decompose_binary_dimension(
                    dim_frame,
                    dataset=dataset,
                    filters=filters,
                    metric=metric,
                    threshold=threshold,
                    window=window,
                    date_col_name=date_col_name,
                )
            else:
                dim_obj, prev_v, curr_v = _decompose_continuous_dimension(
                    dim_frame,
                    dataset=dataset,
                    filters=filters,
                    metric=metric,
                    unit=unit,
                    threshold=threshold,
                    window=window,
                    date_col_name=date_col_name,
                )
        except InsufficientDataError:
            continue
        dims.append(dim_obj)
        if overall_prev is None:
            overall_prev, overall_curr = prev_v, curr_v

    if not dims or overall_prev is None or overall_curr is None:
        raise InsufficientDataError(
            f"not enough data across {window.label} to run root-cause decomposition"
        )

    # Order dimensions by explanatory strength: Simpson reversals first, then |mix| + |rate| desc.
    dims.sort(
        key=lambda d: (
            not d.simpson_detected,
            -(abs(d.mix_effect) + abs(d.rate_effect)),
            d.dimension,
        )
    )

    return RootCauseResponse(
        dataset=dataset,
        metric=metric,
        unit=unit,
        comparison_window=window.label,
        overall_previous=overall_prev,
        overall_current=overall_curr,
        total_change=overall_curr - overall_prev,
        dimensions=dims,
        sql=overall_sql,
    )
