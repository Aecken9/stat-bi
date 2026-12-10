"""Channel and campaign unit-economics computation with seeded bootstrap CIs (L-VIZ).

Follows `docs/contracts/API.md` Wave 6 pin 1e and `docs/stats-audit.md` §7:
- Computes CPO (`spend / orders`), ROAS (`revenue / spend`), margin per session
  (`net_margin / sessions`), and net contribution per session (`(net_margin - spend) / sessions`)
  at either ``"channel"`` or ``"campaign"`` level.
- Enforces Wave 2 pin 2 spend scope: when any region, device, or tier filter is active,
  ``spend``, ``cost_per_order``, ``roas``, and ``net_contribution_per_session`` are nulled and
  ``spend_note`` explains why.
- Overall ``cost_per_order`` and ``roas`` cover **paid rows only** (``spend > 0``) with
  ``paid_only_ratios = True`` so $0-spend Organic Search / Direct rows never distort paid ratios.
- Small cells (``sessions < 30`` or ``orders < 5``) are flagged ``small_cell = True`` and omit CIs.
- 95% CIs come from an exact session-level nonparametric bootstrap (``SEED = 20261203``):
  resampling ``N`` sessions with replacement from ``N - K`` non-converting sessions and ``K``
  converting orders is distributionally identical to drawing ``K* ~ Binomial(N, K / N)`` and
  summing ``K*`` orders drawn with replacement from the observed ``(gross_revenue, net_margin)``
  pairs.
- Every row draws from its own seeded stream (``SeedSequence(SEED, spawn_key=(crc32(key),))``),
  so a row's CI is identical whether it is shown alone (filtered) or among all channels.
- When comparing two periods (``comparison_mode`` set), ``economics_period_verdict`` judges the
  change in ``net_contribution_per_session`` (USD) — or ``margin_per_session`` when spend is
  hidden — via ``services/inference.verdict``. The equivalence threshold defaults to
  ``VERDICT_THRESHOLD_PCT`` (5%) of the previous period's absolute value, so
  ``no_meaningful_change`` is reachable.
- Pure functions only (no FastAPI imports).
"""

from __future__ import annotations

import math
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import pandas as pd

from app.services import SEED
from app.services import inference as inf

CI_LEVEL = 0.95
N_BOOT_ECONOMICS = 1000
N_BOOT_VERDICT = 1999
SMALL_CELL_MIN_SESSIONS = 30
SMALL_CELL_MIN_ORDERS = 5
# Default smallest change worth acting on: 5% of the previous period's |value| (the same 5%
# default the per-day flows use).
VERDICT_THRESHOLD_PCT = 5.0
# ...but never below this many USD per session. Net contribution per session passes through
# zero at break-even, where 5% of the previous value shrinks to nothing: every cent of change then
# reads as meaningful (or, at exactly zero, no threshold at all). A quarter per session is about
# 3% of NovaCart's whole-year net contribution per session ($8.48), roughly $1,200 a month at its
# ~4,900 sessions a month: the smallest swing worth a decision. A design decision for the
# orchestrator to confirm (W7a).
VERDICT_FLOOR_USD = 0.25


@dataclass(frozen=True)
class EconomicsEntityOrders:
    """Observed per-order revenue and net margin arrays for one channel or campaign."""

    gross_revenue: np.ndarray
    net_margin: np.ndarray


def is_small_cell(sessions: int, orders: int) -> bool:
    """Wave 6 pin 1e: small cell when sessions < 30 or orders < 5."""
    return sessions < SMALL_CELL_MIN_SESSIONS or orders < SMALL_CELL_MIN_ORDERS


def _entity_rng(seed: int, level: str, key: Any) -> np.random.Generator:
    """Deterministic per-row stream: depends only on ``(seed, level, key)``, never on row order."""
    spawn_key = zlib.crc32(f"{level}:{key}".encode())
    return np.random.default_rng(np.random.SeedSequence(seed, spawn_key=(spawn_key,)))


def _safe_ratio(num: float, den: float) -> float | None:
    if den <= 0 or not math.isfinite(num) or not math.isfinite(den):
        return None
    val = num / den
    return float(val) if math.isfinite(val) else None


def _bootstrap_session_totals(
    rng: np.random.Generator,
    sessions: int,
    revenues: np.ndarray,
    margins: np.ndarray,
    n_boot: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Exact session-level bootstrap returning ``(orders_boot, rev_boot, margin_boot)``.

    Drawing ``N`` sessions with replacement from ``N - K`` zero-revenue sessions and ``K``
    observed orders is exact via ``K* ~ Binomial(N, K / N)`` followed by summing ``K*`` draws
    with replacement from the ``K`` observed order vectors.
    """
    k_obs = int(revenues.size)
    if sessions <= 0 or k_obs == 0:
        zeros = np.zeros(n_boot, dtype=float)
        return zeros, zeros, zeros

    p_conv = min(1.0, max(0.0, k_obs / sessions))
    k_star = rng.binomial(sessions, p_conv, size=n_boot)
    rev_boot = np.empty(n_boot, dtype=float)
    margin_boot = np.empty(n_boot, dtype=float)

    # Vectorize in chunks of total sampled orders to keep peak memory small and fast.
    total_draws = int(k_star.sum())
    if total_draws == 0:
        rev_boot.fill(0.0)
        margin_boot.fill(0.0)
        return k_star.astype(float), rev_boot, margin_boot

    # Process replicates in batches of <= 250,000 order draws for low memory footprint.
    batch_limit = 250_000
    start = 0
    while start < n_boot:
        acc = 0
        end = start
        while end < n_boot and (acc + int(k_star[end]) <= batch_limit or end == start):
            acc += int(k_star[end])
            end += 1
        counts = k_star[start:end]
        if acc == 0:
            rev_boot[start:end] = 0.0
            margin_boot[start:end] = 0.0
        else:
            idx = rng.integers(0, k_obs, size=acc)
            # Compute per-replicate sums via reduceat over non-zero counts.
            offsets = np.empty(counts.size, dtype=np.int64)
            offsets[0] = 0
            if counts.size > 1:
                np.cumsum(counts[:-1], out=offsets[1:])
            nonzero = counts > 0
            rev_sums = np.zeros(counts.size, dtype=float)
            margin_sums = np.zeros(counts.size, dtype=float)
            if np.any(nonzero):
                nz_offsets = offsets[nonzero]
                rev_sums[nonzero] = np.add.reduceat(revenues[idx], nz_offsets)
                margin_sums[nonzero] = np.add.reduceat(margins[idx], nz_offsets)
            rev_boot[start:end] = rev_sums
            margin_boot[start:end] = margin_sums
        start = end

    return k_star.astype(float), rev_boot, margin_boot


def _percentile_interval(
    values: np.ndarray,
    *,
    alpha: float = 1.0 - CI_LEVEL,
    floor: float | None = None,
) -> tuple[float, float] | None:
    finite = values[np.isfinite(values)]
    if finite.size < 20:
        return None
    lo, hi = np.quantile(finite, [alpha / 2.0, 1.0 - alpha / 2.0])
    lo_f, hi_f = float(lo), float(hi)
    if floor is not None:
        lo_f = max(floor, lo_f)
        hi_f = max(floor, hi_f)
    return (lo_f, hi_f)


def bootstrap_row_ci(
    rng: np.random.Generator,
    *,
    sessions: int,
    spend: float | None,
    revenues: np.ndarray,
    margins: np.ndarray,
    n_boot: int = N_BOOT_ECONOMICS,
    ci_level: float = CI_LEVEL,
) -> dict[str, tuple[float, float] | None]:
    """Compute 95% session-level bootstrap intervals for one channel/campaign row."""
    alpha = 1.0 - ci_level
    k_boot, rev_boot, margin_boot = _bootstrap_session_totals(
        rng, sessions, revenues, margins, n_boot
    )

    cpo_ci: tuple[float, float] | None = None
    roas_ci: tuple[float, float] | None = None
    if spend is not None and spend > 0:
        pos_k = k_boot[k_boot > 0]
        if pos_k.size >= 20:
            cpo_ci = _percentile_interval(spend / pos_k, alpha=alpha, floor=0.0)
        roas_ci = _percentile_interval(rev_boot / spend, alpha=alpha, floor=0.0)

    mps_ci = _percentile_interval(margin_boot / sessions, alpha=alpha)
    ncps_ci: tuple[float, float] | None = None
    if spend is not None:
        ncps_ci = _percentile_interval((margin_boot - spend) / sessions, alpha=alpha)

    return {
        "cost_per_order_ci": cpo_ci,
        "roas_ci": roas_ci,
        "margin_per_session_ci": mps_ci,
        "net_contribution_per_session_ci": ncps_ci,
    }


def build_channel_economics(
    summary_rows: Sequence[Mapping[str, Any]],
    orders_by_key: Mapping[Any, EconomicsEntityOrders],
    *,
    level: Literal["channel", "campaign"],
    spend_hidden: bool,
    statistical: bool,
    spend_prorated: bool = False,
    n_boot: int = N_BOOT_ECONOMICS,
    seed: int = SEED,
) -> tuple[list[dict[str, Any]], dict[str, Any], str | None]:
    """Assemble ``rows``, ``overall``, and ``spend_note`` for ``ChannelEconomicsResponse``.

    Parameters
    ----------
    summary_rows:
        Aggregated rows sorted in display order. Expected keys:
        - channel level: ``channel``, ``sessions``, ``orders``, ``spend``, ``revenue``,
          ``net_margin``
        - campaign level: ``campaign_id``, ``campaign_name``, ``channel``, ``sessions``,
          ``orders``, ``spend``, ``revenue``, ``net_margin``
    orders_by_key:
        Map from ``channel`` (channel level) or ``campaign_id`` (campaign level) to per-order
        ``(gross_revenue, net_margin)`` arrays for session-level bootstrapping.
    spend_prorated:
        True when the date window cuts a month, so monthly spend was pro-rated by the days
        inside the window; explained in ``spend_note``.
    """
    rows_out: list[dict[str, Any]] = []
    unpaid_names: list[str] = []

    total_sessions = 0
    total_orders = 0
    total_spend = 0.0
    total_revenue = 0.0
    total_net_margin = 0.0

    paid_spend = 0.0
    paid_orders = 0
    paid_revenue = 0.0

    for item in summary_rows:
        sessions = int(item["sessions"])
        orders = int(item["orders"])
        revenue = float(item["revenue"])
        net_margin = float(item["net_margin"])
        raw_spend = float(item["spend"]) if item.get("spend") is not None else 0.0
        spend: float | None = None if spend_hidden else raw_spend

        if level == "channel":
            name = str(item["channel"])
            channel = name
            campaign_id: int | None = None
            lookup_key: Any = name
        else:
            name = str(item["campaign_name"])
            channel = str(item["channel"])
            campaign_id = int(item["campaign_id"])
            lookup_key = campaign_id

        small = is_small_cell(sessions, orders)
        cpo = _safe_ratio(spend, float(orders)) if (spend is not None and spend > 0) else None
        roas = _safe_ratio(revenue, spend) if (spend is not None and spend > 0) else None
        mps = _safe_ratio(net_margin, float(sessions))
        ncps = _safe_ratio(net_margin - spend, float(sessions)) if spend is not None else None

        if not spend_hidden and raw_spend <= 0:
            unpaid_names.append(name)

        ci_payload: dict[str, Any] | None = None
        if statistical and not small and sessions > 0:
            entity_orders = orders_by_key.get(lookup_key)
            rev_arr = (
                entity_orders.gross_revenue
                if entity_orders is not None
                else np.empty(0, dtype=float)
            )
            mar_arr = (
                entity_orders.net_margin if entity_orders is not None else np.empty(0, dtype=float)
            )
            ci_payload = bootstrap_row_ci(
                _entity_rng(seed, level, lookup_key),
                sessions=sessions,
                spend=spend,
                revenues=rev_arr,
                margins=mar_arr,
                n_boot=n_boot,
            )

        row_dict: dict[str, Any] = {
            "name": name,
            "channel": channel,
            "campaign_id": campaign_id,
            "sessions": sessions,
            "orders": orders,
            "spend": spend,
            "revenue": revenue,
            "net_margin": net_margin,
            "cost_per_order": cpo,
            "roas": roas,
            "margin_per_session": mps,
            "net_contribution_per_session": ncps,
            "small_cell": small,
        }
        if ci_payload is not None:
            row_dict["ci"] = ci_payload
        rows_out.append(row_dict)

        total_sessions += sessions
        total_orders += orders
        total_revenue += revenue
        total_net_margin += net_margin
        if not spend_hidden:
            total_spend += raw_spend
            if raw_spend > 0:
                paid_spend += raw_spend
                paid_orders += orders
                paid_revenue += revenue

    overall_spend: float | None = None if spend_hidden else total_spend
    overall_cpo = (
        _safe_ratio(paid_spend, float(paid_orders))
        if (not spend_hidden and paid_spend > 0)
        else None
    )
    overall_roas = (
        _safe_ratio(paid_revenue, paid_spend) if (not spend_hidden and paid_spend > 0) else None
    )
    overall_mps = _safe_ratio(total_net_margin, float(total_sessions))
    overall_ncps = (
        _safe_ratio(total_net_margin - total_spend, float(total_sessions))
        if not spend_hidden
        else None
    )

    overall = {
        "sessions": total_sessions,
        "orders": total_orders,
        "spend": overall_spend,
        "revenue": total_revenue,
        "net_margin": total_net_margin,
        "cost_per_order": overall_cpo,
        "roas": overall_roas,
        "margin_per_session": overall_mps,
        "net_contribution_per_session": overall_ncps,
        "paid_only_ratios": True,
    }

    if spend_hidden:
        spend_note: str | None = (
            "Ad spend is only attributed by date and channel; active region, device, or tier "
            "filters hide spend, CPO, ROAS, and net contribution per session."
        )
    elif unpaid_names:
        joined = (
            f"{', '.join(unpaid_names[:-1])} and {unpaid_names[-1]}"
            if len(unpaid_names) > 1
            else unpaid_names[0]
        )
        verb = "carry" if len(unpaid_names) > 1 else "carries"
        spend_note = (
            f"{joined} {verb} $0 tracked ad spend (CPO and ROAS are n/a); "
            "overall cost per order and ROAS are computed over paid channels (spend > 0) only."
        )
    else:
        spend_note = "Overall cost per order and ROAS are computed over paid rows (spend > 0) only."

    if spend_prorated and not spend_hidden:
        spend_note = (
            f"{spend_note} Monthly ad spend is pro-rated by the days of each month inside the "
            "selected dates (for example, 15 of 30 days counts 50% of that month's spend)."
        )

    return rows_out, overall, spend_note


def economics_period_verdict(
    *,
    prev_sessions: int,
    prev_spend: float | None,
    prev_margins: np.ndarray,
    curr_sessions: int,
    curr_spend: float | None,
    curr_margins: np.ndarray,
    spend_hidden: bool,
    threshold_pct: float = VERDICT_THRESHOLD_PCT,
    floor_usd: float = VERDICT_FLOOR_USD,
    n_boot: int = N_BOOT_VERDICT,
    seed: int = SEED,
) -> dict[str, Any]:
    """Judge change in net contribution/session (or margin/session when spend hidden) in USD.

    Uses a seeded session-level bootstrap (``SEED = 20261203``) for the difference
    ``current - previous`` and maps it to Wave 5 ``Verdict`` via ``services/inference.verdict``.
    The smallest change worth acting on is ``threshold_pct`` percent (default 5) of the previous
    period's absolute value, but never less than ``floor_usd`` (default $0.25) per session, so a
    previous value near break-even keeps a usable equivalence margin instead of a vanishing one.
    """
    metric_name = "margin per session" if spend_hidden else "net contribution per session"

    if (
        min(prev_sessions, curr_sessions) < SMALL_CELL_MIN_SESSIONS
        or min(int(prev_margins.size), int(curr_margins.size)) < SMALL_CELL_MIN_ORDERS
    ):
        return {
            "state": "insufficient_data",
            "estimate": None,
            "ci_low": None,
            "ci_high": None,
            "ci_level": CI_LEVEL,
            "relative_pct": None,
            "unit": "usd",
            "threshold": None,
            "p_value": None,
            "tost_p": None,
            "method": (
                f"Too few sessions or orders to compare {metric_name} "
                f"(fewer than {SMALL_CELL_MIN_SESSIONS} sessions or {SMALL_CELL_MIN_ORDERS} orders)"
            ),
            "basis": "mean",
        }

    p_spend = 0.0 if spend_hidden else float(prev_spend or 0.0)
    c_spend = 0.0 if spend_hidden else float(curr_spend or 0.0)

    prev_val = (float(prev_margins.sum()) - p_spend) / prev_sessions
    curr_val = (float(curr_margins.sum()) - c_spend) / curr_sessions
    diff = curr_val - prev_val
    relative_threshold = threshold_pct / 100.0 * abs(prev_val)
    threshold = max(relative_threshold, floor_usd)
    rel_pct = 100.0 * (diff / abs(prev_val)) if abs(prev_val) > 1e-12 else None

    rng = np.random.default_rng(seed)
    dummy_prev = np.zeros_like(prev_margins)
    dummy_curr = np.zeros_like(curr_margins)
    _, _, prev_m_boot = _bootstrap_session_totals(
        rng, prev_sessions, dummy_prev, prev_margins, n_boot
    )
    _, _, curr_m_boot = _bootstrap_session_totals(
        rng, curr_sessions, dummy_curr, curr_margins, n_boot
    )
    prev_boot = (prev_m_boot - p_spend) / prev_sessions
    curr_boot = (curr_m_boot - c_spend) / curr_sessions
    diffs = curr_boot - prev_boot

    alpha = 1.0 - CI_LEVEL
    ci_low, ci_high = (float(v) for v in np.quantile(diffs, [alpha / 2.0, 1.0 - alpha / 2.0]))

    # Two-sided bootstrap p-value floored at 1 / (B + 1) (Wave 6 pin 0).
    p_le = (int(np.sum(diffs <= 0.0)) + 1) / (n_boot + 1)
    p_ge = (int(np.sum(diffs >= 0.0)) + 1) / (n_boot + 1)
    p_value = min(1.0, 2.0 * min(p_le, p_ge))
    p_floor = 1.0 / (n_boot + 1)
    p_value = max(p_floor, p_value)

    # Bootstrap TOST: the larger of the two one-sided tail shares beyond +/-threshold.
    p_lower = (int(np.sum(diffs <= -threshold)) + 1) / (n_boot + 1)
    p_upper = (int(np.sum(diffs >= threshold)) + 1) / (n_boot + 1)
    tost_p: float | None = float(min(1.0, max(p_lower, p_upper)))

    verdict_res = inf.verdict(
        diff,
        ci_low,
        ci_high,
        threshold=threshold,
        p_value=p_value,
        tost_p=tost_p,
        ci_level=CI_LEVEL,
    )
    method = (
        f"Session-level bootstrap difference in {metric_name} "
        f"({n_boot:,} resamples, seed {seed}, floor {p_floor:.4g}); "
        f"{prev_sessions:,} vs {curr_sessions:,} sessions; ad spend is treated as fixed, not "
        "resampled; "
        + (
            f"no-meaningful-change threshold +/-${threshold:.2f} "
            f"({threshold_pct:g}% of the previous period's ${abs(prev_val):.2f})"
            if relative_threshold >= floor_usd
            else f"no-meaningful-change threshold +/-${threshold:.2f} "
            f"(the ${floor_usd:.2f} per session floor: {threshold_pct:g}% of the previous "
            f"period's ${abs(prev_val):.2f} is smaller)"
        )
    )
    return {
        "state": verdict_res.state,
        "estimate": verdict_res.estimate,
        "ci_low": verdict_res.ci_low,
        "ci_high": verdict_res.ci_high,
        "ci_level": CI_LEVEL,
        "relative_pct": rel_pct,
        "unit": "usd",
        "threshold": verdict_res.threshold,
        "p_value": float(min(max(p_value, 0.0), 1.0)),
        "tost_p": verdict_res.tost_p,
        "method": method,
        "basis": "mean",
    }


def group_orders_frame(
    orders_frame: pd.DataFrame, key_col: str
) -> dict[Any, EconomicsEntityOrders]:
    """Convert an orders DataFrame into a mapping of key -> EconomicsEntityOrders."""
    grouped: dict[Any, EconomicsEntityOrders] = {}
    if orders_frame.empty:
        return grouped
    for key, sub in orders_frame.groupby(key_col, sort=False):
        grouped[key] = EconomicsEntityOrders(
            gross_revenue=sub["gross_revenue"].to_numpy(dtype=float),
            net_margin=sub["net_margin"].to_numpy(dtype=float),
        )
    return grouped
