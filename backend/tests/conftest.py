"""Shared fixtures: build the NovaCart DuckDB once per session for the trap acceptance tests.

L-DATA owns the generator (`app.db.seed_novacart.build(path)`). Until that module exists, every
test that asks for the database is skipped. Once the file is there, import errors and build errors
are real failures.
"""

import importlib
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from importlib.machinery import PathFinder
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

SEED_MODULE = "app.db.seed_novacart"
BACKEND_DIR = Path(__file__).resolve().parents[1]
DB_PACKAGE_DIR = BACKEND_DIR / "app" / "db"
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
def build_novacart_in_new_process(tmp_path_factory: pytest.TempPathFactory) -> Callable[[], Path]:
    """Like `build_novacart`, but in a fresh interpreter with a different string hash seed.

    This catches output that depends on set iteration order or other per-process state.
    """

    def build() -> Path:
        if not seed_module_exists():
            pytest.skip(SKIP_REASON)
        path = tmp_path_factory.mktemp("novacart-process") / "novacart.duckdb"
        code = f"import sys, pathlib, {SEED_MODULE} as seed; seed.build(pathlib.Path(sys.argv[1]))"
        hash_seed = "2" if os.environ.get("PYTHONHASHSEED") == "1" else "1"
        result = subprocess.run(
            [sys.executable, "-c", code, str(path)],
            cwd=BACKEND_DIR,
            env={**os.environ, "PYTHONHASHSEED": hash_seed},
            capture_output=True,
            text=True,
            errors="replace",
        )
        assert result.returncode == 0, f"build in a new process failed: {result.stderr}"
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


@pytest.fixture(scope="module")
def api_client(
    novacart_path: Path, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[TestClient]:
    """The FastAPI app answering from a copy of the session's NovaCart database.

    A copy, because DuckDB refuses a second connection to one file with other settings, and the
    app's read-only connections disable external access while `novacart` does not.
    """
    from app.main import app

    data_dir = tmp_path_factory.mktemp("novacart-api")
    shutil.copyfile(novacart_path, data_dir / "novacart.duckdb")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STATLENS_DATA_DIR", str(data_dir))
        with TestClient(app) as client:
            yield client


# --- Uploaded CSVs (L-CSV-API) --------------------------------------------------------------


@dataclass(frozen=True)
class CsvApi:
    """The app over a temporary data directory, with a CSV upload helper."""

    client: TestClient
    data_dir: Path

    def send(self, content: str | bytes, name: str = "data.csv"):
        """Write the CSV into the temp dir and post that file; returns the response."""
        source = self.data_dir.parent / "source.csv"
        source.write_bytes(content.encode() if isinstance(content, str) else content)
        with source.open("rb") as handle:
            return self.client.post("/api/datasets/upload", files={"file": (name, handle)})

    def upload(self, content: str | bytes, name: str = "data.csv") -> dict:
        response = self.send(content, name)
        assert response.status_code == 200, response.text
        return response.json()


def _csv_api(root: Path) -> Iterator[CsvApi]:
    from app.main import app

    data_dir = root / "data"
    data_dir.mkdir()
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("STATLENS_DATA_DIR", str(data_dir))
        with TestClient(app) as client:
            yield CsvApi(client, data_dir)


@pytest.fixture
def csv_api(tmp_path: Path) -> Iterator[CsvApi]:
    """A fresh, empty data directory per test."""
    yield from _csv_api(tmp_path)


@pytest.fixture(scope="module")
def shared_csv_api(tmp_path_factory: pytest.TempPathFactory) -> Iterator[CsvApi]:
    """One data directory for a module's read-only tests."""
    yield from _csv_api(tmp_path_factory.mktemp("csv-api"))
