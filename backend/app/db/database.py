"""DuckDB connection manager and CSV loader for NovaCart and uploaded datasets."""

from __future__ import annotations

import codecs
import os
import re
import shutil
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import duckdb

from app.services.sql_worker import small_profile

NOVACART_DATASET = "novacart"
BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = BACKEND_DIR / "data"

_DATASET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_GLOB_CHARS = frozenset("*?[]")


class InvalidUploadError(ValueError):
    """Raised when an uploaded CSV file is empty, binary, malformed, or yields no rows."""


class DatasetExistsError(FileExistsError):
    """Raised when load_csv targets an existing dataset and overwrite=False."""


def get_data_dir() -> Path:
    """Return the root data directory (overridable via STATLENS_DATA_DIR)."""
    override = os.environ.get("STATLENS_DATA_DIR")
    return Path(override) if override else DEFAULT_DATA_DIR


def get_uploads_dir() -> Path:
    """Return the directory storing per-upload DuckDB databases."""
    return get_data_dir() / "uploads"


def _validate_dataset_id(dataset: str) -> str:
    if not _DATASET_RE.fullmatch(dataset):
        raise ValueError(f"Invalid dataset identifier: {dataset!r}")
    return dataset


def _validate_table_name(table: str) -> str:
    if not _TABLE_RE.fullmatch(table):
        raise ValueError(f"Invalid SQL table identifier: {table!r}")
    return table


def _validate_csv_file(csv_path: Path) -> None:
    """Ensure the source file is non-empty, non-binary, valid UTF-8 text."""
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")
    if csv_path.stat().st_size == 0:
        raise InvalidUploadError("Uploaded CSV file is empty")

    decoder = codecs.getincrementaldecoder("utf-8")("strict")
    has_non_ws = False
    try:
        with csv_path.open("rb") as fh:
            while chunk := fh.read(65_536):
                if b"\x00" in chunk:
                    raise InvalidUploadError("Uploaded file appears to be binary, not CSV")
                text = decoder.decode(chunk, final=False)
                if not has_non_ws and text.strip():
                    has_non_ws = True
            tail = decoder.decode(b"", final=True)
            if not has_non_ws and tail.strip():
                has_non_ws = True
    except UnicodeDecodeError as exc:
        raise InvalidUploadError("Uploaded file is not valid UTF-8 text") from exc

    if not has_non_ws:
        raise InvalidUploadError("Uploaded CSV file contains only whitespace")


def dataset_path(dataset: str = NOVACART_DATASET) -> Path:
    """Resolve the DuckDB file path for a built-in or uploaded dataset."""
    validated = _validate_dataset_id(dataset)
    if validated == NOVACART_DATASET:
        return get_data_dir() / f"{NOVACART_DATASET}.duckdb"
    return get_uploads_dir() / f"{validated}.duckdb"


def list_datasets() -> list[str]:
    """List available dataset IDs (built-in 'novacart' first if present, then uploads)."""
    found: list[str] = []
    if dataset_path(NOVACART_DATASET).is_file():
        found.append(NOVACART_DATASET)
    uploads_dir = get_uploads_dir()
    if uploads_dir.is_dir():
        for db_file in sorted(uploads_dir.glob("*.duckdb")):
            stem = db_file.stem
            if stem != NOVACART_DATASET and _DATASET_RE.fullmatch(stem):
                found.append(stem)
    return found


# Mandatory hardening applied to every read-only DuckDB connection (NovaCart and uploads).
# DuckDB shares one database instance per file per process, so every read-only connection
# opens with this identical locked configuration (API.md Wave 6 pin 4b).
READ_ONLY_CONFIG: dict[str, str | int | bool] = {
    "enable_external_access": False,
    "autoload_known_extensions": False,
    "autoinstall_known_extensions": False,
    "memory_limit": "1GB",
    "threads": 2,
    "max_temp_directory_size": "128MB",
    "lock_configuration": True,
}
# On a very small host (`STATLENS_PROFILE=small`) every database gets less memory and one thread.
SMALL_CONFIG: dict[str, str | int | bool] = {"memory_limit": "256MB", "threads": 1}


def read_only_config() -> dict[str, str | int | bool]:
    """`READ_ONLY_CONFIG`, with the small profile's limits when it is on."""
    return {**READ_ONLY_CONFIG, **write_config()}


def write_config() -> dict[str, str | int | bool]:
    """Settings for a writable (or in-memory) database: DuckDB's own unless the profile is small."""
    return dict(SMALL_CONFIG) if small_profile() else {}


def get_conn(dataset: str = NOVACART_DATASET, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    """Open a DuckDB connection for the given dataset.

    Built-in 'novacart' lives at `backend/data/novacart.duckdb`. Uploaded datasets live in
    `backend/data/uploads/<dataset>.duckdb` so read-only serving of NovaCart never conflicts
    with CSV uploads.

    Read-only connections apply `READ_ONLY_CONFIG` (external access disabled, extension
    autoload/autoinstall disabled, bounded memory/threads/temp disk, and locked configuration)
    as the primary security control for both dashboards and the SQL Workbench.
    """
    db_path = dataset_path(dataset)
    if read_only:
        if not db_path.is_file():
            hint = (
                " Run `uv run python -m app.db.seed_novacart` to build it."
                if dataset == NOVACART_DATASET
                else ""
            )
            raise FileNotFoundError(f"Dataset {dataset!r} not found at {db_path}.{hint}")
        return duckdb.connect(
            str(db_path),
            read_only=True,
            config=read_only_config(),
        )
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(db_path), read_only=False, config=write_config())


@contextmanager
def db_session(
    dataset: str = NOVACART_DATASET, read_only: bool = True
) -> Iterator[duckdb.DuckDBPyConnection]:
    """Context manager yielding a single-request DuckDB connection and closing it on exit."""
    conn = get_conn(dataset=dataset, read_only=read_only)
    try:
        yield conn
    finally:
        conn.close()


def _unlink_quiet(path: Path | None) -> None:
    if path is None:
        return
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


def load_csv(
    path: str | Path,
    table: str,
    *,
    dataset: str | None = None,
    overwrite: bool = False,
) -> int:
    """Load a CSV file into a DuckDB table inside an isolated upload database.

    The source CSV is copied to a server-generated temporary filename (preventing DuckDB
    glob expansion on paths containing `*`, `?`, or `[...]`), validated and loaded into a
    temporary DuckDB file, and atomically promoted via `os.replace`. Failed, empty, binary,
    or zero-row uploads raise `InvalidUploadError` and leave no dataset file behind.

    Parameters
    ----------
    path:
        Filesystem path to the CSV file.
    table:
        Target SQL table name (must match `[A-Za-z_][A-Za-z0-9_]{0,63}`).
    dataset:
        Optional upload dataset ID (defaults to `table`). Cannot be `'novacart'`.
    overwrite:
        If False (default), raises `DatasetExistsError` when `dataset` already exists.

    Returns
    -------
    int
        Number of rows loaded into the table.
    """
    csv_path = Path(path).resolve()
    safe_table = _validate_table_name(table)
    dataset_id = _validate_dataset_id(dataset if dataset is not None else safe_table)
    if dataset_id == NOVACART_DATASET:
        raise ValueError("Cannot overwrite built-in 'novacart' dataset via load_csv")

    final_db_path = dataset_path(dataset_id)
    if not overwrite and final_db_path.exists():
        raise DatasetExistsError(f"Dataset {dataset_id!r} already exists at {final_db_path}")

    _validate_csv_file(csv_path)

    uploads_dir = final_db_path.parent
    uploads_dir.mkdir(parents=True, exist_ok=True)

    token = uuid.uuid4().hex
    tmp_db_path = uploads_dir / f".{dataset_id}.{token}.tmp.duckdb"
    tmp_wal_path = tmp_db_path.with_name(tmp_db_path.name + ".wal")
    tmp_csv_path: Path | None = None

    try:
        # Copy to a server-generated safe filename with no glob characters.
        with tempfile.NamedTemporaryFile(
            prefix="statlens_csv_", suffix=".csv", delete=False
        ) as tmp_file:
            tmp_csv_path = Path(tmp_file.name)
        if any(ch in str(tmp_csv_path) for ch in _GLOB_CHARS):
            raise InvalidUploadError("Temporary staging path contains unsupported glob characters")
        shutil.copyfile(csv_path, tmp_csv_path)

        conn = duckdb.connect(str(tmp_db_path), read_only=False, config=write_config())
        try:
            conn.execute(
                f'CREATE TABLE "{safe_table}" AS '
                "SELECT * FROM read_csv_auto(?, header=true, strict_mode=true)",
                [str(tmp_csv_path)],
            )
            col_info = conn.execute(f'DESCRIBE "{safe_table}"').fetchall()
            row = conn.execute(f'SELECT COUNT(*) FROM "{safe_table}"').fetchone()
            row_count = int(row[0]) if row is not None else 0
        except duckdb.Error as exc:
            raise InvalidUploadError(f"Failed to parse CSV file: {exc}") from exc
        finally:
            conn.close()

        if len(col_info) == 0 or row_count == 0:
            raise InvalidUploadError("Uploaded CSV contains no data rows")

        if not overwrite and final_db_path.exists():
            raise DatasetExistsError(f"Dataset {dataset_id!r} already exists at {final_db_path}")

        os.replace(tmp_db_path, final_db_path)
        _unlink_quiet(final_db_path.with_name(final_db_path.name + ".wal"))
        return row_count
    finally:
        _unlink_quiet(tmp_csv_path)
        _unlink_quiet(tmp_db_path)
        _unlink_quiet(tmp_wal_path)
