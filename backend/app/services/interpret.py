"""Builders for the dual-audience `Interpretation` card, shared by every engine."""

import math
from collections.abc import Iterable, Mapping

from app.schemas import Assumption, ExecutiveSummary, Interpretation, StatDetails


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


def format_number(value: float | None) -> str:
    """Compact number for prose: thousands separators, about three significant digits."""
    if value is None or not math.isfinite(value):
        return "n/a"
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


def build_interpretation(
    *,
    headline: str,
    takeaway: str,
    action: str,
    test: str,
    statistics: Mapping[str, float | None],
    assumptions: Iterable[Assumption] = (),
    notes: str = "",
) -> Interpretation:
    """Assemble an `Interpretation`.

    Statistics that are missing or non-finite are left out, so the payload is always valid JSON.
    """
    finite = {
        name: float(value)
        for name, value in statistics.items()
        if value is not None and math.isfinite(value)
    }
    return Interpretation(
        executive=ExecutiveSummary(headline=headline, takeaway=takeaway, action=action),
        details=StatDetails(
            test=test, statistics=finite, assumptions=list(assumptions), notes=notes
        ),
    )
