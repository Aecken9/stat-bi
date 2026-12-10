"""Command line for the validation harness.

    python -m app.validation.run --fast                 # CI: a few hundred replicates, < ~3 min
    python -m app.validation.run --full                 # >= 2,000 replicates; writes results.json
    python -m app.validation.run --fast --only welch simpson     # check functions by name prefix

`--full` writes `docs/validation/results.json` and copies it to
`frontend/src/methods/validation-results.json` (the Methods page reads that copy).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from app.services import SEED
from app.validation.core import (
    COVERAGE_BAND,
    FPR_BAND,
    NULL_COVERAGE_BAND,
    REPO_ROOT,
    REPS,
    SCHEMA_VERSION,
    TOLERANCE_Z,
    CheckFn,
    CheckResult,
    Context,
    Mode,
    git_sha,
    make_context,
    uncommitted_sources,
)

RESULTS_PATH = REPO_ROOT / "docs" / "validation" / "results.json"
FRONTEND_COPY = REPO_ROOT / "frontend" / "src" / "methods" / "validation-results.json"


def all_checks() -> list[CheckFn]:
    # Imported here so `--help` stays instant and a missing optional dependency fails loudly.
    from app.validation import (
        detector_checks,
        forecast_checks,
        hypothesis_checks,
        model_checks,
    )

    return [
        *hypothesis_checks.CHECKS,
        *detector_checks.CHECKS,
        *model_checks.CHECKS,
        *forecast_checks.CHECKS,
    ]


def _run_one(index: int, ctx: Context) -> tuple[int, list[CheckResult], float]:
    """Run check function number `index` (a module-level function, so workers can import it)."""
    started = time.perf_counter()
    rows = all_checks()[index](ctx)
    return index, rows, time.perf_counter() - started


def default_jobs() -> int:
    """Worker processes: VALIDATION_JOBS, else up to 4 (replicates never share state)."""
    return max(1, int(os.environ.get("VALIDATION_JOBS", min(4, os.cpu_count() or 1))))


def run_checks(
    ctx: Context,
    only: list[str] | None = None,
    verbose: bool = False,
    jobs: int | None = None,
) -> tuple[list[CheckResult], dict[str, float]]:
    """Run the check functions; returns the rows (in a fixed order) and seconds per function.

    Each replicate seeds its own generator from (check id, replicate index), so the rows are the
    same whether the functions run one after another or on several worker processes.
    """
    checks = all_checks()
    wanted = [
        i
        for i, fn in enumerate(checks)
        if not only or any(fn.__name__.removeprefix("check_").startswith(p) for p in only)
    ]
    workers = min(jobs if jobs is not None else default_jobs(), max(len(wanted), 1))
    done: dict[int, tuple[list[CheckResult], float]] = {}

    def report(index: int, rows: list[CheckResult], seconds: float) -> None:
        done[index] = (rows, seconds)
        if verbose:
            print(f"  {checks[index].__name__:<34}{seconds:7.1f} s  {len(rows)} rows", flush=True)

    if workers == 1:
        for i in wanted:
            report(*_run_one(i, ctx))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(_run_one, i, ctx) for i in wanted]
            for future in as_completed(futures):
                report(*future.result())
    results = [row for i in wanted for row in done[i][0]]
    timings = {checks[i].__name__: done[i][1] for i in wanted}
    return results, timings


def build_document(
    mode: Mode, ctx: Context, results: list[CheckResult], seconds: float
) -> dict[str, Any]:
    guarantees = [r for r in results if r.role == "guarantee"]
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "run_date": ctx.run_date,
        "git_sha": ctx.sha,
        "base_seed": SEED,
        "seed_scheme": "replicate r of check c uses SeedSequence([20261203, crc32(c), r])",
        "tolerance_z": TOLERANCE_Z[mode],
        "replicates": REPS[mode],
        "bands": {
            "fpr": list(FPR_BAND),
            "coverage": list(COVERAGE_BAND),
            "null_coverage": list(NULL_COVERAGE_BAND),
        },
        "runtime_seconds": round(seconds, 1),
        "summary": {
            "checks": len(results),
            "guarantees": len(guarantees),
            "guarantees_passed": sum(r.passed for r in guarantees),  # borderline included
            "guarantees_borderline": sum(r.verdict == "borderline" for r in guarantees),
            "contrasts": len(results) - len(guarantees),
            "contrasts_passed": sum(r.passed for r in results if r.role == "contrast"),
        },
        "checks": [r.as_dict() for r in results],
    }


def format_table(results: list[CheckResult]) -> str:
    lines = [
        f"{'ok':<5}{'id':<34}{'metric':<10}{'estimate':>9}{'+/-SE':>8}{'  band':>14}{'  reps':>6}",
    ]
    for r in results:
        mark = {"pass": "PASS", "borderline": "EDGE", "fail": "FAIL"}[r.verdict]
        band = f"{r.target_lo:.3f}-{r.target_hi:.3f}"
        lines.append(
            f"{mark:<5}{r.id:<34}{r.metric:<10}{r.estimate:9.3f}{r.mc_se:8.3f}{band:>14}"
            f"{r.n_reps:6d}"
        )
    return "\n".join(lines)


def write_results(document: dict[str, Any]) -> None:
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=2) + "\n"
    RESULTS_PATH.write_text(text, encoding="utf-8", newline="\n")
    FRONTEND_COPY.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(RESULTS_PATH, FRONTEND_COPY)


def _committed_failures() -> set[str]:
    """Guarantee ids the committed full run reports as outside their band."""
    try:
        document = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {
        c["id"]
        for c in document.get("checks", [])
        if not c.get("pass", True) and c.get("role") == "guarantee"
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fast", action="store_true", help="CI run: few hundred replicates")
    group.add_argument("--full", action="store_true", help="publication run (writes results.json)")
    parser.add_argument(
        "--only", nargs="*", help="run check functions whose name starts with these"
    )
    parser.add_argument("--json", type=Path, help="also write the result document to this path")
    parser.add_argument("--jobs", type=int, help="worker processes (default: up to 4)")
    args = parser.parse_args(argv)

    mode: Mode = "full" if args.full else "fast"
    publish = mode == "full" and not args.only
    if publish and (dirty := uncommitted_sources()):
        print("commit first: results.json records the git sha of the code that produced it.")
        print("\n".join(dirty))
        return 2
    known_failing = _committed_failures()
    ctx = make_context(mode)
    print(f"validation run: mode={mode}, tolerance={TOLERANCE_Z[mode]} MC SE, sha={ctx.sha[:10]}")
    started = time.perf_counter()
    results, timings = run_checks(ctx, args.only, verbose=True, jobs=args.jobs)
    seconds = time.perf_counter() - started
    print(format_table(results))
    document = build_document(mode, ctx, results, seconds)
    print(f"{document['summary']}  runtime {seconds:.0f} s")
    if args.json:
        args.json.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    if publish:
        if uncommitted_sources() or git_sha() != ctx.sha:
            print("not written: the code changed during the run")
            return 2
        write_results(document)
        print(f"wrote {RESULTS_PATH} and {FRONTEND_COPY}")
    failed = [r.id for r in results if not r.passed]
    if failed:
        print("outside band: " + ", ".join(failed))
    # A method the committed full run already reports as missing its band is a finding, not a
    # harness error (its pytest case is a strict xfail), so only a new miss fails the command.
    return 1 if [i for i in failed if i not in known_failing] else 0


if __name__ == "__main__":
    sys.exit(main())
