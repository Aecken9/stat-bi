"""Run the image like Render's free instance and use every main endpoint.

    python3 deploy/small_host_test.py <image>

512 MB with no swap, a quarter of a CPU, and the environment from `render.yaml`. Fails on a wrong
status, on any out-of-memory kill, or if the container stops. Reports peak memory and the slowest
endpoint. Needs Docker and curl, and only the standard library.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import smoke_test
from smoke_test import check, docker, request

NAME = smoke_test.NAME
MEMORY_MB = 512
PORT = "10000"  # Render's default
NOVACART = {"dataset": "novacart"}
RETAIL_LENS = {"filters": NOVACART, "lens": "statistical"}
TIMINGS: dict[str, float] = {}

# The dashboard, insights and Stat Lab requests the UI sends (label, path, body; None is a GET).
CALLS: list[tuple[str, str, dict | None]] = [
    ("datasets", "/api/datasets", None),
    ("filter options", "/api/dashboard/filter-options?dataset=novacart", None),
    ("KPIs", "/api/dashboard/kpis", RETAIL_LENS),
    ("chart: trend", "/api/dashboard/chart/trend", RETAIL_LENS),
    ("chart: channel", "/api/dashboard/chart/channel", RETAIL_LENS),
    ("chart: campaigns", "/api/dashboard/chart/campaigns", RETAIL_LENS),
    ("chart: aov", "/api/dashboard/chart/aov", RETAIL_LENS),
    ("chart: revenue bridge", "/api/dashboard/chart/revenue_bridge", RETAIL_LENS),
    ("channel economics", "/api/dashboard/channel-economics", RETAIL_LENS),
    ("blindspots", "/api/dashboard/blindspots", {"filters": NOVACART}),
    ("insights: explore", "/api/insights/explore", {"filters": NOVACART}),
    ("insights: what changed", "/api/insights/what-changed", {"filters": NOVACART}),
    ("insights: root cause", "/api/insights/root-cause", {"filters": NOVACART}),
    ("insights: session budget", "/api/insights/session-budget", {"tests": []}),
    ("Stat Lab options", "/api/statlab/options/novacart", None),
    (
        "Stat Lab: hypothesis",
        "/api/statlab/hypothesis",
        {
            "filters": NOVACART,
            "metric": "gross_revenue",
            "group_by": "month",
            "groups": ["2026-10", "2026-11"],
            "threshold": 5,
            "continuous_method": "welch_bca",
            "cluster_by": "customer_id",
        },
    ),
    (
        "Stat Lab: regression (OLS)",
        "/api/statlab/regression",
        {
            "filters": NOVACART,
            "outcome": "net_margin",
            "predictors": ["promo"],
            "controls": ["tenure_days", "tier"],
            "family": "ols",
            "control_roles": {"tenure_days": "pre_treatment", "tier": "pre_treatment"},
            "outcome_basis": "per_order",
            "exclude_segment": "wholesale",
        },
    ),
    (
        "Stat Lab: time series",
        "/api/statlab/timeseries",
        {
            "filters": {"dataset": "novacart", "devices": ["mobile"]},
            "metric": "checkout_latency_ms",
            "freq": "D",
            "statistic": "p95",
        },
    ),
    (
        "Stat Lab: distribution",
        "/api/statlab/distribution",
        {
            "filters": NOVACART,
            "metric": "gross_revenue",
            "trim_pct": 0,
            "segment": "retail",
            "qq": "lognormal",
        },
    ),
    (
        "Stat Lab: event impact",
        "/api/statlab/event-impact",
        {
            "filters": NOVACART,
            "metric": "checkout_latency_ms",
            "event_date": "2026-08-12",
            "segment_by": "device",
            "treated": "mobile",
            "control": "desktop",
        },
    ),
    ("SQL schema", "/api/sql/schema/novacart", None),
    (
        "SQL query",
        "/api/sql/query",
        {
            "dataset": "novacart",
            "sql": "SELECT device, COUNT(*), AVG(checkout_latency_ms) FROM fact_sessions "
            "GROUP BY ALL ORDER BY ALL",
        },
    ),
]
# What the browser asks for at once when the dashboard opens with the statistical lens.
OPENING = [
    "datasets",
    "filter options",
    "KPIs",
    "chart: trend",
    "chart: channel",
    "chart: campaigns",
    "chart: aov",
    "chart: revenue bridge",
    "channel economics",
    "blindspots",
]


def render_env() -> dict[str, str]:
    """The environment variables of `render.yaml`, so that CI runs what Render will run."""
    text = (Path(__file__).resolve().parents[1] / "render.yaml").read_text(encoding="utf-8")
    found = re.findall(r"- key: (\w+).*\n\s+value: \"?([^\"\n]+)\"?", text)
    return {key: value.strip() for key, value in found}


def call(label: str, path: str, body: dict | None = None, status: int = 200) -> bytes:
    started = time.monotonic()
    got, _, raw = request(path, body)
    seconds = time.monotonic() - started
    TIMINGS[label] = max(seconds, TIMINGS.get(label, 0.0))
    check(got == status, f"{label}: {status} in {seconds:.2f} s (got {got}: {raw[:200]!r})")
    return raw


def upload(label: str, path: Path, status: int = 200) -> dict:
    started = time.monotonic()
    got, body = smoke_test.upload(path)
    seconds = time.monotonic() - started
    TIMINGS[label] = max(seconds, TIMINGS.get(label, 0.0))
    check(got == status, f"{label}: {status} in {seconds:.2f} s (got {got}: {str(body)[:200]})")
    return body


def write_csv(path: Path, rows: int, extra_columns: int = 0) -> Path:
    """Deterministic rows: a date, a group, a category and numbers."""
    names = ["day", "variant", "region", "value", "converted"]
    names += [f"metric_{i}" for i in range(extra_columns)]
    lines = [",".join(names)]
    for i in range(rows):
        row = [
            f"2026-{1 + i % 12:02d}-{1 + i % 28:02d}",
            "ab"[i % 2],
            ("north", "south", "east", "west")[i % 4],
            str((i * 7919) % 100_003),
            str(int((i * 13) % 17 < 5)),
        ]
        row += [str((i * (k + 3)) % 9973) for k in range(extra_columns)]
        lines.append(",".join(row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def cgroup(file: str) -> str:
    return docker("exec", NAME, "cat", f"/sys/fs/cgroup/{file}")


class MemorySampler(threading.Thread):
    """The largest memory use `docker stats --no-stream` reports while the checks run."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.peak_mb = 0.0
        self.stopped = threading.Event()

    def run(self) -> None:
        units = {"B": 1e-6, "KiB": 1.024e-3, "MiB": 1.048576, "GiB": 1073.741824}
        while not self.stopped.is_set():
            out = subprocess.run(
                ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", NAME],
                capture_output=True,
                text=True,
            ).stdout
            if match := re.match(r"\s*([\d.]+)([KMG]?i?B)", out):
                used = float(match.group(1)) * units[match.group(2)] / 1.048576  # MiB
                self.peak_mb = max(self.peak_mb, used)


def run_checks(folder: Path) -> None:
    started = time.monotonic()
    smoke_test.wait_for_health(started, limit=300)
    TIMINGS["(cold start to /api/health)"] = time.monotonic() - started
    got, headers, _ = request("/api/health")
    headers = {key.lower(): value for key, value in headers.items()}
    check(
        got == 200 and headers.get("x-statlens-max-upload-bytes") == str(2 * 1024 * 1024),
        "the small profile is on (2 MB uploads)",
    )

    page = call("UI: index.html", "/")
    bundle = re.search(rb'src="(/assets/[^"]+\.js)"', page).group(1).decode()
    call("UI: script bundle", bundle)

    # A visitor opening the dashboard on a cold instance, with Render's health check alongside.
    calls = {label: (path, body) for label, path, body in CALLS}
    health_times: list[float] = []
    with ThreadPoolExecutor(len(OPENING)) as pool:
        futures = [pool.submit(call, f"{name} (all at once)", *calls[name]) for name in OPENING]
        while not all(future.done() for future in futures):
            before = time.monotonic()
            check(request("/api/health")[0] == 200, "health answers while the dashboard loads")
            health_times.append(time.monotonic() - before)
            time.sleep(1)
        for future in futures:
            future.result()
    slowest_health = max(health_times, default=0.0)
    TIMINGS["(slowest health check under load)"] = slowest_health
    check(slowest_health < 5, f"health stays under Render's 5 s timeout ({slowest_health:.2f} s)")

    for label, path, body in CALLS:
        call(label, path, body)

    export = call(
        "SQL export", "/api/sql/export", {"dataset": "novacart", "sql": "SELECT * FROM fact_orders"}
    )
    check(export.count(b"\n") > 1000, "the CSV export holds the rows")
    big_query = "SELECT COUNT(*) FROM (SELECT DISTINCT range FROM range(200000000))"
    refused = call(
        "SQL over the memory cap", "/api/sql/query", {"dataset": "novacart", "sql": big_query}, 422
    )
    check(b"sql_resource_limit" in refused, "refused as sql_resource_limit")
    call("SQL after the refusal", "/api/sql/query", {"dataset": "novacart", "sql": "SELECT 1"})

    # Uploads: a file near the 2 MB cap, wide enough to cost memory, then past the limits.
    wide = write_csv(folder / "wide.csv", rows=9_000, extra_columns=40)
    check(1_500_000 < wide.stat().st_size < 2 * 1024 * 1024, f"wide.csv is {wide.stat().st_size} B")
    dataset = upload("upload (near 2 MB)", wide)["dataset_id"]
    call("upload overview", f"/api/datasets/{dataset}/overview", {"lens": "statistical"})
    call("upload: Stat Lab options", f"/api/statlab/options/{dataset}")
    filters = {"dataset": dataset}
    call(
        "upload: hypothesis",
        "/api/statlab/hypothesis",
        {"filters": filters, "metric": "value", "group_by": "variant", "groups": ["a", "b"]},
    )
    call(
        "upload: regression",
        "/api/statlab/regression",
        {
            "filters": filters,
            "outcome": "value",
            "predictors": ["metric_1"],
            "controls": ["region"],
            "family": "ols",
        },
    )
    call(
        "upload: distribution",
        "/api/statlab/distribution",
        {"filters": filters, "metric": "value", "trim_pct": 0},
    )
    call(
        "upload: SQL query",
        "/api/sql/query",
        {"dataset": dataset, "sql": "SELECT region, SUM(value) FROM wide GROUP BY ALL"},
    )
    long = write_csv(folder / "long.csv", rows=70_000)
    check(long.stat().st_size < 2 * 1024 * 1024, "long.csv is under the cap")
    long_id = upload("upload (70,000 rows)", long)["dataset_id"]
    call(
        "upload overview (70,000 rows)",
        f"/api/datasets/{long_id}/overview",
        {"lens": "statistical"},
    )
    over = write_csv(folder / "over.csv", rows=90_000)
    check(over.stat().st_size > 2 * 1024 * 1024, "over.csv is over the cap")
    upload("upload over 2 MB", over, status=413)
    for i in range(5):  # five more: the oldest two are evicted
        upload("upload (small)", write_csv(folder / f"small{i}.csv", rows=50 + i))
    listed = json.loads(call("datasets after eviction", "/api/datasets"))
    check(sum(d["source"] == "upload" for d in listed) == 5, "only 5 uploads are kept")

    for label, path, body in CALLS:  # again, warm and with everything loaded
        call(label, path, body)


def main(image: str) -> None:
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    env = {**render_env(), "PORT": PORT}
    check(env.get("STATLENS_PROFILE") == "small", f"render.yaml sets the small profile ({env})")
    options = [part for key, value in env.items() for part in ("-e", f"{key}={value}")]
    docker(
        "run",
        "-d",
        "--name",
        NAME,
        f"--memory={MEMORY_MB}m",
        f"--memory-swap={MEMORY_MB}m",  # no swap, so too much memory means a kill
        "--cpus=0.25",
        "-p",
        f"127.0.0.1:7860:{PORT}",
        *options,
        image,
    )
    sampler = MemorySampler()
    sampler.start()
    try:
        with tempfile.TemporaryDirectory() as folder:
            run_checks(Path(folder))
        events = dict(line.split() for line in cgroup("memory.events").splitlines())
        peak = int(cgroup("memory.peak")) / 2**20
    finally:
        sampler.stopped.set()
        state = json.loads(
            subprocess.run(
                ["docker", "inspect", "--format", "{{json .State}}", NAME],
                capture_output=True,
                text=True,
            ).stdout
            or "{}"
        )
        logs = subprocess.run(["docker", "logs", NAME], capture_output=True, text=True)
        print("--- container log ---", logs.stdout, logs.stderr, sep="\n")
        print("state:", state)
        for label, seconds in sorted(TIMINGS.items(), key=lambda item: -item[1]):
            print(f"{seconds:8.2f} s  {label}")
        subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    check(state.get("Running") is True, "the container is still running")
    check(state.get("OOMKilled") is False, "docker inspect: not OOMKilled")
    check(events["oom_kill"] == "0", "no process was killed for memory")
    check("Traceback" not in logs.stdout + logs.stderr, "the container log has no traceback")

    endpoints = {k: v for k, v in TIMINGS.items() if not k.startswith("(")}
    slowest = max(endpoints, key=endpoints.__getitem__)
    summary = (
        f"512 MB / 0.25 CPU: peak memory {sampler.peak_mb:.0f} MiB (docker stats), "
        f"{peak:.0f} MiB (cgroup, with file cache). "
        f"Slowest endpoint: {slowest}, {endpoints[slowest]:.1f} s. "
        f"Cold start {TIMINGS['(cold start to /api/health)']:.1f} s; "
        f"slowest health check under load {TIMINGS['(slowest health check under load)']:.1f} s."
    )
    print(summary)
    print(f"::notice title=Small host::{summary}")
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        table = "".join(
            f"| {label} | {seconds:.2f} |\n"
            for label, seconds in sorted(TIMINGS.items(), key=lambda item: -item[1])
        )
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{summary}\n\n| request | worst s |\n|---|---|\n{table}")


if __name__ == "__main__":
    main(sys.argv[1])
