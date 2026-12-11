"""Sandboxed worker processes for the SQL Workbench (API.md Wave 6 pin 4b, W7 sandbox).

One file, two programs:

- **Child** (`python -I sql_worker.py --cap-bytes N`, `_worker_main`): a tiny stdlib + DuckDB
  program that opens one dataset read-only per request, runs the already-validated SQL, and
  answers over its stdin/stdout with length-prefixed JSON frames (no pickle: a compromised
  worker cannot make the API process execute anything by sending bytes). It imports nothing
  from `app`, so it never loads pandas, FastAPI or any other application code, and it starts in
  a fraction of a second.
- **Parent** (`WorkerPool`, `Worker`, `Lease`): spawns children, applies the OS memory cap, enforces
  deadlines by killing the child, and replaces dead workers.

Memory cap, per worker (default 1.5 GB, above DuckDB's own 1 GB `memory_limit`):

- Windows: the parent puts the child (by the pid the child reports, so the venv launcher shim is
  not mistaken for it) into a Job Object with `JOB_OBJECT_LIMIT_PROCESS_MEMORY`,
  `JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 1` (no grandchildren), `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`
  (the child dies with the API process, even if that crashes) and
  `JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION`. Nothing is sent to the child before the job
  holds it.
- Linux: the child calls `resource.setrlimit(RLIMIT_DATA)` on itself before it reports ready (not
  `RLIMIT_AS`: DuckDB reserves far more address space than it uses; see `_apply_posix_cap`).
  Other POSIX systems (macOS) do not enforce a heap limit: there the child reports
  `capped = False`, the pool logs a warning and the timeout kill is the only hard stop.

The child inherits no handles but its three standard streams, receives a scrubbed environment and
exits by itself when its stdin closes (the API process is gone). This module imports only the
standard library at module level, so the child can run it as a plain script.
"""

from __future__ import annotations

import atexit
import csv
import io
import json
import logging
import math
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from decimal import Decimal
from pathlib import Path
from typing import Any

LOG = logging.getLogger("statlens.sql_worker")

DEFAULT_MEMORY_CAP_MB = 1536  # 1.5 GB, above DuckDB's own 1 GB memory_limit
DEFAULT_POOL_SIZE = 4  # concurrent workbench queries (the W6 in-process limit)
DEFAULT_WARM_WORKERS = 1
# The public demo (`STATLENS_DEMO=1`) shares one small machine: fewer, smaller workers.
DEMO_MEMORY_CAP_MB = 1024
DEMO_POOL_SIZE = 2
# The small profile (`STATLENS_PROFILE=small`) fits the whole app in 512 MB on a fraction of a CPU:
# one worker, none started ahead, and time for a slow start.
SMALL_MEMORY_CAP_MB = 200
SMALL_MIN_MEMORY_CAP_MB = 128
SMALL_POOL_SIZE = 1
SMALL_INLINE_READY_TIMEOUT_S = 45.0
READY_TIMEOUT_S = 60.0  # background warm-up: a first start on a busy Windows machine can be slow
# A request that has to start its own worker waits at most this long: it holds a server thread.
INLINE_READY_TIMEOUT_S = 10.0
STDERR_TAIL_BYTES = 4096  # kept per worker, logged if it dies on its own
MAX_FRAME_BYTES = 64 * 1024 * 1024  # the most the API process will read in one frame
FRAME_SOFT_LIMIT = 48 * 1024 * 1024  # the worker trims a result to fit under this, real bytes
# Environment the child may see: enough for Python and DuckDB to start, nothing else (no secrets).
_ENV_ALLOWLIST = (
    "PATH",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "LD_LIBRARY_PATH",
)

# Defaults for the batch sizes below; the parent passes the live values with every request.
MAX_BATCH_CELLS = 20_000


# --- Values (shared by the child, which serializes, and the API, which re-exports them) --------


def to_json_value(value: Any) -> Any:
    """A DuckDB cell as plain JSON (API.md Wave 6 pin 4a)."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Decimal):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, datetime | date | dt_time):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, bytes | bytearray | memoryview):
        raw = bytes(value)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return "\\x" + raw.hex()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, list | tuple):
        return [to_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): to_json_value(item) for key, item in value.items()}
    return str(value)


def to_csv_value(value: Any) -> str:
    """A DuckDB cell as CSV text: NULL is empty, numbers keep full precision."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | Decimal | str):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return repr(value)
    if isinstance(value, list | tuple | dict):
        return json.dumps(to_json_value(value), ensure_ascii=False)
    return str(to_json_value(value))


def approx_size(value: Any) -> int:
    if isinstance(value, str):
        return len(value) + 2
    if isinstance(value, list):
        return 2 + sum(approx_size(item) + 1 for item in value)
    if isinstance(value, dict):
        return 2 + sum(len(key) + 4 + approx_size(item) for key, item in value.items())
    return 8


def batch_rows(n_columns: int, cap: int) -> int:
    """Rows per fetch, so a wide result never lands in memory all at once."""
    return max(1, min(cap, MAX_BATCH_CELLS // max(n_columns, 1)))


def format_csv(rows: Sequence[Any], header: Sequence[str] | None = None) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    if header is not None:
        writer.writerow(header)
    writer.writerows([to_csv_value(v) for v in row] for row in rows)
    return buffer.getvalue()


# --- Frames: 4-byte big-endian length + UTF-8 JSON ----------------------------------------------


def _read_exact(stream: Any, n: int) -> bytes | None:
    """Exactly `n` bytes, or None when the stream ended first."""
    chunks: list[bytes] = []
    remaining = n
    while remaining:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _encode(message: Mapping[str, Any]) -> bytes:
    body = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode("utf-8", "replace")
    return len(body).to_bytes(4, "big") + body


def _write_all(stream: Any, data: bytes) -> None:
    """Write every byte; a raw pipe write may be short after a signal."""
    view = memoryview(data)
    while view:
        written = stream.write(view)
        if written is None:
            continue
        view = view[written:]


# =================================================================================================
# Child process
# =================================================================================================


def _apply_posix_cap(cap_bytes: int) -> bool:
    """Limit this process's heap. False where the OS cannot enforce it (anything but Linux).

    `RLIMIT_DATA` (heap and private writable mappings, enforced since Linux 4.7) rather than
    `RLIMIT_AS`: DuckDB reserves address space far beyond what it uses, so even a 4 GB
    `RLIMIT_AS` made `SELECT 1` fail with an out-of-memory error. Under `RLIMIT_DATA` a failed
    allocation surfaces as DuckDB's `OutOfMemoryException` (or kills the worker), which the
    workbench reports as `sql_resource_limit`.
    """
    try:
        import resource
    except ImportError:  # Windows: the parent's Job Object does this
        return True
    enforced = sys.platform.startswith("linux")
    try:
        hard = resource.getrlimit(resource.RLIMIT_DATA)[1]
        cap = cap_bytes if hard == resource.RLIM_INFINITY else min(cap_bytes, hard)
        resource.setrlimit(resource.RLIMIT_DATA, (cap, cap))
    except (ValueError, OSError):
        if enforced:
            raise
        return False
    try:  # no core dumps of a worker that held user data
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ValueError, OSError):
        pass
    return enforced


def _prefer_as_oom_victim() -> None:
    """Linux: if the machine runs out of memory, the kernel should kill a query, not the API."""
    try:
        with open("/proc/self/oom_score_adj", "w", encoding="ascii") as handle:
            handle.write("1000")
    except OSError:  # no /proc here
        pass


class _Engine:
    """Runs requests on a DuckDB read-only connection; one open export at most."""

    def __init__(self, duckdb_module: Any) -> None:
        self.duckdb = duckdb_module
        self.config: dict[str, Any] = {}
        self.export: dict[str, Any] | None = None
        self.request_id: Any = None  # echoed in the reply, so the parent can match them up

    def connect(self, path: str) -> Any:
        return self.duckdb.connect(path, read_only=True, config=self.config)

    def close_export(self) -> None:
        state, self.export = self.export, None
        if state is not None:
            try:
                state["conn"].close()
            except Exception:  # noqa: BLE001 - nothing useful to do with a failed close
                pass

    def handle(self, msg: dict[str, Any]) -> dict[str, Any] | bytes:
        duckdb = self.duckdb
        try:
            op = msg.get("op")
            if op == "init":
                self.config = dict(msg["config"])
                return {"ok": "ready"}
            if op == "ping":
                return {"ok": "pong"}
            if op == "query":
                return self._query(msg)
            if op == "export_open":
                return self._export_open(msg)
            if op == "export_next":
                return self._export_next()
            if op == "export_close":
                self.close_export()
                return {"ok": "closed"}
            return {"err": "internal", "message": "unknown request"}
        except MemoryError:
            self.close_export()
            return {"err": "memory_fatal"}
        except RecursionError:  # a value nested too deeply to turn into JSON or CSV
            self.close_export()
            return {"err": "value", "message": "the value is nested too deeply"}
        except duckdb.OutOfMemoryException:
            self.close_export()
            return {"err": "memory"}
        except (duckdb.IOException, duckdb.PermissionException) as exc:
            self.close_export()
            return {"err": "duckdb", "kind": "io", "message": str(exc)}
        except duckdb.Error as exc:
            self.close_export()
            return {"err": "duckdb", "kind": "error", "message": str(exc)}
        except (ValueError, OverflowError) as exc:  # a value Python cannot hold, e.g. year 10000
            self.close_export()
            return {"err": "value", "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 - reported by class name only, never by message
            self.close_export()
            return {"err": "internal", "message": type(exc).__name__}

    def _query(self, msg: dict[str, Any]) -> dict[str, Any] | bytes:
        limit = int(msg["limit"])
        max_bytes = int(msg["max_result_bytes"])
        conn = self.connect(msg["db"])
        try:
            conn.execute(msg["sql"], list(msg["params"]))
            columns = [[str(d[0]), str(d[1])] for d in (conn.description or [])]
            rows: list[list[Any]] = []
            size = 0
            truncated = False
            batch = batch_rows(len(columns), limit + 1)
            while len(rows) <= limit:
                fetched = conn.fetchmany(min(batch, limit + 1 - len(rows)))
                for raw in fetched:
                    row = [to_json_value(v) for v in raw]
                    size += approx_size(row)
                    if size > max_bytes and rows:
                        truncated = True
                        break
                    rows.append(row)
                if truncated or len(fetched) < batch:
                    break
            if len(rows) > limit:
                rows = rows[:limit]
                truncated = True
            reply = {
                "id": self.request_id,
                "ok": "result",
                "columns": columns,
                "rows": rows,
                "truncated": truncated,
            }
            data = _encode(reply)
            # The limit above counts characters; trim to the real encoded size so the API
            # process is never handed a frame it refuses to read.
            while len(data) > FRAME_SOFT_LIMIT and rows:
                rows = rows[: len(rows) // 2]
                reply.update(rows=rows, truncated=True)
                data = _encode(reply)
            if len(data) > FRAME_SOFT_LIMIT:
                return {"err": "memory"}
            return data
        finally:
            conn.close()

    def _export_open(self, msg: dict[str, Any]) -> dict[str, Any]:
        self.close_export()
        conn = self.connect(msg["db"])
        try:
            conn.execute(msg["sql"], list(msg["params"]))
            columns = [[str(d[0]), str(d[1])] for d in (conn.description or [])]
        except BaseException:
            conn.close()
            raise
        self.export = {
            "conn": conn,
            "columns": columns,
            "max_rows": int(msg["max_rows"]),
            "batch": batch_rows(len(columns), int(msg["batch_rows"])),
            "row_count": 0,
            "first": True,
        }
        return {"ok": "opened", "columns": columns}

    def _export_next(self) -> dict[str, Any]:
        state = self.export
        if state is None:
            return {"err": "internal", "message": "no open export"}
        max_rows, row_count = state["max_rows"], state["row_count"]
        want = min(state["batch"], max_rows + 1 - row_count)
        rows = state["conn"].fetchmany(want) if want > 0 else []
        done = truncated = False
        if row_count + len(rows) > max_rows:
            rows = rows[: max_rows - row_count]
            truncated = done = True
        elif len(rows) < want:
            done = True
        state["row_count"] = row_count + len(rows)
        header = [c[0] for c in state["columns"]] if state["first"] else None
        state["first"] = False
        text = format_csv(rows, header)
        if len(text) > FRAME_SOFT_LIMIT // 4:  # a batch of enormous values: too much to send
            self.close_export()
            return {"err": "memory"}
        reply = {
            "ok": "batch",
            "text": text,
            "rows": len(rows),
            "done": done,
            "truncated": truncated,
        }
        if done:
            self.close_export()
        return reply


def _worker_main(cap_bytes: int) -> int:
    import duckdb  # only the child (and the parent's own dashboards) load it

    capped = _apply_posix_cap(cap_bytes)
    _prefer_as_oom_victim()
    # Keep the real stdout for frames; point fd 1 at the null device so stray output (a library
    # printing) can never corrupt the protocol or reach the API's console.
    frames_fd = os.dup(1)
    if sys.platform == "win32":
        import msvcrt

        msvcrt.setmode(frames_fd, os.O_BINARY)
        msvcrt.setmode(0, os.O_BINARY)
    out = os.fdopen(frames_fd, "wb", buffering=0)
    null_fd = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null_fd, 1)
    os.close(null_fd)
    stdin = sys.stdin.buffer

    inbox: queue.Queue[dict[str, Any]] = queue.Queue()

    def read_requests() -> None:
        # Runs even while a query is executing: when the API process is gone, so is the stdin
        # pipe, and the worker leaves at once instead of finishing a query nobody can read.
        try:
            while True:
                header = _read_exact(stdin, 4)
                if header is None:
                    break
                body = _read_exact(stdin, int.from_bytes(header, "big"))
                if body is None:
                    break
                inbox.put(json.loads(body))
        except Exception:  # noqa: BLE001
            pass
        os._exit(0)

    threading.Thread(target=read_requests, daemon=True).start()
    _write_all(out, _encode({"ready": True, "pid": os.getpid(), "capped": capped}))
    engine = _Engine(duckdb)
    while True:
        msg = inbox.get()
        if msg.get("op") == "exit":
            return 0
        engine.request_id = msg.get("id")
        reply = engine.handle(msg)
        if isinstance(reply, dict):
            reply["id"] = msg.get("id")
        try:
            data = reply if isinstance(reply, bytes) else _encode(reply)
        except MemoryError:
            data = _encode({"err": "memory_fatal"})
        except (ValueError, RecursionError) as exc:  # e.g. an int too large for JSON text
            data = _encode({"err": "value", "message": type(exc).__name__})
        _write_all(out, data)


# =================================================================================================
# Parent process
# =================================================================================================


class WorkerError(Exception):
    """Base class for pool failures the workbench turns into API errors."""


class WorkerTimeout(WorkerError):
    """The worker did not answer within the deadline and was killed."""


class WorkerKilled(WorkerError):
    """The worker was killed on purpose (its export was closed) while a request was running."""


class WorkerDied(WorkerError):
    """The worker exited on its own: it hit the memory cap, crashed or was killed from outside."""

    def __init__(self, exit_code: int | None) -> None:
        super().__init__(f"worker exited with code {exit_code}")
        self.exit_code = exit_code


class WorkerProtocolError(WorkerError):
    """The worker sent something that is not a valid frame."""


class PoolBusy(WorkerError):
    """Every worker is busy and none became free in time."""


class SandboxUnavailable(WorkerError):
    """A worker could not be started or capped, or the pool has been shut down."""


class SpawnTimeout(SandboxUnavailable):
    """A worker did not report ready in time."""


_EOF = object()
_PROTOCOL = object()


class _WindowsJob:
    """A Job Object holding one worker, limited as described in the module docstring."""

    _ACTIVE_PROCESS = 0x00000008
    _PROCESS_MEMORY = 0x00000100
    _DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
    _KILL_ON_JOB_CLOSE = 0x00002000
    _EXTENDED_LIMIT_INFORMATION = 9
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001

    def __init__(self, pid: int, cap_bytes: int) -> None:
        import ctypes
        from ctypes import wintypes

        class IoCounters(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]

        class BasicLimits(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", BasicLimits),
                ("IoInfo", IoCounters),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        k32.SetInformationJobObject.restype = wintypes.BOOL
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.TerminateJobObject.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        self._k32 = k32
        self._lock = threading.Lock()
        self._query = k32.QueryInformationJobObject
        self._query.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.LPVOID,
        ]
        self._query.restype = wintypes.BOOL
        self._info_type = ExtendedLimits
        self._handle: int | None = k32.CreateJobObjectW(None, None)
        if not self._handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        try:
            info = ExtendedLimits()
            basic = info.BasicLimitInformation
            wanted = (
                self._ACTIVE_PROCESS
                | self._PROCESS_MEMORY
                | self._DIE_ON_UNHANDLED_EXCEPTION
                | self._KILL_ON_JOB_CLOSE
            )
            basic.LimitFlags = wanted
            basic.ActiveProcessLimit = 1
            info.ProcessMemoryLimit = cap_bytes
            if not k32.SetInformationJobObject(
                self._handle,
                self._EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(info),
                ctypes.sizeof(info),
            ):
                raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
            flags, memory = self.limits()  # fail closed: the limits must read back as set
            if flags & wanted != wanted or memory != cap_bytes:
                raise OSError(0, "the job object did not keep its limits")
            process = k32.OpenProcess(self._PROCESS_SET_QUOTA | self._PROCESS_TERMINATE, False, pid)
            if not process:
                raise OSError(ctypes.get_last_error(), "OpenProcess failed")
            try:
                if not k32.AssignProcessToJobObject(self._handle, process):
                    raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")
            finally:
                k32.CloseHandle(process)
        except BaseException:
            self.close()
            raise

    def _read(self) -> Any:
        import ctypes

        info = self._info_type()
        with self._lock:
            if not self._handle or not self._query(
                self._handle,
                self._EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(info),
                ctypes.sizeof(info),
                None,
            ):
                raise OSError(ctypes.get_last_error(), "QueryInformationJobObject failed")
        return info

    def limits(self) -> tuple[int, int]:
        """(`LimitFlags`, `ProcessMemoryLimit`) as the OS reports them for this job."""
        info = self._read()
        return int(info.BasicLimitInformation.LimitFlags), int(info.ProcessMemoryLimit)

    def peak_memory(self) -> int:
        """The most memory the process in this job has committed."""
        return int(self._read().PeakProcessMemoryUsed)

    def terminate(self) -> None:
        with self._lock:
            if self._handle:
                self._k32.TerminateJobObject(self._handle, 1)

    def close(self) -> None:
        """Close the handle; KILL_ON_JOB_CLOSE then kills anything still inside."""
        with self._lock:
            handle, self._handle = self._handle, None
            if handle:
                self._k32.CloseHandle(handle)


_WARNED = threading.Event()


def _warn_uncapped_once() -> None:
    if not _WARNED.is_set():
        _WARNED.set()
        LOG.warning("SQL worker memory cap is not enforceable on this OS; timeout kill only")


def _child_env() -> dict[str, str]:
    return {k: v for k in _ENV_ALLOWLIST if (v := os.environ.get(k)) is not None}


class Worker:
    """One child process and the framed conversation with it (one request at a time)."""

    def __init__(
        self,
        cap_bytes: int,
        config: Mapping[str, Any],
        command: Sequence[str] | None = None,
        ready_timeout_s: float = READY_TIMEOUT_S,
    ) -> None:
        self.cap_bytes = cap_bytes
        self.capped = True
        self.pid = 0  # the interpreter's own pid (a venv launcher shim has another)
        self.killed = False
        self._job: _WindowsJob | None = None
        self._kill_lock = threading.Lock()
        self._seq = 0
        self._inbox: queue.Queue[Any] = queue.Queue()
        self._write_lock = threading.Lock()
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW
        if command is None:
            command = [sys.executable, "-I", str(Path(__file__).resolve())]
            command += ["--cap-bytes", str(cap_bytes)]
        try:
            self.process = subprocess.Popen(  # noqa: S603 - fixed argv, no user input
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                close_fds=True,
                env=_child_env(),
                creationflags=flags,
                # Its own process group on POSIX, so a kill takes any descendant along.
                start_new_session=sys.platform != "win32",
            )
        except OSError as exc:
            raise SandboxUnavailable(f"could not start a SQL worker: {exc}") from exc
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self._stderr_tail = bytearray()
        self._stderr_reader = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_reader.start()
        deadline = time.monotonic() + ready_timeout_s  # one budget for the whole handshake
        try:
            ready = self._get(deadline - time.monotonic())
            if not isinstance(ready, dict) or not ready.get("ready"):
                raise SandboxUnavailable("a SQL worker did not report ready")
            self.capped = bool(ready.get("capped", True))
            self.pid = int(ready["pid"])
            if sys.platform == "win32":
                self._job = _WindowsJob(int(ready["pid"]), cap_bytes)
            elif not self.capped:
                _warn_uncapped_once()
            self._send({"op": "init", "config": dict(config)})
            init_reply = self._get(deadline - time.monotonic())
            if not isinstance(init_reply, dict) or init_reply.get("ok") != "ready":
                raise SandboxUnavailable("a SQL worker did not initialise")
        except BaseException as exc:
            self.kill()
            if isinstance(exc, WorkerTimeout):
                raise SpawnTimeout("a SQL worker did not start in time") from exc
            if isinstance(exc, SandboxUnavailable):
                raise
            raise SandboxUnavailable(f"could not start a SQL worker: {exc}") from exc

    # -- plumbing ---------------------------------------------------------------------------------

    def _drain_stderr(self) -> None:
        """Keep the last few kB the child wrote to stderr (and never let that pipe fill up)."""
        stream = self.process.stderr
        try:
            while chunk := stream.read(1024):  # type: ignore[union-attr]
                self._stderr_tail += chunk
                del self._stderr_tail[:-STDERR_TAIL_BYTES]
            stream.close()  # type: ignore[union-attr]
        except (OSError, ValueError):
            pass

    def _read_loop(self) -> None:
        stream = self.process.stdout
        try:
            while True:
                header = _read_exact(stream, 4)
                if header is None:
                    break
                size = int.from_bytes(header, "big")
                if size > MAX_FRAME_BYTES:
                    self._inbox.put(_PROTOCOL)
                    return
                body = _read_exact(stream, size)
                if body is None:
                    break
                try:
                    frame = json.loads(body)
                except (ValueError, RecursionError):
                    self._inbox.put(_PROTOCOL)
                    return
                if self._inbox.qsize() >= 2:  # a worker never talks unasked
                    self._inbox.put(_PROTOCOL)
                    return
                self._inbox.put(frame)
        except (OSError, ValueError):
            pass
        self._inbox.put(_EOF)

    def _send(self, message: Mapping[str, Any]) -> None:
        data = _encode(message)
        try:
            with self._write_lock:
                self.process.stdin.write(data)  # type: ignore[union-attr]
        except (OSError, ValueError) as exc:  # a broken pipe: the worker is gone
            if self.killed:
                raise WorkerKilled() from exc
            raise WorkerDied(self.process.poll()) from exc

    def _get(self, timeout_s: float) -> Any:
        try:
            item = self._inbox.get(timeout=max(timeout_s, 0.0))
        except queue.Empty:
            self.kill()
            raise WorkerTimeout from None
        if item is _EOF:
            self._inbox.put(_EOF)  # later readers see the end too
            raise self._gone()
        if item is _PROTOCOL:
            self.kill()
            raise WorkerProtocolError("the SQL worker sent an invalid frame")
        return item

    def _gone(self) -> WorkerError:
        if self.killed:
            return WorkerKilled()
        try:
            code = self.process.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            code = None
        self.kill()
        self._stderr_reader.join(timeout=1.0)
        LOG.warning(
            "SQL worker pid %s exited with code %s; stderr: %s",
            self.pid or self.process.pid,
            code,
            bytes(self._stderr_tail).decode("utf-8", "replace").strip() or "(empty)",
        )
        return WorkerDied(code)

    # -- API --------------------------------------------------------------------------------------

    @property
    def alive(self) -> bool:
        return not self.killed and self.process.poll() is None

    def footprint(self) -> int:
        """Memory counted against the cap: current data size on Linux, peak commit on Windows,
        0 where it cannot be read. Allocators keep much of a large allocation mapped after it is
        freed, so a worker that once used a lot has little room left for the next query."""
        try:
            if self._job is not None:
                return self._job.peak_memory()
            if sys.platform.startswith("linux"):
                with open(f"/proc/{self.pid}/status", encoding="ascii") as status:
                    for line in status:
                        if line.startswith("VmData:"):
                            return int(line.split()[1]) * 1024
        except (OSError, ValueError):
            pass
        return 0

    @property
    def spent(self) -> bool:
        """Holding more than half its cap: retired rather than reused."""
        return self.footprint() > self.cap_bytes // 2

    def request(self, message: Mapping[str, Any], timeout_s: float) -> dict[str, Any]:
        """Send one request and wait at most `timeout_s`; on expiry the worker is killed."""
        if not self.alive:
            raise WorkerKilled() if self.killed else WorkerDied(self.process.poll())
        if not self._inbox.empty():  # an unsolicited frame would be mistaken for the reply
            self.kill()
            raise WorkerProtocolError("the SQL worker sent a frame nobody asked for")
        self._seq += 1
        self._send({**message, "id": self._seq})
        reply = self._get(timeout_s)
        if not isinstance(reply, dict) or reply.get("id") != self._seq:
            self.kill()  # a reply to some other request: the conversation cannot be trusted
            raise WorkerProtocolError("the SQL worker sent an invalid reply")
        return reply

    def kill(self) -> None:
        """Stop the process and everything in its job; safe from any thread, idempotent."""
        with self._kill_lock:
            self.killed = True
            job, self._job = self._job, None
            if job is not None:
                job.terminate()
            if sys.platform != "win32":
                try:
                    import signal

                    os.killpg(self.process.pid, signal.SIGKILL)
                except OSError:
                    pass
            try:
                self.process.kill()
            except OSError:
                pass
            try:
                if self.process.stdin is not None:
                    self.process.stdin.close()
            except OSError:
                pass
            try:
                self.process.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                LOG.warning("a killed SQL worker (pid %s) did not exit in 5 s", self.process.pid)
            if job is not None:
                job.close()
            try:
                if self.process.stdout is not None:
                    self.process.stdout.close()
            except OSError:
                pass
        self._inbox.put(_EOF)  # wake a request waiting on this worker


class Lease:
    """Exclusive use of one worker, handed back with `release()` (idempotent)."""

    def __init__(self, pool: WorkerPool, worker: Worker) -> None:
        self._pool = pool
        self.worker = worker
        self.io_lock = threading.RLock()  # one conversation at a time
        self._released = False
        self._guard = threading.Lock()

    @property
    def released(self) -> bool:
        return self._released

    def release(self, *, discard: bool = False) -> None:
        with self._guard:
            if self._released:
                return
            self._released = True
        worker = self.worker
        self._pool._give_back(worker, discard=discard or not worker.alive or worker.spent)


class WorkerPool:
    """A bounded set of warm workers; `lease()` hands one out, `shutdown()` ends them all."""

    def __init__(
        self,
        size: int = DEFAULT_POOL_SIZE,
        memory_cap_bytes: int = DEFAULT_MEMORY_CAP_MB * 1024 * 1024,
        *,
        warm: int = DEFAULT_WARM_WORKERS,
        config: Mapping[str, Any] | None = None,
        inline_ready_timeout_s: float | None = None,
    ) -> None:
        self.size = size
        self.inline_ready_timeout_s = inline_ready_timeout_s
        self.memory_cap_bytes = memory_cap_bytes
        self.warm_target = min(warm, size)
        self._config = dict(config or {})
        self._slots = threading.BoundedSemaphore(size)
        self._lock = threading.Lock()
        self._idle: list[Worker] = []
        self._all: set[Worker] = set()
        self._closed = False
        self.worker_command: Sequence[str] | None = None  # tests substitute a fake worker
        self._spawning = 0
        self.spawned = 0  # workers started so far (tests and diagnostics)

    # -- lifecycle --------------------------------------------------------------------------------

    def _spawn(self, ready_timeout_s: float = READY_TIMEOUT_S) -> Worker:
        worker = Worker(self.memory_cap_bytes, self._config, self.worker_command, ready_timeout_s)
        with self._lock:
            self.spawned += 1
            if self._closed:
                worker.kill()
                raise SandboxUnavailable("the SQL worker pool is shut down")
            self._all.add(worker)
        return worker

    def warm(self) -> None:
        """Start the warm workers in the background (the API's startup does not wait for them)."""
        threading.Thread(target=self._replenish, daemon=True).start()

    def _replenish(self) -> None:
        while True:
            with self._lock:
                if self._closed or len(self._idle) + self._spawning >= self.warm_target:
                    return
                self._spawning += 1
            try:
                worker = self._spawn()
            except WorkerError as exc:
                LOG.warning("could not warm a SQL worker: %s", exc)
                return
            finally:
                with self._lock:
                    self._spawning -= 1
            with self._lock:
                if self._closed or len(self._idle) >= self.size:
                    keep = False
                else:
                    self._idle.append(worker)
                    keep = True
            if not keep:
                self._forget(worker)

    def _forget(self, worker: Worker) -> None:
        worker.kill()
        with self._lock:
            self._all.discard(worker)

    def lease(self, wait_s: float) -> Lease:
        """A worker for one request; `PoolBusy` when none is free within `wait_s`."""
        if self._closed:
            raise SandboxUnavailable("the SQL worker pool is shut down")
        if not self._slots.acquire(timeout=max(wait_s, 0.0)):
            raise PoolBusy
        try:
            worker = self._take_idle() or self._spawn(
                self.inline_ready_timeout_s or INLINE_READY_TIMEOUT_S
            )
        except SpawnTimeout:
            self._slots.release()
            self.warm()  # keeps one starting in the background, unless none are kept warm
            raise
        except BaseException:
            self._slots.release()
            raise
        return Lease(self, worker)

    def _take_idle(self) -> Worker | None:
        while True:
            with self._lock:
                worker = self._idle.pop() if self._idle else None
            if worker is None:
                return None
            if worker.alive:
                return worker
            self._forget(worker)

    def _give_back(self, worker: Worker, *, discard: bool) -> None:
        try:
            if discard or self._closed:
                self._forget(worker)
            else:
                with self._lock:
                    self._idle.append(worker)
        finally:
            self._slots.release()
        if discard:
            self.warm()  # a replacement, so the next query finds a warm worker

    def shutdown(self) -> None:
        """Kill every worker (idle or busy); the pool refuses new leases afterwards."""
        with self._lock:
            self._closed = True
            workers = list(self._all)
            self._idle.clear()
        for worker in workers:
            worker.kill()
        with self._lock:
            self._all.clear()

    def live_workers(self) -> list[Worker]:
        with self._lock:
            return [w for w in self._all if w.alive]


_POOL: WorkerPool | None = None
_SHUT_DOWN = False  # after `shutdown_pool()` a late request must not start a new pool
_POOL_LOCK = threading.Lock()


def configured_pool(config: Mapping[str, Any]) -> WorkerPool:
    """The process-wide pool, created on first use from the environment.

    `STATLENS_SQL_WORKERS` (concurrent workbench queries, default 4), `STATLENS_SQL_WORKERS_WARM`
    (workers kept ready, default 1) and `STATLENS_SQL_WORKER_MEMORY_MB` (cap per worker, default
    1536) tune it. In demo mode the defaults are 2 workers of 1024 MB; the small profile, which
    wins over demo mode, has 1 worker of 200 MB and starts none ahead.
    """
    global _POOL
    with _POOL_LOCK:
        if _SHUT_DOWN:
            raise SandboxUnavailable("the SQL Workbench is shut down")
        if _POOL is None or _POOL._closed:
            size, cap_mb, floor_mb = DEFAULT_POOL_SIZE, DEFAULT_MEMORY_CAP_MB, 256
            warm, ready_s = DEFAULT_WARM_WORKERS, None
            if small_profile():
                size, cap_mb, floor_mb = (
                    SMALL_POOL_SIZE,
                    SMALL_MEMORY_CAP_MB,
                    SMALL_MIN_MEMORY_CAP_MB,
                )
                warm, ready_s = 0, SMALL_INLINE_READY_TIMEOUT_S
            elif demo_mode():
                size, cap_mb = DEMO_POOL_SIZE, DEMO_MEMORY_CAP_MB
            size = max(1, _env_int("STATLENS_SQL_WORKERS", size))
            cap_mb = max(floor_mb, _env_int("STATLENS_SQL_WORKER_MEMORY_MB", cap_mb))
            warm = max(0, _env_int("STATLENS_SQL_WORKERS_WARM", warm))
            _POOL = WorkerPool(
                size,
                cap_mb * 1024 * 1024,
                warm=warm,
                config=config,
                inline_ready_timeout_s=ready_s,
            )
        return _POOL


def reopen_pool() -> None:
    """Allow a pool again (API startup, after an earlier shutdown in the same process)."""
    global _SHUT_DOWN
    with _POOL_LOCK:
        _SHUT_DOWN = False


def shutdown_pool() -> None:
    """Kill every worker and refuse to start new ones until `reopen_pool()`."""
    global _POOL, _SHUT_DOWN
    with _POOL_LOCK:
        _SHUT_DOWN = True
        pool, _POOL = _POOL, None
    if pool is not None:
        pool.shutdown()


def demo_mode() -> bool:
    """True on the public demo (`STATLENS_DEMO=1`), which runs with tighter limits."""
    return os.environ.get("STATLENS_DEMO") == "1"


def small_profile() -> bool:
    """True on a very small host (`STATLENS_PROFILE=small`): about 512 MB of RAM in all."""
    return os.environ.get("STATLENS_PROFILE") == "small"


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


atexit.register(shutdown_pool)

__all__ = [
    "PoolBusy",
    "SandboxUnavailable",
    "SpawnTimeout",
    "Worker",
    "WorkerDied",
    "WorkerError",
    "WorkerKilled",
    "WorkerPool",
    "WorkerProtocolError",
    "WorkerTimeout",
    "configured_pool",
    "reopen_pool",
    "shutdown_pool",
]


if __name__ == "__main__":
    _cap = DEFAULT_MEMORY_CAP_MB * 1024 * 1024
    if len(sys.argv) >= 3 and sys.argv[1] == "--cap-bytes":
        _cap = int(sys.argv[2])
    raise SystemExit(_worker_main(_cap))
