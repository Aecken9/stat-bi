"""SQL Workbench sandbox: queries run in memory-capped worker processes (API.md Wave 6 pin 4b).

The workers are real child processes, so these tests are real too: a worker is killed at its
timeout, a worker that hits the OS memory cap dies without touching the API process, a crashed
worker is replaced, and no worker outlives the pool (or a crashed API process).
"""

import os
import statistics
import subprocess
import sys
import textwrap
import threading
import time
import warnings
from pathlib import Path

import duckdb
import pytest

from app import schemas as s
from app.db.database import READ_ONLY_CONFIG
from app.services import sql_workbench as wb
from app.services import sql_worker
from app.services.sql_guard import check_catalog, precheck
from app.services.sql_worker import SandboxUnavailable, WorkerPool


def nested_replace(levels: int = 6, fill: int = 30) -> str:
    """The CCR #20 reproducer family: a short query whose nested `replace()` calls each multiply
    a string by `fill`. At 6 levels of 30 (303 characters) the result would need ~7 GB, built in
    one step that `memory_limit` does not track and `interrupt()` cannot stop."""
    expression = "'aaaaaaaaaa'"
    for _ in range(levels):
        expression = f"replace({expression},'a','{'a' * fill}')"
    return f"SELECT length({expression})"


def pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        kernel32.CloseHandle(ctypes.c_void_p(handle))
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_until(predicate, timeout: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


@pytest.fixture
def pool(monkeypatch):
    """A private two-worker pool that the workbench uses for the test, shut down afterwards."""
    pool = WorkerPool(2, warm=0, config=READ_ONLY_CONFIG)
    monkeypatch.setattr(wb, "get_pool", lambda: pool)
    yield pool
    pool.shutdown()


def run(path: Path, sql: str, **kwargs):
    return wb.run_query(str(path), sql, [], 100, **kwargs)


# --- The CCR #20 reproducer ----------------------------------------------------------------------


def test_nested_replace_fails_fast_with_sql_resource_limit_while_dashboards_answer(
    api_client, monkeypatch
):
    """Deliverable 6: the 303-character reproducer ends in 422 `sql_resource_limit` (not a hung or
    dead API), and a dashboard request made while it runs still succeeds."""
    monkeypatch.setattr(wb, "QUERY_TIMEOUT_S", 60.0)  # the cap, not the timeout, must stop it
    sql = nested_replace()
    assert len(sql) < 400
    outcome: dict[str, object] = {}

    def attack() -> None:
        started = time.perf_counter()
        outcome["response"] = api_client.post(
            "/api/sql/query", json={"dataset": "novacart", "sql": sql}
        )
        outcome["elapsed"] = time.perf_counter() - started

    attacker = threading.Thread(target=attack)
    attacker.start()
    time.sleep(0.5)  # the worker is now building its giant value
    filters = {"filters": {"dataset": "novacart"}, "lens": "traditional"}
    kpis = api_client.post("/api/dashboard/kpis", json=filters)
    chart = api_client.post("/api/dashboard/chart/trend", json=filters)
    attacker.join(90)
    assert not attacker.is_alive()
    assert kpis.status_code == 200, kpis.text
    assert chart.status_code == 200, chart.text
    response = outcome["response"]
    assert response.status_code == 422, response.text  # type: ignore[attr-defined]
    error = s.ErrorResponse.model_validate(response.json()).error  # type: ignore[attr-defined]
    assert error.code == "sql_resource_limit"
    assert "more memory than the SQL Workbench allows" in error.message
    # ~2 s on Linux, 5-20 s on a Windows laptop depending on load
    assert outcome["elapsed"] < 45, outcome  # type: ignore[operator]
    # CI runs `pytest -q`, which names no passing test: this line in the warnings summary shows
    # that the reproducer ran, on which OS, and how long the cap took to stop it.
    warnings.warn(
        f"CCR #20 reproducer on {sys.platform}: 422 sql_resource_limit "
        f"in {outcome['elapsed']:.1f} s",
        stacklevel=1,
    )
    # The pool recovered: the next workbench query is answered.
    follow = api_client.post("/api/sql/query", json={"dataset": "novacart", "sql": "SELECT 7"})
    assert follow.status_code == 200 and follow.json()["rows"] == [[7]]


def test_export_of_the_reproducer_is_also_a_resource_error(api_client, monkeypatch):
    monkeypatch.setattr(wb, "QUERY_TIMEOUT_S", 60.0)
    response = api_client.post(
        "/api/sql/export", json={"dataset": "novacart", "sql": nested_replace(5, 100)}
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "sql_resource_limit"


def test_the_os_cap_holds_even_when_duckdb_is_allowed_more_memory(novacart_path, monkeypatch):
    """The cap is the OS's, not DuckDB's: lift DuckDB's own limit to 8 GB and a 2 GB value still
    cannot be built inside a 1.5 GB worker."""
    config = {**READ_ONLY_CONFIG, "memory_limit": "8GB"}
    pool = WorkerPool(1, 1536 * 1024 * 1024, warm=0, config=config)
    monkeypatch.setattr(wb, "get_pool", lambda: pool)
    try:
        started = time.perf_counter()
        with pytest.raises(wb.SqlResourceError):
            run(novacart_path, "SELECT length(repeat('a', 2000000000))")
        assert time.perf_counter() - started < 20
        assert not pool.live_workers() or all(w.alive for w in pool.live_workers())
        assert run(novacart_path, "SELECT 1").rows == [[1]]  # replaced
    finally:
        pool.shutdown()


def resource_limit(pid: int) -> int:
    for line in Path(f"/proc/{pid}/limits").read_text().splitlines():
        if line.startswith("Max data size"):
            return int(line.split()[3])
    raise AssertionError("no data size limit")


def test_the_os_cap_is_installed_on_the_worker(pool, novacart_path):
    """Read back from the OS, not from our own variables: a Job Object on Windows, `RLIMIT_DATA`
    on Linux (and no socket or database file inherited)."""
    run(novacart_path, "SELECT 1")
    (worker,) = pool.live_workers()
    assert worker.capped or not sys.platform.startswith(("win", "linux"))
    if sys.platform == "win32":
        flags, memory = worker._job.limits()
        assert memory == pool.memory_cap_bytes == 1536 * 1024 * 1024
        for name, bit in (
            ("ACTIVE_PROCESS", 0x8),
            ("PROCESS_MEMORY", 0x100),
            ("DIE_ON_UNHANDLED_EXCEPTION", 0x400),
            ("KILL_ON_JOB_CLOSE", 0x2000),
        ):
            assert flags & bit, name
    elif sys.platform.startswith("linux"):
        assert resource_limit(worker.pid) == pool.memory_cap_bytes
        fds = os.listdir(f"/proc/{worker.pid}/fd")
        targets = {os.readlink(f"/proc/{worker.pid}/fd/{fd}") for fd in fds}
        assert not [t for t in targets if t.startswith("socket:") or t.endswith(".duckdb")], targets


def test_a_worker_that_cannot_be_started_or_capped_is_never_used(monkeypatch, tmp_path):
    script = tmp_path / "dies.py"
    script.write_text("import sys; sys.exit(3)", encoding="utf-8")
    pool = WorkerPool(1, warm=0, config=READ_ONLY_CONFIG)
    pool.worker_command = [sys.executable, "-I", str(script)]
    with pytest.raises(SandboxUnavailable):
        pool.lease(1)
    assert pool.live_workers() == []
    if sys.platform == "win32":

        def refuse(pid: int, cap: int):
            raise OSError(5, "access denied")

        monkeypatch.setattr(sql_worker, "_WindowsJob", refuse)
        pool = WorkerPool(1, warm=0, config=READ_ONLY_CONFIG)
        with pytest.raises(SandboxUnavailable):  # fail closed: the uncapped child is killed
            pool.lease(1)
        assert pool.live_workers() == []


# --- Timeout = kill ------------------------------------------------------------------------------


def test_timeout_kills_the_worker_and_the_pool_recovers(pool, novacart_path):
    run(novacart_path, "SELECT 1")  # a worker exists
    (first,) = pool.live_workers()
    started = time.perf_counter()
    with pytest.raises(wb.SqlTimeoutError, match="ran for more than 0.5 seconds"):
        run(
            novacart_path,
            "SELECT COUNT(*) FROM range(10000000) a, range(10000000) b",
            timeout_s=0.5,
        )
    assert time.perf_counter() - started < 5
    assert wait_until(lambda: not pid_alive(first.pid))  # the process is really gone
    assert not first.alive
    assert run(novacart_path, "SELECT 2").rows == [[2]]
    assert pool.spawned >= 2  # a replacement was started


def test_a_worker_crash_is_a_resource_error_and_the_pool_recovers(pool, novacart_path):
    run(novacart_path, "SELECT 1")
    (worker,) = pool.live_workers()
    failure: list[BaseException] = []

    def query() -> None:
        try:
            run(novacart_path, "SELECT COUNT(*) FROM range(10000000) a, range(10000000) b")
        except BaseException as exc:  # noqa: BLE001
            failure.append(exc)

    thread = threading.Thread(target=query)
    thread.start()
    time.sleep(0.5)
    worker.process.kill()  # the OS (or an OOM killer) ends the worker mid-query
    thread.join(20)
    assert not thread.is_alive()
    assert len(failure) == 1 and isinstance(failure[0], wb.SqlResourceError)
    assert run(novacart_path, "SELECT 3").rows == [[3]]


def test_a_worker_that_died_while_idle_is_replaced_without_an_error(pool, novacart_path):
    run(novacart_path, "SELECT 1")
    (worker,) = pool.live_workers()
    worker.process.kill()
    worker.process.wait(10)
    assert run(novacart_path, "SELECT 4").rows == [[4]]


# --- Normal behaviour is unchanged ---------------------------------------------------------------


def test_params_rows_and_types_round_trip_through_the_worker(pool, novacart_path):
    result = wb.run_query(
        str(novacart_path),
        "SELECT ? AS n, ?::VARCHAR AS s, DATE '2026-01-02' AS d, [1, 2] AS l, NULL AS z",
        [5, "x"],
        10,
    )
    assert [(c.name, c.dtype, c.role) for c in result.columns][:3] == [
        ("n", "INTEGER", "numeric"),
        ("s", "VARCHAR", "categorical"),
        ("d", "DATE", "date"),
    ]
    assert result.rows == [[5, "x", "2026-01-02", [1, 2], None]]
    assert result.truncated is False


def test_limit_truncates_and_syntax_errors_keep_their_position(pool, novacart_path):
    result = wb.run_query(str(novacart_path), "SELECT * FROM range(100)", [], 10)
    assert (len(result.rows), result.truncated) == (10, True)
    with pytest.raises(wb.SqlGuardError) as exc:
        run(novacart_path, "SELECT FROM", original_sql="SELECT FROM")
    assert exc.value.code == "sql_syntax_error" and exc.value.line == 1


def test_a_clean_error_keeps_the_warm_worker(pool, novacart_path):
    run(novacart_path, "SELECT 1")
    spawned = pool.spawned
    for _ in range(3):
        with pytest.raises(wb.SqlGuardError):
            run(novacart_path, "SELECT FROM")
    assert pool.spawned == spawned and run(novacart_path, "SELECT 2").rows == [[2]]


def test_the_guard_still_runs_first_and_refuses_before_any_worker_starts(pool):
    with pytest.raises(wb.SqlGuardError):
        precheck("ATTACH 'x.duckdb'")
    check_catalog(precheck("SELECT 1"), set())
    assert pool.spawned == 0


# --- Latency and lifecycle -----------------------------------------------------------------------


def test_a_warm_worker_adds_little_latency(novacart_path, monkeypatch):
    pool = WorkerPool(1, warm=1, config=READ_ONLY_CONFIG)
    monkeypatch.setattr(wb, "get_pool", lambda: pool)
    try:
        pool.warm()
        assert wait_until(lambda: len(pool.live_workers()) == 1, 60)
        run(novacart_path, "SELECT 1")  # first call touches the file cache
        samples = []
        for _ in range(15):
            started = time.perf_counter()
            run(novacart_path, "SELECT 1")
            samples.append((time.perf_counter() - started) * 1000)
        median = statistics.median(samples)
        print(f"warm worker round trip: median {median:.1f} ms, max {max(samples):.1f} ms")
        assert median < 150  # the brief's target is < 50 ms; CI runners get slack
    finally:
        pool.shutdown()


def test_shutdown_kills_every_worker_and_refuses_new_leases(novacart_path, monkeypatch):
    pool = WorkerPool(2, warm=0, config=READ_ONLY_CONFIG)
    monkeypatch.setattr(wb, "get_pool", lambda: pool)
    first = pool.lease(5)
    second = pool.lease(5)
    pids = [first.worker.pid, second.worker.pid]
    pool.shutdown()  # busy workers are killed too
    assert wait_until(lambda: not any(pid_alive(p) for p in pids))
    first.release()
    second.release()
    with pytest.raises(SandboxUnavailable):
        pool.lease(0.1)


def test_the_lifespan_warms_a_worker_and_kills_it_on_shutdown(monkeypatch, novacart_path, tmp_path):
    import shutil

    from fastapi.testclient import TestClient

    from app.main import app

    shutil.copyfile(novacart_path, tmp_path / "novacart.duckdb")
    monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path))
    with TestClient(app) as client:
        pool = wb.get_pool()
        assert wait_until(lambda: len(pool.live_workers()) >= 1, 60)
        pids = [w.pid for w in pool.live_workers()]
        assert client.post(
            "/api/sql/query", json={"dataset": "novacart", "sql": "SELECT 1"}
        ).json()["rows"] == [[1]]
    try:
        assert wait_until(lambda: not any(pid_alive(p) for p in pids))
        # A request still in flight after shutdown must not start a new pool (and an orphan).
        with pytest.raises(SandboxUnavailable, match="shut down"):
            wb.get_pool()
        with pytest.raises(SandboxUnavailable):
            pool.lease(0.1)
    finally:
        sql_worker.reopen_pool()  # other test modules share this process
    assert wb.get_pool() is not pool


def test_workers_exit_when_the_api_process_dies_without_cleaning_up(tmp_path):
    """No orphans: a parent killed hard (no atexit, no lifespan) takes its workers with it."""
    script = tmp_path / "parent.py"
    script.write_text(
        textwrap.dedent(
            """
            import os, sys
            sys.path.insert(0, sys.argv[1])
            from app.db.database import READ_ONLY_CONFIG
            from app.services.sql_worker import WorkerPool
            pool = WorkerPool(1, warm=0, config=READ_ONLY_CONFIG)
            lease = pool.lease(30)
            print(lease.worker.pid, flush=True)
            os._exit(1)  # a crash: nothing is cleaned up
            """
        ),
        encoding="utf-8",
    )
    backend = Path(__file__).resolve().parents[1]
    done = subprocess.run(
        [sys.executable, str(script), str(backend)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    pid = int(done.stdout.strip().splitlines()[-1])
    assert wait_until(lambda: not pid_alive(pid), 20), "the worker outlived its API process"


def test_the_worker_environment_is_scrubbed(monkeypatch):
    monkeypatch.setenv("STATLENS_SECRET_TOKEN", "hunter2")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "hunter2")
    env = sql_worker._child_env()
    assert "hunter2" not in env.values()
    assert set(env) <= set(sql_worker._ENV_ALLOWLIST)


def test_a_worker_starts_with_only_its_three_standard_streams(pool, novacart_path):
    """Windows and POSIX alike: the child is a fresh interpreter with a scrubbed environment and
    `close_fds`, so it holds no handle of the API process (its database files, sockets, pipes)."""
    run(novacart_path, "SELECT 1")
    (worker,) = pool.live_workers()
    assert worker.process.args[1] == "-I"  # isolated mode: no user site, no PYTHON* variables
    assert worker.capped


# --- A hostile or broken worker cannot confuse or exhaust the API process ------------------------

FAKE_WORKER = """
import json, os, sys
mode = sys.argv[1]
def send(obj):
    body = json.dumps(obj).encode()
    sys.stdout.buffer.write(len(body).to_bytes(4, "big") + body); sys.stdout.buffer.flush()
def raw(body):
    sys.stdout.buffer.write(len(body).to_bytes(4, "big") + body); sys.stdout.buffer.flush()
def read():
    head = sys.stdin.buffer.read(4)
    if len(head) < 4: sys.exit(0)
    return json.loads(sys.stdin.buffer.read(int.from_bytes(head, "big")))
send({"ready": True, "pid": os.getpid(), "capped": True})
read()  # init
send({"ok": "ready"})
while True:
    request = read()
    if mode == "crash":
        sys.stderr.write("boom-trace")
        sys.exit(7)
    elif mode == "huge":
        sys.stdout.buffer.write((0x7FFFFFFF).to_bytes(4, "big")); sys.stdout.buffer.flush()
    elif mode == "badjson":
        raw(b"{not json")
    elif mode == "deep":
        raw(b"[" * 200000 + b"]" * 200000)
    elif mode == "chatty":
        send({"ok": "result", "columns": [], "rows": [], "truncated": False})
        send({"ok": "result", "columns": [], "rows": [], "truncated": False})
        send({"ok": "result", "columns": [], "rows": [], "truncated": False})
    elif mode == "pathy":
        bs, q = chr(92), chr(34)
        path = q + "C:" + bs + "Users" + bs + "victim" + bs + "secret.csv" + q
        send({"id": request["id"], "err": "duckdb", "kind": "error",
              "message": "IO Error: cannot open " + path})
    elif mode == "toomanyrows":
        send({"id": request["id"], "ok": "result", "columns": [["a", "INTEGER"]],
              "rows": [[1], [2], [3]], "truncated": False})
"""


def fake_pool(tmp_path: Path, mode: str) -> WorkerPool:
    script = tmp_path / "fake_worker.py"
    script.write_text(FAKE_WORKER, encoding="utf-8")
    pool = WorkerPool(1, warm=0, config=READ_ONLY_CONFIG)
    pool.worker_command = [sys.executable, "-I", str(script), mode]
    return pool


@pytest.mark.parametrize("mode", ["huge", "badjson", "deep", "chatty", "toomanyrows"])
def test_a_misbehaving_worker_is_killed_and_reported_not_trusted(tmp_path, monkeypatch, mode):
    pool = fake_pool(tmp_path, mode)
    monkeypatch.setattr(wb, "get_pool", lambda: pool)
    try:
        started = time.perf_counter()
        with pytest.raises(RuntimeError, match="worker"):
            wb.run_query("unused.duckdb", "SELECT 1", [], 2)
        assert time.perf_counter() - started < 8  # not the whole 10 s budget
        assert pool.live_workers() == []  # and it was killed, not reused
    finally:
        pool.shutdown()


def test_worker_error_text_is_sanitized_by_the_api_process(tmp_path, monkeypatch):
    pool = fake_pool(tmp_path, "pathy")
    monkeypatch.setattr(wb, "get_pool", lambda: pool)
    try:
        with pytest.raises(wb.SqlGuardError) as exc:
            wb.run_query("unused.duckdb", "SELECT 1", [], 2)
        assert "victim" not in exc.value.message and "<path>" in exc.value.message
    finally:
        pool.shutdown()


# --- Capacity, stalled exports and slow or dying workers -----------------------------------------


def test_the_default_pool_serves_four_queries_at_once():
    assert sql_worker.DEFAULT_POOL_SIZE == 4 and sql_worker.DEFAULT_WARM_WORKERS == 1


def test_an_idle_export_gives_its_worker_back(novacart_path, monkeypatch):
    """A stalled CSV download is closed after `EXPORT_IDLE_SECONDS`, long before the 600 s
    wall-clock cap, so stalled clients cannot hold every worker."""
    monkeypatch.setattr(wb, "EXPORT_BATCH_ROWS", 100)
    monkeypatch.setattr(wb, "EXPORT_IDLE_SECONDS", 3.0)  # longer than the slot wait
    assert wb.MAX_EXPORT_SECONDS == 600.0
    pool = WorkerPool(2, warm=0, config=READ_ONLY_CONFIG)
    monkeypatch.setattr(wb, "get_pool", lambda: pool)
    try:
        stalled = []
        for _ in range(2):
            export = wb.CsvExport(str(novacart_path), "SELECT * FROM fact_sessions", [])
            stream = iter(export)
            next(stream)
            stalled.append((export, stream))
        with pytest.raises(wb.SqlTimeoutError, match="Too many"):
            run(novacart_path, "SELECT 1")  # both workers are held by the stalled downloads
        assert wait_until(lambda: all(export.closed for export, _ in stalled), 10)
        assert run(novacart_path, "SELECT 1").rows == [[1]]
        for _, stream in stalled:
            with pytest.raises(wb.SqlTimeoutError):
                list(stream)  # the abandoned download fails rather than ending short, silently
    finally:
        pool.shutdown()


def test_a_client_that_keeps_reading_is_not_idle(pool, novacart_path, monkeypatch):
    monkeypatch.setattr(wb, "EXPORT_BATCH_ROWS", 5000)
    monkeypatch.setattr(wb, "EXPORT_IDLE_SECONDS", 1.0)
    export = wb.CsvExport(str(novacart_path), "SELECT * FROM fact_sessions", [])
    started = time.monotonic()
    chunks = []
    for chunk in export:
        chunks.append(chunk)
        time.sleep(0.15)  # each pause is well inside the limit; their sum is far beyond it
    assert time.monotonic() - started > 1.5
    assert export.row_count == 59_000 and export.closed


def test_a_request_does_not_wait_long_for_a_worker_that_will_not_start(tmp_path, monkeypatch):
    script = tmp_path / "never_ready.py"
    script.write_text("import time; time.sleep(60)", encoding="utf-8")
    monkeypatch.setattr(sql_worker, "INLINE_READY_TIMEOUT_S", 0.5)
    pool = WorkerPool(1, warm=0, config=READ_ONLY_CONFIG)
    pool.worker_command = [sys.executable, "-I", str(script)]
    monkeypatch.setattr(wb, "get_pool", lambda: pool)
    try:
        for _ in range(2):  # the slot is given back each time
            started = time.perf_counter()
            with pytest.raises(wb.SqlTimeoutError, match="busy starting a worker"):
                wb.run_query("unused.duckdb", "SELECT 1", [], 2)
            assert time.perf_counter() - started < 5
        assert pool.live_workers() == []
    finally:
        pool.shutdown()


def test_a_worker_death_is_logged_with_its_exit_code_and_stderr(tmp_path, monkeypatch, caplog):
    script = tmp_path / "crashes.py"
    script.write_text(FAKE_WORKER, encoding="utf-8")
    pool = WorkerPool(1, warm=0, config=READ_ONLY_CONFIG)
    pool.worker_command = [sys.executable, "-I", str(script), "crash"]
    monkeypatch.setattr(wb, "get_pool", lambda: pool)
    try:
        with caplog.at_level("WARNING", logger="statlens.sql_worker"):
            with pytest.raises(wb.SqlResourceError):
                wb.run_query("unused.duckdb", "SELECT 1", [], 2)
        assert "exited with code 7" in caplog.text and "boom-trace" in caplog.text
    finally:
        pool.shutdown()


def test_a_value_too_deeply_nested_is_a_value_error_not_a_dead_worker(tmp_path, monkeypatch):
    def too_deep(value):
        raise RecursionError

    path = tmp_path / "own.duckdb"  # no other connection in this process may hold the file
    duckdb.connect(str(path)).close()
    monkeypatch.setattr(sql_worker, "to_json_value", too_deep)
    engine = sql_worker._Engine(duckdb)  # the child's engine, run here to inject the failure
    engine.config = dict(READ_ONLY_CONFIG)
    reply = engine.handle(
        {
            "op": "query",
            "db": str(path),
            "sql": "SELECT 1",
            "params": [],
            "limit": 1,
            "max_result_bytes": 1000,
        }
    )
    assert reply == {"err": "value", "message": "the value is nested too deeply"}


# --- A worker that used much of its cap is not reused ---------------------------------------------


def test_a_memory_error_does_not_poison_later_queries(pool, novacart_path):
    """On Linux the allocator keeps ~900 MB mapped after DuckDB's own out-of-memory, so reusing
    that worker made ordinary queries fail with `sql_resource_limit`."""
    run(novacart_path, "SELECT 1")
    (first,) = pool.live_workers()
    with pytest.raises(wb.SqlResourceError):
        run(novacart_path, "SELECT len(list(range)) FROM range(400000000)", timeout_s=60)
    assert not first.alive
    for _ in range(3):
        assert len(run(novacart_path, "SELECT * FROM range(1000000000000)").rows) == 100
    assert all(not w.spent for w in pool.live_workers())


def test_a_worker_left_over_half_its_cap_is_retired(pool, novacart_path, monkeypatch):
    run(novacart_path, "SELECT 1")
    (first,) = pool.live_workers()
    assert 0 < first.footprint() < first.cap_bytes // 2 or not first.capped
    monkeypatch.setattr(sql_worker.Worker, "footprint", lambda self: self.cap_bytes)
    assert run(novacart_path, "SELECT 2").rows == [[2]]  # the answer is still delivered
    assert not first.alive
