"""Window-coherent What-changed brief builder (L-INSIGHTS; API.md Wave 6 pin 2b).

Pure function module (no FastAPI imports). Every finding returned by `build_what_changed` is
computed strictly over the resolved `comparison_window` (current vs. previous period, or a
changepoint whose date falls strictly inside `[current_from, current_to]`). Findings from another
window are never mixed in.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.schemas import (
    DollarImpact,
    EvidenceLevel,
    ExploreFamily,
    SqlTraceEntry,
    StatLabPreset,
    Verdict,
    WhatChangedFinding,
    WhatChangedResponse,
)
from app.services.comparison import ResolvedComparisonWindow
from app.services.hypothesis import bh_fdr
from app.services.insights_explore import fdr_adjusted_verdict

_EVIDENCE_RANK: dict[EvidenceLevel, int] = {
    "randomized": 0,
    "quasi_experimental": 1,
    "adjusted_association": 2,
    "descriptive": 3,
}


@dataclass
class WindowFindingCandidate:
    """One candidate change strictly scoped to the active comparison window."""

    id: str
    category: ExploreFamily
    title: str
    summary: str
    metric: str
    verdict: Verdict
    evidence_level: EvidenceLevel
    dollar_impact: DollarImpact | None
    effect_magnitude: float
    investigate: StatLabPreset
    sql: list[SqlTraceEntry]


_METRIC_LABELS: dict[str, str] = {
    "gross_revenue": "revenue",
    "net_margin": "net profit",
    "converted": "conversion rate",
    "aov": "AOV",
    "checkout_latency_ms": "checkout latency",
    "sessions": "sessions",
}


def _headline_for(
    window: ResolvedComparisonWindow,
    findings: list[WhatChangedFinding],
) -> str:
    """One plain sentence summarizing the window with associational verbs (LANGUAGE.md)."""
    if not findings:
        return f"No testable movements were found for {window.label}."

    clear = [
        f
        for f in findings
        if f.verdict.state == "clear_change" and (f.q_value is None or f.q_value < 0.05)
    ]
    if clear:
        top = clear[0]
        if len(clear) == 1:
            return f"In {window.label}, 1 clear movement stood out: {top.title}."
        return f"In {window.label}, {len(clear)} clear movements stood out, led by: {top.title}."

    parts: list[str] = []
    for item in findings[:3]:
        est = item.verdict.estimate
        unit = item.verdict.unit
        if est is None:
            continue
        sign = "−" if est < 0 else "+"
        mag = abs(est)
        if unit == "pct":
            val = f"{sign}{mag:.2f}%"
        elif unit == "pp":
            val = f"{sign}{mag:.2f} pp"
        elif unit == "usd":
            val = f"{sign}${mag:,.2f}"
        elif unit == "ms":
            val = f"{sign}{mag:.1f} ms"
        else:
            val = f"{sign}{mag:.3g}"
        state_lbl = (
            "no meaningful change"
            if item.verdict.state == "no_meaningful_change"
            else "inconclusive"
        )
        metric_label = _METRIC_LABELS.get(item.metric, item.metric)
        parts.append(f"{metric_label} ({val}, {state_lbl})")
    detail = "; ".join(parts)
    if detail:
        return f"No metric showed a clear change in {window.label}: {detail}."
    return f"No metric showed a clear change in {window.label}."


def build_what_changed(
    *,
    dataset: str,
    window: ResolvedComparisonWindow,
    candidates: list[WindowFindingCandidate],
    limit: int,
    top_sql: list[SqlTraceEntry],
    alpha: float = 0.05,
) -> WhatChangedResponse:
    """Apply BH-FDR across window candidates, rank by significance, dollar impact, and evidence."""
    p_indices: dict[int, int] = {}
    p_vec: list[float] = []
    for idx, cand in enumerate(candidates):
        p = cand.verdict.p_value
        if p is not None and math.isfinite(p):
            p_indices[idx] = len(p_vec)
            p_vec.append(float(p))

    q_vec: list[float | None] = bh_fdr(p_vec, q=alpha).q_values if p_vec else []

    n_tests = len(candidates)
    adjusted_verdicts: dict[str, Verdict] = {}
    scored: list[tuple[tuple[object, ...], WindowFindingCandidate, float | None]] = []
    for idx, cand in enumerate(candidates):
        q_val: float | None = None
        if idx in p_indices:
            raw_q = q_vec[p_indices[idx]]
            q_val = float(raw_q) if raw_q is not None else None
        is_fdr_sig = q_val is not None and q_val < alpha
        dollar_abs = (
            abs(cand.dollar_impact.per_month)
            if cand.dollar_impact is not None and math.isfinite(cand.dollar_impact.per_month)
            else 0.0
        )
        has_dollar = cand.dollar_impact is not None and math.isfinite(cand.dollar_impact.per_month)
        # Ranking: FDR-significant first, then |$/month|, then evidence level, then effect size.
        key = (
            not is_fdr_sig,
            0 if has_dollar else 1,
            -dollar_abs,
            _EVIDENCE_RANK.get(cand.evidence_level, 3),
            -cand.effect_magnitude,
            cand.id,
        )
        scored.append((key, cand, q_val))
        adjusted_verdicts[cand.id] = fdr_adjusted_verdict(
            cand.verdict, significant=is_fdr_sig, n_tests=n_tests
        )

    scored.sort(key=lambda item: item[0])
    chosen = scored[:limit]

    findings = [
        WhatChangedFinding(
            id=cand.id,
            rank=rank_idx,
            category=cand.category,
            title=cand.title,
            summary=cand.summary,
            metric=cand.metric,
            verdict=adjusted_verdicts[cand.id],
            evidence_level=cand.evidence_level,
            dollar_impact=cand.dollar_impact,
            q_value=q_val,
            investigate=cand.investigate,
            sql=cand.sql,
        )
        for rank_idx, (_, cand, q_val) in enumerate(chosen, start=1)
    ]

    return WhatChangedResponse(
        dataset=dataset,
        comparison_window=window.label,
        headline=_headline_for(window, findings),
        findings=findings,
        n_total_scanned=len(candidates),
        sql=top_sql,
    )
