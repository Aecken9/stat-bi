"""L-DEPLOY: the public demo's limits, and the built UI served next to the API.

With the variables unset every limit keeps its value from before this lane.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db.database import READ_ONLY_CONFIG, db_session, read_only_config, write_config
from app.main import app, serve_frontend
from app.routers import datasets_limits, health, registry
from app.services import sql_workbench as wb
from app.services import sql_worker

BACKEND_DIR = Path(__file__).resolve().parents[1]
LIMIT_VARS = (
    "STATLENS_DEMO",
    "STATLENS_MAX_UPLOAD_MB",
    "STATLENS_MAX_UPLOADS",
    "STATLENS_SQL_WORKERS",
    "STATLENS_SQL_WORKER_MEMORY_MB",
    "STATLENS_SQL_WORKERS_WARM",
    "STATLENS_SQL_TIMEOUT_S",
    "STATLENS_PROFILE",
)
MB = 1024 * 1024


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in LIMIT_VARS:
        monkeypatch.delenv(name, raising=False)


def csv_body(tag: int) -> str:
    return "value,group\n" + "".join(f"{tag}{i},a\n" for i in range(40))


def csv_of_size(n_bytes: int) -> bytes:
    row = b"12345678,abcdefg\n"
    return b"value,group\n" + row * (n_bytes // len(row) + 1)


def listed_uploads() -> list[str]:
    return [upload.id for upload in registry.list_uploads()]


# --- Upload limits ----------------------------------------------------------------------------


def test_upload_limits_are_unchanged_without_demo_mode() -> None:
    assert registry.max_upload_bytes() == 50 * MB
    assert datasets_limits.max_uploads() is None
    assert str(registry.too_large()) == "The file is larger than 50 MB."


def test_demo_mode_caps_uploads_at_5_mb_and_20_datasets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STATLENS_DEMO", "1")
    assert registry.max_upload_bytes() == 5 * MB
    assert datasets_limits.max_uploads() == 20
    monkeypatch.setenv("STATLENS_MAX_UPLOAD_MB", "2")
    monkeypatch.setenv("STATLENS_MAX_UPLOADS", "3")
    assert registry.max_upload_bytes() == 2 * MB
    assert datasets_limits.max_uploads() == 3


@pytest.mark.parametrize("value", ["", "0", "-4", "lots"])
def test_unusable_limit_values_fall_back(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("STATLENS_MAX_UPLOAD_MB", value)
    monkeypatch.setenv("STATLENS_MAX_UPLOADS", value)
    assert registry.max_upload_bytes() == 50 * MB
    assert datasets_limits.max_uploads() is None


def test_demo_upload_over_the_cap_is_refused_with_a_friendly_413(
    csv_api, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STATLENS_DEMO", "1")
    monkeypatch.setenv("STATLENS_MAX_UPLOAD_MB", "1")
    response = csv_api.send(csv_of_size(MB + 1))
    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "upload_invalid"
    assert "larger than 1 MB" in error["message"] and "public demo" in error["message"]
    assert not list((csv_api.data_dir / "uploads").glob("*.duckdb"))
    assert csv_api.send(csv_of_size(MB // 2)).status_code == 200


def test_oldest_upload_is_evicted_beyond_the_limit(
    csv_api, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STATLENS_DEMO", "1")
    monkeypatch.setenv("STATLENS_MAX_UPLOADS", "2")
    uploads = csv_api.data_dir / "uploads"
    ids = []
    for tag in range(1, 4):
        ids.append(csv_api.upload(csv_body(tag))["dataset_id"])
        # Distinct, increasing ages whatever the filesystem's clock resolution.
        os.utime(uploads / f"{ids[-1]}.json", (1_000_000 + tag, 1_000_000 + tag))
    assert listed_uploads() == ids[1:]
    assert not (uploads / f"{ids[0]}.duckdb").exists()
    assert not (uploads / f"{ids[0]}.json").exists()

    gone = csv_api.client.post(f"/api/datasets/{ids[0]}/overview", json={"lens": "traditional"})
    assert gone.status_code == 404
    assert gone.json()["error"]["code"] == "dataset_not_found"
    assert "upload the file again" in gone.json()["error"]["message"]


def test_no_upload_is_evicted_without_a_limit(csv_api) -> None:
    ids = {csv_api.upload(csv_body(tag))["dataset_id"] for tag in range(1, 4)}
    assert set(listed_uploads()) == ids


# --- SQL Workbench limits ---------------------------------------------------------------------


def configured(monkeypatch: pytest.MonkeyPatch) -> sql_worker.WorkerPool:
    """The pool a fresh process would build from the environment (no worker is started)."""
    monkeypatch.setattr(sql_worker, "_POOL", None)
    monkeypatch.setattr(sql_worker, "_SHUT_DOWN", False)
    return sql_worker.configured_pool({})


def test_pool_defaults_are_unchanged_without_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    pool = configured(monkeypatch)
    assert (pool.size, pool.memory_cap_bytes, pool.warm_target) == (4, 1536 * MB, 1)
    assert wb.query_timeout_s() == 10.0


def test_demo_mode_shrinks_the_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STATLENS_DEMO", "1")
    pool = configured(monkeypatch)
    assert (pool.size, pool.memory_cap_bytes, pool.warm_target) == (2, 1024 * MB, 1)
    assert wb.query_timeout_s() == 10.0


def test_explicit_pool_variables_win_over_demo_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STATLENS_DEMO", "1")
    monkeypatch.setenv("STATLENS_SQL_WORKERS", "3")
    monkeypatch.setenv("STATLENS_SQL_WORKER_MEMORY_MB", "512")
    pool = configured(monkeypatch)
    assert (pool.size, pool.memory_cap_bytes) == (3, 512 * MB)


def test_sql_timeout_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STATLENS_SQL_TIMEOUT_S", "2.5")
    assert wb.query_timeout_s() == 2.5
    for unusable in ("0", "-1", "inf", "soon"):
        monkeypatch.setenv("STATLENS_SQL_TIMEOUT_S", unusable)
        assert wb.query_timeout_s() == wb.QUERY_TIMEOUT_S


# --- The small profile (a 512 MB host) -------------------------------------------------------


def setting(conn, name: str) -> object:
    return conn.execute("SELECT current_setting(?)", [name]).fetchone()[0]


def test_duckdb_settings_are_unchanged_without_the_small_profile() -> None:
    assert read_only_config() == READ_ONLY_CONFIG
    assert (read_only_config()["memory_limit"], read_only_config()["threads"]) == ("1GB", 2)
    assert write_config() == {}


def test_small_profile_limits_every_connection(csv_api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STATLENS_PROFILE", "small")
    dataset = csv_api.upload(csv_body(7))["dataset_id"]
    for read_only in (True, False):
        with db_session(dataset, read_only=read_only) as conn:
            assert setting(conn, "threads") == 1
            assert setting(conn, "memory_limit") == "244.1 MiB"  # 256MB


def test_small_profile_caps_uploads_at_2_mb_and_5_datasets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STATLENS_DEMO", "1")
    monkeypatch.setenv("STATLENS_PROFILE", "small")
    assert registry.max_upload_bytes() == 2 * MB
    assert datasets_limits.max_uploads() == 5
    monkeypatch.setenv("STATLENS_MAX_UPLOAD_MB", "3")
    assert registry.max_upload_bytes() == 3 * MB


def test_small_profile_has_one_worker_and_no_spare(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STATLENS_DEMO", "1")
    monkeypatch.setenv("STATLENS_PROFILE", "small")
    pool = configured(monkeypatch)
    assert (pool.size, pool.memory_cap_bytes, pool.warm_target) == (1, 200 * MB, 0)
    assert pool.inline_ready_timeout_s == 45.0

    monkeypatch.setattr(sql_worker, "_POOL", None)
    pool = wb.get_pool()
    assert (pool._config["memory_limit"], pool._config["threads"]) == ("128MB", 1)
    assert pool._config["enable_external_access"] is False


def test_health_headers_tell_the_ui_about_the_demo(
    api_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = api_client.get("/api/health")
    assert not [name for name in plain.headers if name.startswith("x-statlens")]
    monkeypatch.setenv("STATLENS_DEMO", "1")
    monkeypatch.setenv("STATLENS_PROFILE", "small")
    demo = api_client.get("/api/health")
    assert demo.headers["x-statlens-demo"] == "1"
    assert demo.headers["x-statlens-max-upload-bytes"] == str(2 * MB)
    assert demo.json() == plain.json()


def test_health_computes_the_dataset_version_once_per_build(
    api_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []
    real = health.dataset_version
    monkeypatch.setattr(health, "_VERSIONS", {})
    monkeypatch.setattr(health, "dataset_version", lambda q: calls.append(1) or real(q))
    first = api_client.get("/api/health").json()
    assert api_client.get("/api/health").json() == first
    assert len(calls) == 1
    data_dir = Path(os.environ["STATLENS_DATA_DIR"])
    os.utime(data_dir / "novacart.duckdb", (1_000_000, 1_000_000))  # as after a rebuild
    assert api_client.get("/api/health").json() == first
    assert len(calls) == 2


# --- The built UI -----------------------------------------------------------------------------


def build_dist(root: Path) -> Path:
    dist = root / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<!doctype html><div id="root"></div>', encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    (dist / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (root / "secret.txt").write_text("outside the UI", encoding="utf-8")
    return dist


@pytest.fixture
def ui_client(tmp_path: Path) -> TestClient:
    api = FastAPI()
    api.include_router(health.router)
    serve_frontend(api, build_dist(tmp_path))
    return TestClient(api)


@pytest.mark.parametrize("path", ["/", "/index.html", "/stat-lab", "/a/deep/link"])
def test_ui_paths_answer_with_index_html(ui_client: TestClient, path: str) -> None:
    response = ui_client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-cache"
    assert 'id="root"' in response.text


def test_ui_files_are_served_and_hashed_assets_are_cached(ui_client: TestClient) -> None:
    asset = ui_client.get("/assets/index-abc123.js")
    assert asset.text == "console.log(1)"
    assert "immutable" in asset.headers["cache-control"]
    assert ui_client.get("/favicon.svg").text == "<svg/>"
    assert ui_client.head("/").status_code == 200


@pytest.mark.parametrize("path", ["/api", "/api/nope", "/assets/index-old.js"])
def test_unknown_api_and_asset_paths_stay_404(ui_client: TestClient, path: str) -> None:
    response = ui_client.get(path)
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")


@pytest.mark.parametrize("path", ["/..%2Fsecret.txt", "/%2E%2E/secret.txt", "/a%00b"])
def test_ui_never_serves_a_file_outside_its_folder(ui_client: TestClient, path: str) -> None:
    assert "outside the UI" not in ui_client.get(path).text


def test_serve_frontend_needs_a_built_ui(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="index.html"):
        serve_frontend(FastAPI(), tmp_path)


def test_the_default_app_serves_no_ui() -> None:
    assert TestClient(app).get("/").status_code == 404


def test_static_dir_wires_the_ui_into_the_real_app(tmp_path: Path, novacart_path: Path) -> None:
    """A fresh interpreter, because `STATIC_DIR` is read when `app.main` is imported."""
    shutil.copyfile(novacart_path, tmp_path / "novacart.duckdb")
    code = (
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "client = TestClient(app)\n"
        "assert 'id=\"root\"' in client.get('/').text\n"
        "assert client.get('/api/health').json()['status'] == 'ok'\n"
        "assert client.get('/api/datasets').json()[0]['id'] == 'novacart'\n"
        "assert client.get('/openapi.json').json()['info']['title'] == 'StatLens BI API'\n"
    )
    env = {
        **os.environ,
        "STATIC_DIR": str(build_dist(tmp_path)),
        "STATLENS_DATA_DIR": str(tmp_path),
    }
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
    )
    assert result.returncode == 0, result.stderr
