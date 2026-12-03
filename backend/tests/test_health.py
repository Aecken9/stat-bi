from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


def test_healthz_reports_ok_and_duckdb() -> None:
    client = TestClient(create_app(static_dir=Path("does-not-exist")))
    body = client.get("/healthz").json()
    assert body["status"] == "ok"
    assert body["duckdb_version"].startswith("v")


def test_spa_fallback_serves_index_and_blocks_traversal(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html>spa</html>")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    client = TestClient(create_app(static_dir=tmp_path))

    assert client.get("/workbench/abc").text == "<html>spa</html>"
    assert client.get("/favicon.svg").text == "<svg/>"
    assert client.get("/api/unknown").status_code == 404
    assert client.get("/..%2fpyproject.toml").text == "<html>spa</html>"
