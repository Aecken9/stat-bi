"""Shared plumbing of the simulation validation harness.

Every check simulates data with a known truth, runs a *production* service function on it, scores
the outcome (rejected? interval covers the truth? detected?) and reports an estimate with its
Monte Carlo standard error against a target band.

Seeding: replicate `r` of check `c` draws from
`numpy.random.default_rng(SeedSequence([SEED, crc32(c), r]))`, so a replicate is reproducible on
its own, results do not depend on loop order or worker count, and no two checks share a stream.
Service functions that take a `seed=` get `rep_seed(c, r)`, a 32-bit integer from the same sequence.
"""

from __future__ import annotations

import math
import subprocess
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np

from app.services import SEED

SCHEMA_VERSION = 1
Metric = Literal["fpr", "coverage", "power", "fdr", "detection"]
Role = Literal["guarantee", "contrast"]
Verdict = Literal["pass", "borderline", "fail"]
Mode = Literal["fast", "full"]

#: Pass margin in Monte Carlo standard errors added to each side of a target band. A fast run has
#: few replicates (large MC error), so it gets a wider margin and only catches large regressions
#: (about 10.5% false positives still passes at 250 replicates): the full run is the verdict.
TOLERANCE_Z: dict[str, float] = {"fast": 3.0, "full": 2.0}
#: Replicates per check of speed class "cheap" / "medium" / "slow" (a slow replicate: over 50 ms).
REPS: dict[str, dict[str, int]] = {
    "fast": {"cheap": 250, "medium": 120, "slow": 80},
    "full": {"cheap": 2000, "medium": 1000, "slow": 500},
}

FPR_BAND = (0.04, 0.06)  # docs/stats-audit.md section 7: 4-6% at alpha = 0.05
COVERAGE_BAND = (0.93, 0.97)  # 93-97% for a 95% interval
#: With no true effect, "the interval misses the truth" is the same event as a false positive, so
#: coverage there is held to the mirror image of the false-positive band.
NULL_COVERAGE_BAND = (0.94, 0.96)
REPO_ROOT = Path(__file__).resolve().parents[3]


def check_stream(check_id: str, rep: int) -> np.random.SeedSequence:
    return np.random.SeedSequence([SEED, zlib.crc32(check_id.encode()), rep])


def rep_rng(check_id: str, rep: int) -> np.random.Generator:
    """The generator for replicate `rep` of `check_id`."""
    return np.random.default_rng(check_stream(check_id, rep))


def rep_seed(check_id: str, rep: int) -> int:
    """A derived integer seed (for service functions that take `seed=`)."""
    return int(check_stream(check_id, rep).generate_state(1, dtype=np.uint32)[0])


def git_sha() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


#: Paths whose contents decide a result, relative to the repository root.
RESULT_SOURCES = ("backend/app", "backend/pyproject.toml", "backend/uv.lock")


def uncommitted_sources(root: Path = REPO_ROOT) -> list[str]:
    """`git status` lines for changed or untracked result sources; empty when all are committed.

    A published run records `git_sha()`, which only identifies the code that produced it when
    this is empty. Raises if git cannot be asked.
    """
    out = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all", "--", *RESULT_SOURCES],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return out.stdout.splitlines()


@dataclass
class CheckResult:
    """One row of results.json. `estimate` and the band are proportions in 0..1."""

    id: str
    module: str
    method: str
    scenario: str
    metric: Metric
    estimate: float
    mc_se: float
    target_lo: float
    target_hi: float
    passed: bool
    n_reps: int
    seed: int
    git_sha: str
    run_date: str
    role: Role = "guarantee"
    tolerance_z: float = 0.0
    note: str = ""
    # Power curves: checks of one `curve` share an x-axis (`effect`, in `effect_unit`).
    curve: str | None = None
    effect: float | None = None
    effect_unit: str | None = None
    detail: dict[str, float] = field(default_factory=dict)

    @property
    def verdict(self) -> Verdict:
        """`borderline`: a guarantee that passes only thanks to the simulation-error allowance."""
        if not self.passed:
            return "fail"
        outside = not self.target_lo <= self.estimate <= self.target_hi
        return "borderline" if outside and self.role == "guarantee" else "pass"

    def as_dict(self) -> dict[str, Any]:
        data = {k: v for k, v in self.__dict__.items() if k != "passed"}
        data["pass"] = self.passed
        data["verdict"] = self.verdict
        for key in ("estimate", "mc_se", "target_lo", "target_hi"):
            data[key] = round(float(data[key]), 6)
        data["detail"] = {k: round(float(v), 6) for k, v in self.detail.items()}
        return {k: v for k, v in data.items() if v is not None}


def binomial_se(successes: int, n: int) -> float:
    """sqrt(p(1-p)/n) at the Laplace-adjusted rate (k + 1)/(n + 2): never 0 at p = 0 or 1."""
    p = (successes + 1) / (n + 2)
    return math.sqrt(p * (1 - p) / n)


def within_band(estimate: float, se: float, lo: float, hi: float, z: float) -> bool:
    return lo - z * se <= estimate <= hi + z * se


@dataclass(frozen=True)
class Context:
    """Run settings handed to every check."""

    mode: Mode
    sha: str
    run_date: str

    def reps(self, speed: Literal["cheap", "medium", "slow"] = "cheap") -> int:
        return REPS[self.mode][speed]

    @property
    def z(self) -> float:
        return TOLERANCE_Z[self.mode]

    @property
    def n_boot(self) -> int:
        """Bootstrap draws per replicate (production uses 5,000; fewer keeps the suite fast)."""
        return 300 if self.mode == "fast" else 1000


def make_context(mode: Mode) -> Context:
    return Context(mode, git_sha(), datetime.now(UTC).strftime("%Y-%m-%d"))


def rate_result(
    ctx: Context,
    *,
    id: str,
    module: str,
    method: str,
    scenario: str,
    metric: Metric,
    outcomes: Sequence[bool] | np.ndarray,
    band: tuple[float, float],
    role: Role = "guarantee",
    note: str = "",
    curve: str | None = None,
    effect: float | None = None,
    effect_unit: str | None = None,
    detail: dict[str, float] | None = None,
) -> CheckResult:
    """Score a 0/1 outcome per replicate (a rejection, a covering interval, a detection)."""
    flags = np.asarray(outcomes, dtype=bool)
    n = int(flags.size)
    k = int(flags.sum())
    estimate = k / n
    se = binomial_se(k, n)
    return CheckResult(
        id=id,
        module=module,
        method=method,
        scenario=scenario,
        metric=metric,
        estimate=estimate,
        mc_se=se,
        target_lo=band[0],
        target_hi=band[1],
        passed=within_band(estimate, se, band[0], band[1], ctx.z),
        n_reps=n,
        seed=SEED,
        git_sha=ctx.sha,
        run_date=ctx.run_date,
        role=role,
        tolerance_z=ctx.z,
        note=note,
        curve=curve,
        effect=effect,
        effect_unit=effect_unit,
        detail=detail or {},
    )


def mean_result(
    ctx: Context,
    *,
    id: str,
    module: str,
    method: str,
    scenario: str,
    metric: Metric,
    values: Sequence[float] | np.ndarray,
    band: tuple[float, float],
    role: Role = "guarantee",
    note: str = "",
    detail: dict[str, float] | None = None,
) -> CheckResult:
    """Score a per-replicate fraction (a false discovery proportion, a coverage share)."""
    arr = np.asarray(values, dtype=float)
    n = int(arr.size)
    estimate = float(arr.mean())
    se = float(arr.std(ddof=1) / math.sqrt(n)) if n > 1 else 0.0
    return CheckResult(
        id=id,
        module=module,
        method=method,
        scenario=scenario,
        metric=metric,
        estimate=estimate,
        mc_se=se,
        target_lo=band[0],
        target_hi=band[1],
        passed=within_band(estimate, se, band[0], band[1], ctx.z),
        n_reps=n,
        seed=SEED,
        git_sha=ctx.sha,
        run_date=ctx.run_date,
        role=role,
        tolerance_z=ctx.z,
        note=note,
        detail=detail or {},
    )


def replicate_flags(
    check_id: str, n_reps: int, one_rep: Callable[[np.random.Generator, int], bool]
) -> np.ndarray:
    """Run `one_rep(rng, seed)` for each replicate; the outcomes in replicate order."""
    return np.array(
        [one_rep(rep_rng(check_id, r), rep_seed(check_id, r)) for r in range(n_reps)], dtype=bool
    )


def replicate_values(
    check_id: str, n_reps: int, one_rep: Callable[[np.random.Generator, int], float]
) -> np.ndarray:
    return np.array(
        [one_rep(rep_rng(check_id, r), rep_seed(check_id, r)) for r in range(n_reps)], dtype=float
    )


def covers(truth: float, low: float, high: float) -> bool:
    return bool(low <= truth <= high)


#: A check is a function `(Context) -> list[CheckResult]`.
CheckFn = Callable[[Context], list[CheckResult]]
