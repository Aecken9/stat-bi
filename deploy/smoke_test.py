"""Run the built image and check that the demo works: `python3 deploy/smoke_test.py <image>`.

Needs Docker and curl, and only the standard library. The image must be the demo one (built from
the assembled Space tree, so `STATLENS_DEMO=1`). Prints the image size and the cold-start time.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

NAME = "statlens-smoke"
BASE = "http://127.0.0.1:7860"
NOVACART = {"dataset": "novacart"}


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout


def request(path: str, body: dict | None = None) -> tuple[int, dict, bytes]:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if data else {}
    try:
        with urllib.request.urlopen(
            urllib.request.Request(BASE + path, data=data, headers=headers), timeout=180
        ) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def check(condition: bool, what: str) -> None:
    if not condition:
        raise AssertionError(what)
    print(f"ok  {what}")


def api(path: str, body: dict | None = None, status: int = 200) -> dict:
    got, _, raw = request(path, body)
    check(got == status, f"{path} answers {status} (got {got}: {raw[:300]!r})")
    return json.loads(raw)


def sql(query: str, status: int = 200) -> dict:
    return api("/api/sql/query", {"dataset": "novacart", "sql": query}, status)


def upload(path: Path) -> tuple[int, dict]:
    """curl waits for the server before sending a large body, so a 413 arrives intact."""
    out = subprocess.run(
        [
            "curl",
            "-sS",
            "-w",
            "\n%{http_code}",
            "-F",
            f"file=@{path}",
            f"{BASE}/api/datasets/upload",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    body, status = out.rsplit("\n", 1)
    return int(status), json.loads(body)


def wait_for_health(started: float, limit: float = 90) -> float:
    while time.monotonic() - started < limit:
        try:
            if request("/api/health")[0] == 200:
                return time.monotonic() - started
        except OSError:
            pass
        time.sleep(0.1)
    raise AssertionError(f"the container did not answer /api/health within {limit:g} s")


# Runs inside the container: DuckDB spills next to the (resolved) database file.
SPILL_FOLDER = """
import os, pathlib
database = pathlib.Path(os.environ['STATLENS_DATA_DIR'], 'novacart.duckdb').resolve()
folder = database.with_name(database.name + '.probe')
folder.mkdir()
folder.rmdir()
"""

# Runs inside the container: the SQL workers' uid and kernel limit.
WORKERS = """
import json, pathlib
found = []
for proc in pathlib.Path('/proc').glob('[0-9]*'):
    try:
        argv = (proc / 'cmdline').read_bytes().split(b'\\0')
        if b'-I' not in argv or not any(a.endswith(b'sql_worker.py') for a in argv):
            continue
        limits = (proc / 'limits').read_text()
        status = (proc / 'status').read_text()
    except OSError:
        continue
    data = next(l for l in limits.splitlines() if l.startswith('Max data size')).split()[3]
    uid = next(l for l in status.splitlines() if l.startswith('Uid:')).split()[1]
    found.append({'data_limit': data, 'uid': uid})
print(json.dumps(found))
"""


def run_checks(image: str, started: float) -> dict[str, float]:
    cold_start = wait_for_health(started)
    print(f"ok  healthy {cold_start:.2f} s after `docker run`")

    before = time.monotonic()
    kpis = api("/api/dashboard/kpis", {"filters": NOVACART, "lens": "statistical"})
    first_dashboard = time.monotonic() - before
    check(len(kpis["kpis"]) >= 4 and len(kpis["sql"]) > 0, "KPIs come with their SQL")
    api("/api/dashboard/blindspots", {"filters": NOVACART})

    status, headers, page = request("/")
    check(status == 200 and b'id="root"' in page, "/ returns the single-page app")
    asset = re.search(rb'src="(/assets/[^"]+\.js)"', page)
    check(asset is not None, "index.html links its bundle")
    status, headers, bundle = request(asset.group(1).decode())
    check(status == 200 and len(bundle) > 10_000, "the bundle is served")
    check("javascript" in headers["content-type"], "the bundle is served as JavaScript")
    check(b'id="root"' in request("/some/deep/link")[2], "a deep link falls back to the app")
    status, headers, _ = request("/api/nope")
    check(status == 404 and "json" in headers["content-type"], "unknown /api paths stay 404")

    check(docker("exec", NAME, "id", "-u").strip() == "1000", "the server runs as uid 1000")
    writable = subprocess.run(
        ["docker", "exec", NAME, "test", "-w", "/srv/statlens/seed/novacart.duckdb"]
    ).returncode
    check(writable != 0, "the NovaCart database in the image is not writable")
    docker("exec", NAME, "python", "-c", SPILL_FOLDER)
    print("ok  DuckDB can create its spill folder next to NovaCart")

    check(sql("SELECT COUNT(*) FROM fact_orders")["rows"][0][0] > 0, "a SQL worker answers")
    workers = json.loads(docker("exec", NAME, "python", "-c", WORKERS))
    check(len(workers) >= 1, "a `python -I` worker is running")
    check(
        all(w == {"data_limit": str(1024**3), "uid": "1000"} for w in workers),
        f"workers run as uid 1000 under a 1 GB RLIMIT_DATA ({workers})",
    )
    spill = sql("SELECT COUNT(*) FROM (SELECT DISTINCT range FROM range(200000000))", status=422)
    error = spill["error"]
    check(error["code"] == "sql_resource_limit", "a query over the cap is refused cleanly")
    check(sql("SELECT 7")["rows"] == [[7]], "and the workbench still answers")

    with tempfile.TemporaryDirectory() as folder:
        small = Path(folder, "small.csv")
        small.write_text("value,group\n" + "".join(f"{i},{'ab'[i % 2]}\n" for i in range(200)))
        status, body = upload(small)
        check(status == 200, f"a small CSV uploads ({status}: {body})")
        dataset = body["dataset_id"]
        api(f"/api/datasets/{dataset}/overview", {"lens": "statistical"})
        result = api("/api/sql/query", {"dataset": dataset, "sql": "SELECT COUNT(*) FROM small"})
        check(result["rows"] == [[200]], "a worker reads the uploaded table")
        big = Path(folder, "big.csv")
        big.write_text("value,group\n" + "12345678,abcdefg\n" * 360_000)  # about 6 MB
        status, body = upload(big)
        check(
            status == 413 and body["error"]["code"] == "upload_invalid",
            f"a CSV over 5 MB is refused ({status}: {body})",
        )
        check("5 MB" in body["error"]["message"], "and the message names the limit")

    check(request("/api/health")[0] == 200, "still healthy at the end")
    # `inspect` gives the compressed size on Docker's containerd store and the unpacked size on the
    # older store, so the layers (always unpacked) are added up as well.
    layers = docker("history", "--human=false", "--format", "{{.Size}}", image).split()
    return {
        "image_mb": sum(int(size) for size in layers) / 1e6,
        "inspect_mb": int(docker("image", "inspect", "--format", "{{.Size}}", image)) / 1e6,
        "cold_start_s": cold_start,
        "first_dashboard_s": first_dashboard,
    }


def main(image: str) -> None:
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    started = time.monotonic()
    # --cpus 2 matches the Space's CPU Basic hardware.
    docker("run", "-d", "--name", NAME, "--cpus", "2", "-p", "127.0.0.1:7860:7860", image)
    try:
        measured = run_checks(image, started)
    finally:
        logs = subprocess.run(["docker", "logs", NAME], capture_output=True, text=True)
        print("--- container log ---", logs.stdout, logs.stderr, sep="\n")
        subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    check("Traceback" not in logs.stdout + logs.stderr, "the container log has no traceback")
    summary = (
        f"Image size: {measured['image_mb']:.0f} MB unpacked "
        f"(`docker image inspect`: {measured['inspect_mb']:.0f} MB). "
        f"Cold start (docker run to /api/health): {measured['cold_start_s']:.2f} s. "
        f"First KPI request: {measured['first_dashboard_s']:.2f} s."
    )
    print(summary)
    print(f"::notice title=Demo image::{summary}")
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(summary + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
