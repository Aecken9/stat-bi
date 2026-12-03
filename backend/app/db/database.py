"""DuckDB connection manager and CSV loader for NovaCart and uploaded datasets."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import duckdb

NOVACART_DATASET = "novacart"
BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = BACKEND_DIR / "data"

_DATASET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_TABLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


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


def get_conn(dataset: str = NOVACART_DATASET, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    """Open a DuckDB connection for the given dataset.

    Built-in 'novacart' lives at `backend/data/novacart.duckdb`. Uploaded datasets live in
    `backend/data/uploads/<dataset>.duckdb` so read-only serving of NovaCart never conflicts
    with CSV uploads.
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
    else:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(db_path), read_only=read_only)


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


def load_csv(path: str | Path, table: str, *, dataset: str | None = None) -> int:
    """Load a CSV file into a DuckDB table inside an isolated upload database.

    Parameters
    ----------
    path:
        Filesystem path to the CSV file.
    table:
        Target SQL table name (must match `[A-Za-z_][A-Za-z0-9_]{0,63}`).
    dataset:
        Optional upload dataset ID (defaults to `table`). Cannot be `'novacart'`.

    Returns
    -------
    int
        Number of rows loaded into the table.
    """
    csv_path = Path(path).resolve()
    if not csv_path.is_file():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    safe_table = _validate_table_name(table)
    dataset_id = _validate_dataset_id(dataset if dataset is not None else safe_table)
    if dataset_id == NOVACART_DATASET:
        raise ValueError("Cannot overwrite built-in 'novacart' dataset via load_csv")

    with db_session(dataset=dataset_id, read_only=False) as conn:
        conn.execute(
            f'CREATE OR REPLACE TABLE "{safe_table}" AS '
            "SELECT * FROM read_csv_auto(?, header=true)",
            [str(csv_path)],
        )
        row = conn.execute(f'SELECT COUNT(*) FROM "{safe_table}"').fetchone()
        return int(row[0]) if row is not None else 0
