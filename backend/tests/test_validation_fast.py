"""The fast validation suite: every simulation check must land in its target band.

Runs the real service functions on simulated data with a known truth (a few hundred replicates per
check, on worker processes) and fails if a check leaves its band widened by 3 Monte Carlo errors.
The *full* run (`python -m app.validation.run --full`, thousands of replicates) is the verdict and
is committed in `docs/validation/results.json`. A guarantee that misses its band there is a finding
about a method owned by another lane: it is listed in `KNOWN_FAILING` and marked
`xfail(strict=True)`, so it is routed, not hidden. The fast run is too small to be sure of
noticing a fix, so re-run `--full` after changing a method.
"""

import json

import pytest

from app.validation.core import CheckResult, make_context, within_band
from app.validation.run import RESULTS_PATH, run_checks

COMMITTED = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
CHECK_IDS = [c["id"] for c in COMMITTED["checks"]]
#: Guarantees known to miss their band in the committed full run. Edit by hand, on purpose.
KNOWN_FAILING: dict[str, str] = {
    "welch-lognormal-fpr": "BCa mean difference rejects too often on skewed money data",
    "welch-lognormal-cov": "BCa interval misses a true zero too often on skewed money data",
    "welch-pareto-large-fpr": "BCa mean difference still rejects too often at n = 2,000",
    "welch-pareto-large-cov": "BCa interval still misses a true zero too often at n = 2,000",
    "welch-pareto-fpr": "BCa mean difference rejects too often on a Pareto tail",
    "welch-pareto-cov": "BCa interval undercovers on a Pareto tail (no true difference)",
    "welch-pareto-alt-cov": "BCa interval undercovers on a Pareto tail (true difference)",
    "cp-stl-trend-fa": "STL + CUSUM reports breaks on a steadily trending series",
    "did-null-ar1-fpr": "Difference-in-differences ignores week-to-week autocorrelation",
    "did-null-ar1-cov": "Difference-in-differences interval too narrow with autocorrelated weeks",
    "did-null-short-fpr": "Difference-in-differences is over-conservative with 3 + 3 weeks",
    "did-null-short-cov": "Difference-in-differences interval too wide with 3 + 3 weeks",
}
COPY = RESULTS_PATH.parents[2] / "frontend" / "src" / "methods" / "validation-results.json"
DESCRIBED_BY = ("module", "method", "scenario", "metric", "role")


@pytest.fixture(scope="module")
def fast_results() -> dict[str, CheckResult]:
    results, _ = run_checks(make_context("fast"))
    return {r.id: r for r in results}


def test_fast_suite_covers_exactly_the_committed_checks(fast_results):
    """results.json must be regenerated when a check is added, renamed or removed."""
    assert sorted(fast_results) == sorted(CHECK_IDS)


def test_known_failures_are_exactly_the_committed_ones():
    failing = {c["id"] for c in COMMITTED["checks"] if c["role"] == "guarantee" and not c["pass"]}
    assert failing == set(KNOWN_FAILING)


def test_committed_results_describe_the_checks_in_the_code(fast_results):
    """A changed target, role or description needs a new full run."""
    for committed in COMMITTED["checks"]:
        row = fast_results[committed["id"]]
        assert [committed[k] for k in DESCRIBED_BY] == [getattr(row, k) for k in DESCRIBED_BY]
        assert (committed["target_lo"], committed["target_hi"]) == pytest.approx(
            (row.target_lo, row.target_hi), abs=1e-6
        ), committed["id"]


def test_the_page_reads_a_copy_of_the_committed_results():
    assert json.loads(COPY.read_text(encoding="utf-8")) == COMMITTED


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
