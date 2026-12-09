"""The fast validation suite: every simulation check must land in its target band.

Runs the real service functions on simulated data with a known truth (a few hundred replicates per
check, on worker processes) and fails if a check leaves its band widened by 3 Monte Carlo errors.
The *full* run (`python -m app.validation.run --full`, thousands of replicates) is the verdict and
is committed in `docs/validation/results.json`. A check that fails its band there is a finding
about a method owned by another lane: it is listed here as `xfail(strict=True)` (generated from
the committed results) so it is routed, not hidden, and flips to a hard failure the day it is fixed.
"""

import json

import pytest

from app.validation.core import CheckResult, make_context, within_band
from app.validation.run import RESULTS_PATH, run_checks

COMMITTED = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
CHECK_IDS = [c["id"] for c in COMMITTED["checks"]]
#: Guarantees that miss their band in the committed full run -> the reason shown by xfail.
KNOWN_FAILING: dict[str, str] = {
    c["id"]: (
        f"full run ({c['n_reps']} replicates): {c['metric']} {100 * c['estimate']:.1f}% "
        f"+/- {100 * c['mc_se']:.1f} vs target "
        f"{100 * c['target_lo']:.1f}-{100 * c['target_hi']:.1f}%"
        f" -- {c['module']}: {c['scenario']}"
    )
    for c in COMMITTED["checks"]
    if c["role"] == "guarantee" and not c["pass"]
}


@pytest.fixture(scope="module")
def fast_results() -> dict[str, CheckResult]:
    results, _ = run_checks(make_context("fast"))
    return {r.id: r for r in results}


def test_fast_suite_covers_exactly_the_committed_checks(fast_results):
    """results.json must be regenerated when a check is added, renamed or removed."""
    assert sorted(fast_results) == sorted(CHECK_IDS)


@pytest.mark.parametrize(
    "check_id",
    [
        pytest.param(
            cid,
            marks=pytest.mark.xfail(strict=True, reason=KNOWN_FAILING[cid])
            if cid in KNOWN_FAILING
            else [],
        )
        for cid in CHECK_IDS
    ],
)
def test_check_is_within_its_band(fast_results, check_id):
    row = fast_results[check_id]
    # A known failure is asserted against the raw band, so a lucky fast run cannot hide it.
    z = 0.0 if check_id in KNOWN_FAILING else row.tolerance_z
    assert within_band(row.estimate, row.mc_se, row.target_lo, row.target_hi, z), (
        f"{row.module} / {row.method}: {row.scenario}: {row.metric} = {row.estimate:.3f} "
        f"+/- {row.mc_se:.3f} outside {row.target_lo:.3f}-{row.target_hi:.3f}"
    )


def test_results_do_not_depend_on_the_number_of_workers(fast_results):
    """A replicate draws from its own seed, so one process gives the same rows as several."""
    from app.validation.detector_checks import check_simpson

    serial = check_simpson(make_context("fast"))
    for row in serial:
        pooled = fast_results[row.id]
        assert (row.estimate, row.mc_se, row.n_reps) == (
            pooled.estimate,
            pooled.mc_se,
            pooled.n_reps,
        )
