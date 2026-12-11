"""The validation harness's own plumbing: seeding, Monte Carlo error, bands, output schema."""

import json
import math
import subprocess

import numpy as np
import pytest

from app.services import SEED
from app.validation import core, run
from app.validation.core import (
    COVERAGE_BAND,
    FPR_BAND,
    NULL_COVERAGE_BAND,
    REPS,
    TOLERANCE_Z,
    Context,
    binomial_se,
    covers,
    make_context,
    mean_result,
    rate_result,
    rep_rng,
    rep_seed,
    within_band,
)
from app.validation.run import RESULTS_PATH, build_document

CTX = Context(mode="fast", sha="abc1234", run_date="2026-12-09")
ROW = dict(id="x", module="m", method="meth", scenario="s")


def test_replicate_streams_are_reproducible_and_distinct():
    a, b = rep_rng("check-a", 3).random(5), rep_rng("check-a", 3).random(5)
    assert np.array_equal(a, b)
    # another replicate, another check: a different stream
    assert not np.array_equal(a, rep_rng("check-a", 4).random(5))
    assert not np.array_equal(a, rep_rng("check-b", 3).random(5))
    assert rep_seed("check-a", 3) == rep_seed("check-a", 3)
    assert rep_seed("check-a", 3) != rep_seed("check-a", 4)
    assert 0 <= rep_seed("check-a", 3) < 2**32


def test_replicate_stream_is_the_documented_seed_sequence():
    import zlib

    expected = np.random.default_rng(np.random.SeedSequence([SEED, zlib.crc32(b"abc"), 7]))
    assert rep_rng("abc", 7).random() == expected.random()
    assert SEED == 20261203


@pytest.mark.parametrize(("k", "n"), [(5, 100), (50, 1000), (0, 200), (200, 200)])
def test_binomial_se_is_shrunk_plug_in(k, n):
    p = (k + 1) / (n + 2)
    assert binomial_se(k, n) == pytest.approx(math.sqrt(p * (1 - p) / n))
    assert binomial_se(k, n) > 0  # never claims certainty at 0 or n successes


def test_binomial_se_matches_a_simulation():
    """The reported SE is the real spread of a rate estimated from n replicates."""
    rng = np.random.default_rng(1)
    n, p = 400, 0.05
    estimates = rng.binomial(n, p, 20_000) / n
    assert binomial_se(round(n * p), n) == pytest.approx(estimates.std(), rel=0.05)


def test_band_is_widened_by_z_standard_errors():
    assert within_band(0.062, 0.01, 0.04, 0.06, z=0) is False
    assert within_band(0.062, 0.01, 0.04, 0.06, z=3)
    assert within_band(0.08, 0.01, 0.04, 0.06, z=1) is False
    assert within_band(0.08, 0.01, 0.04, 0.06, z=3)


def test_rate_result_fields_and_pass():
    flags = np.array([True] * 20 + [False] * 380)  # 5% of 400
    row = rate_result(CTX, metric="fpr", outcomes=flags, band=FPR_BAND, **ROW)
    assert row.estimate == 0.05
    assert row.mc_se == pytest.approx(binomial_se(20, 400))
    assert row.passed and row.n_reps == 400 and row.seed == SEED
    assert (row.git_sha, row.run_date, row.tolerance_z) == ("abc1234", "2026-12-09", 3.0)
    bad = rate_result(
        CTX,
        metric="coverage",
        outcomes=np.array([True] * 100 + [False] * 300),
        band=COVERAGE_BAND,
        **ROW,
    )
    assert not bad.passed  # 25% coverage is nowhere near 93-97%


def test_mean_result_uses_the_standard_error_of_the_mean():
    values = np.array([0.0, 0.1, 0.0, 0.2, 0.0, 0.1, 0.05, 0.0])
    row = mean_result(CTX, metric="fdr", values=values, band=(0.0, 0.05), **ROW)
    assert row.estimate == pytest.approx(values.mean())
    assert row.mc_se == pytest.approx(values.std(ddof=1) / math.sqrt(values.size))


def test_covers_is_inclusive():
    assert covers(1.0, 1.0, 2.0) and covers(2.0, 1.0, 2.0) and not covers(2.01, 1.0, 2.0)


def test_modes_trade_replicates_for_tolerance():
    for speed in ("cheap", "medium", "slow"):
        assert REPS["full"][speed] > REPS["fast"][speed]
    assert REPS["full"]["cheap"] >= 2000  # the brief's full-run floor
    assert TOLERANCE_Z["fast"] > TOLERANCE_Z["full"]


def test_result_row_schema_is_the_documented_one():
    flags = np.array([True] * 20 + [False] * 380)
    row = rate_result(CTX, metric="fpr", outcomes=flags, band=FPR_BAND, **ROW).as_dict()
    for key in ("module", "method", "scenario", "metric", "estimate", "mc_se", "target_lo",
                "target_hi", "pass", "n_reps", "seed", "git_sha", "run_date"):  # fmt: skip
        assert key in row
    assert row["pass"] is True and "passed" not in row
    json.dumps(row)  # serializable


@pytest.mark.parametrize(
    ("rejections", "verdict"), [(100, "pass"), (121, "borderline"), (160, "fail")]
)
def test_verdict_separates_borderline_from_inside_and_outside(rejections, verdict):
    flags = np.arange(2000) < rejections  # 5.0%, 6.05% and 8.0% against 4-6%
    ctx = make_context("full")
    row = rate_result(ctx, metric="fpr", outcomes=flags, band=FPR_BAND, **ROW)
    assert row.verdict == verdict and row.as_dict()["verdict"] == verdict
    assert row.passed is (verdict != "fail")


def test_null_coverage_band_mirrors_the_false_positive_band():
    assert NULL_COVERAGE_BAND == pytest.approx((1 - FPR_BAND[1], 1 - FPR_BAND[0]))


def test_committed_verdicts_follow_from_the_committed_numbers():
    document = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    for c in document["checks"]:
        lo, hi, estimate = c["target_lo"], c["target_hi"], c["estimate"]
        passed = within_band(estimate, c["mc_se"], lo, hi, c["tolerance_z"])
        edge = passed and c["role"] == "guarantee" and not lo <= estimate <= hi
        assert c["pass"] is passed, c["id"]
        assert c["verdict"] == ("borderline" if edge else "pass" if passed else "fail"), c["id"]
    assert document["summary"]["guarantees_borderline"] == sum(
        c["verdict"] == "borderline" for c in document["checks"]
    )


def test_committed_results_document_has_the_documented_shape():
    document = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    assert document["schema_version"] == 1 and document["mode"] == "full"
    assert document["base_seed"] == SEED
    summary = document["summary"]
    assert summary["checks"] == len(document["checks"])
    guarantees = [c for c in document["checks"] if c["role"] == "guarantee"]
    assert summary["guarantees"] == len(guarantees)
    assert summary["guarantees_passed"] == sum(c["pass"] for c in guarantees)
    for check in document["checks"]:
        assert check["metric"] in {"fpr", "coverage", "power", "fdr", "detection"}
        assert 0 <= check["target_lo"] <= check["target_hi"] <= 1
        assert 0 <= check["estimate"] <= 1 and check["mc_se"] >= 0
        assert check["n_reps"] >= 100 and check["seed"] == SEED
    # the full run really has at least the brief's 2,000 replicates where it is cheap
    assert max(c["n_reps"] for c in document["checks"]) >= 2000


def test_build_document_counts_guarantees_and_contrasts():
    flags = np.array([True] * 20 + [False] * 380)
    rows = [
        rate_result(CTX, metric="fpr", outcomes=flags, band=FPR_BAND, **ROW),
        rate_result(CTX, metric="fpr", outcomes=flags, band=(0.5, 1.0), role="contrast", **ROW),
    ]
    summary = build_document("fast", CTX, rows, 1.0)["summary"]
    assert summary == {"checks": 2, "guarantees": 1, "guarantees_passed": 1,
                       "guarantees_borderline": 0,
                       "contrasts": 1, "contrasts_passed": 0}  # fmt: skip


def test_a_published_run_refuses_uncommitted_code(tmp_path, monkeypatch, capsys):
    """The recorded git sha must describe the code that ran."""
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    source = tmp_path / "backend" / "app" / "x.py"
    source.parent.mkdir(parents=True)
    source.write_text("A = 1\n")
    subprocess.run([*git, "init", "-q"], cwd=tmp_path, check=True)
    assert core.uncommitted_sources(tmp_path) == ["?? backend/app/x.py"]
    subprocess.run([*git, "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run([*git, "commit", "-qm", "x"], cwd=tmp_path, check=True)
    assert core.uncommitted_sources(tmp_path) == []
    source.write_text("A = 2\n")
    assert core.uncommitted_sources(tmp_path) == [" M backend/app/x.py"]

    monkeypatch.setattr(run, "uncommitted_sources", lambda: [" M backend/app/x.py"])
    monkeypatch.setattr(run, "run_checks", lambda *a, **k: pytest.fail("must not run"))
    assert run.main(["--full"]) == 2
    assert "commit first" in capsys.readouterr().out
