"""Shared fixtures: build the NovaCart DuckDB once per session for the trap acceptance tests.

L-DATA owns the generator (`app.db.seed_novacart.build(path)`). Until that module exists, every
test that asks for the database is skipped. Once the file is there, import errors and build errors
are real failures.
"""

import importlib
from collections.abc import Callable, Iterator
from importlib.machinery import PathFinder
from pathlib import Path

import duckdb
import pytest

SEED_MODULE = "app.db.seed_novacart"
DB_PACKAGE_DIR = Path(__file__).resolve().parents[1] / "app" / "db"
SKIP_REASON = f"{SEED_MODULE} does not exist yet (lane L-DATA has not landed)"


def seed_module_exists() -> bool:
    """Look for the module on disk without importing it, so a missing `app.db` cannot raise."""
    return PathFinder.find_spec("seed_novacart", [str(DB_PACKAGE_DIR)]) is not None


@pytest.fixture(scope="session")
def build_novacart(tmp_path_factory: pytest.TempPathFactory) -> Callable[[], Path]:
    """Return a function that builds a fresh NovaCart database in its own tmp dir."""

    def build() -> Path:
        if not seed_module_exists():
            pytest.skip(SKIP_REASON)
        seed = importlib.import_module(SEED_MODULE)
        path = tmp_path_factory.mktemp("novacart") / "novacart.duckdb"
        seed.build(path)
        assert path.is_file(), f"{SEED_MODULE}.build() did not create {path}"
        return path

    return build


@pytest.fixture(scope="session")
def novacart_path(build_novacart: Callable[[], Path]) -> Path:
    """Path of the session's NovaCart database."""
    return build_novacart()


@pytest.fixture(scope="session")
def novacart(novacart_path: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    """Read-only connection to the session's NovaCart database."""
    conn = duckdb.connect(str(novacart_path), read_only=True)
    try:
        yield conn
    finally:
        conn.close()
