"""Builders for the dual-audience `Interpretation` card, shared by every engine."""

import math
from collections.abc import Iterable, Mapping
from typing import Literal

from app.schemas import Assumption, EvidenceLevel, ExecutiveSummary, Interpretation, StatDetails


def assumption(name: str, passed: bool, note: str) -> Assumption:
    """One assumption check for the Statistical Details tab."""
    return Assumption(name=name, passed=bool(passed), note=note)


def format_p(p_value: float | None) -> str:
    """Render a p-value for prose: `p < 0.001`, `p = 0.031`, `p = 0.31` or `p not defined`."""
    if p_value is None or not math.isfinite(p_value):
        return "p not defined"
    if p_value < 0.001:
        return "p < 0.001"
    if p_value < 0.095:
        return f"p = {p_value:.3f}"
    return f"p = {p_value:.2f}"


Unit = Literal["usd", "ms", "pct"]


def format_number(value: float | None, unit: Unit | None = None) -> str:
    """Compact number for prose: thousands separators, about three significant digits.

    A `unit` is written with the number; dollars keep their cents below 100.
    """
    if value is None or not math.isfinite(value):
        return "n/a"
    if unit == "usd":
        sign, magnitude = "-" if value < 0 else "", abs(value)
        small = magnitude < 100 and (magnitude >= 0.01 or magnitude == 0)
        return f"{sign}${f'{magnitude:.2f}' if small else format_number(magnitude)}"
    if unit == "ms":
        return f"{format_number(value)} ms"
    if unit == "pct":
        return f"{format_number(value)}%"
    magnitude = abs(value)
    if magnitude >= 1000:
        return f"{value:,.0f}"
    if magnitude >= 100:
        return f"{value:.0f}"
    if magnitude >= 10:
        return f"{value:.1f}"
    if magnitude >= 0.01 or magnitude == 0:
        return f"{value:.2f}"
    return f"{value:.2g}"


def format_change(value: float | None, unit: Unit | None = None) -> str:
    """A difference between two values: percentages differ by points."""
    if unit == "pct":
        return f"{format_number(value)} points"
    return format_number(value, unit)


def build_interpretation(
    *,
    headline: str,
    takeaway: str,
    action: str,
    test: str,
    statistics: Mapping[str, float | None],
    assumptions: Iterable[Assumption] = (),
    notes: str = "",
    evidence_level: EvidenceLevel | None = None,
) -> Interpretation:
    """Assemble an `Interpretation`.

    Statistics that are missing or non-finite are left out, so the payload is always valid JSON.
    """
    finite = {
        name: float(value)
        for name, value in statistics.items()
        if value is not None and math.isfinite(value)
    }
    extra: dict[str, EvidenceLevel] = {}
    if evidence_level is not None:
        extra["evidence_level"] = evidence_level
    return Interpretation(
        executive=ExecutiveSummary(headline=headline, takeaway=takeaway, action=action),
        details=StatDetails(
            test=test, statistics=finite, assumptions=list(assumptions), notes=notes
        ),
        **extra,
    )
