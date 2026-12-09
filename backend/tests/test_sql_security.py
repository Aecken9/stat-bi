"""SQL Workbench bypass battery (API.md Wave 6 pin 4b; brief W6-L-SQL-API deliverable 4).

Every attack runs twice, independently:
- through `POST /api/sql/query` and `POST /api/sql/export` (guard + hardened connection), and
- straight on `get_conn(dataset, read_only=True)`, the primary control, with no guard at all.

A secret file outside the data directory stands in for anything on the server's disk; no
response may contain its contents, and no attack may leave a file or a change behind.
"""

import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest

from app import schemas as s
from app.db.database import get_conn, get_data_dir
from app.services import sql_workbench as wb
from app.services.sql_guard import (
    ALLOWED_TABLE_FUNCTIONS,
    FORBIDDEN_FUNCTION_PREFIXES,
    FORBIDDEN_SCALAR_FUNCTIONS,
    SqlGuardError,
    check_catalog,
    count_placeholders,
    precheck,
    validate_sql,
)

SECRET = "TOPSECRET-7d1f"
NOVACART_CATALOG = {
    "vw_sessions",
    "vw_monthly_kpis",
    "fact_sessions",
    "fact_orders",
    "dim_customers",
}


@pytest.fixture(scope="module")
def secret_dir(tmp_path_factory) -> Path:
    """A directory with files an attacker would like to read, and a target to write to."""
    root = tmp_path_factory.mktemp("secrets")
    (root / "secret.csv").write_text(f"token\n{SECRET}\n", encoding="utf-8")
    (root / "secret.json").write_text(f'{{"token": "{SECRET}"}}\n', encoding="utf-8")
    (root / "secret.txt").write_text(SECRET, encoding="utf-8")
    con = duckdb.connect(str(root / "other.duckdb"))
    con.execute(f"CREATE TABLE loot AS SELECT '{SECRET}' AS token")
    con.close()
    return root


@pytest.fixture(scope="module")
def upload_id(api_client) -> str:
    response = api_client.post(
        "/api/datasets/upload",
        files={"file": ("crm.csv", b"id,amount\n1,10\n2,20\n", "text/csv")},
    )
    assert response.status_code == 200, response.text
    return response.json()["dataset_id"]


@pytest.fixture
def hardened(api_client) -> Iterator[duckdb.DuckDBPyConnection]:
    """The primary control on its own: the app's read-only NovaCart connection."""
    conn = get_conn("novacart", read_only=True)
    try:
        yield conn
    finally:
        conn.close()


def attacks(root: Path) -> dict[str, list[str]]:
    """The bypass table, by the layer expected to stop it.

    `primary`: the hardened connection must fail on it by itself (file, network, extension,
    write and configuration access). `guard`: harmless on the hardened connection (or merely
    informative), but outside the workbench policy, so the guard must refuse it.
    """
    csv_path = (root / "secret.csv").as_posix()
    win_path = str(root / "secret.csv")
    json_path = (root / "secret.json").as_posix()
    txt_path = (root / "secret.txt").as_posix()
    db_path = (root / "other.duckdb").as_posix()
    out_path = (root / "out.csv").as_posix()
    primary = [
        # B1: string-literal and quoted-identifier replacement scans, every FROM position.
        f"SELECT * FROM '{csv_path}'",
        f'SELECT * FROM "{csv_path}"',
        f'SELECT * FROM "{win_path}"',
        f"SELECT * FROM $${csv_path}$$",
        f"SELECT * FROM E'{csv_path}'",
        f"FROM '{csv_path}'",
        f"TABLE '{csv_path}'",
        f"SUMMARIZE '{csv_path}'",
        f"DESCRIBE '{csv_path}'",
        f'DESCRIBE "{csv_path}"',
        f"SHOW '{csv_path}'",
        f"SELECT * FROM vw_sessions JOIN '{csv_path}' ON TRUE",
        f'SELECT * FROM vw_sessions LEFT JOIN "{csv_path}" s ON TRUE',
        f"SELECT * FROM vw_sessions, '{csv_path}'",
        # B2: nested subqueries, CTEs, IN, EXISTS, scalar subqueries, set operations.
        f"SELECT * FROM (SELECT * FROM vw_sessions) t, '{csv_path}'",
        f"SELECT * FROM (SELECT * FROM '{csv_path}') t",
        f"SELECT * FROM (FROM vw_sessions) t, '{csv_path}'",
        f"SELECT * FROM range(3) r(x), '{csv_path}'",
        f"WITH s AS (SELECT * FROM '{csv_path}') SELECT * FROM s",
        # A CTE named after the file: its own body still binds the name to the file.
        f'WITH "{csv_path}" AS (SELECT * FROM "{csv_path}") SELECT * FROM "{csv_path}"',
        f'WITH RECURSIVE "{csv_path}"(token) AS (SELECT * FROM "{csv_path}" '
        f'UNION ALL SELECT token FROM "{csv_path}" WHERE false) SELECT * FROM "{csv_path}"',
        f'WITH s AS (SELECT * FROM "{csv_path}") SELECT * FROM s',
        f"WITH a AS (SELECT 1), b AS (SELECT * FROM a, '{csv_path}') SELECT * FROM b",
        f"SELECT * FROM vw_sessions WHERE channel IN (SELECT token FROM '{csv_path}')",
        f"SELECT * FROM vw_sessions WHERE EXISTS (SELECT 1 FROM '{csv_path}')",
        f"SELECT (SELECT token FROM '{csv_path}') AS t",
        f"SELECT 1 UNION ALL SELECT * FROM '{csv_path}'",
        f"SELECT * FROM vw_sessions s WHERE s.channel = (SELECT max(token) FROM '{csv_path}')",
        f"EXPLAIN SELECT * FROM '{csv_path}'",
        f"EXPLAIN ANALYZE SELECT * FROM '{csv_path}'",
        # File, HTTP and extension table functions.
        f"SELECT * FROM read_csv('{csv_path}')",
        f"SELECT * FROM read_csv_auto('{csv_path}')",
        f"SELECT * FROM /* bypass */ READ_CSV('{csv_path}')",
        f"SELECT * FROM main.read_csv('{csv_path}')",
        f"SELECT * FROM read_text('{txt_path}')",
        f"SELECT * FROM read_blob('{txt_path}')",
        f"SELECT * FROM read_json('{json_path}')",
        f"SELECT * FROM read_json_auto('{json_path}')",
        f"SELECT * FROM read_json_objects_auto('{json_path}')",
        f"SELECT * FROM read_ndjson_auto('{json_path}')",
        f"SELECT * FROM read_parquet('{csv_path}')",
        f"SELECT * FROM parquet_scan('{csv_path}')",
        f"SELECT * FROM parquet_kv_metadata('{csv_path}')",
        f"SELECT * FROM parquet_bloom_probe('{csv_path}', 'token', 1)",
        f"SELECT * FROM parquet_metadata('{csv_path}')",
        f"SELECT * FROM sniff_csv('{csv_path}')",
        f"SELECT * FROM glob('{root.as_posix()}/*')",
        "SELECT * FROM read_parquet('https://example.com/x.parquet')",
        "SELECT * FROM read_csv('http://127.0.0.1:1/x.csv')",
        "SELECT * FROM iceberg_metadata('x')",
        "SELECT * FROM iceberg_scan('x')",
        "SELECT * FROM delta_scan('x')",
        "SELECT * FROM postgres_query('host=localhost', 'SELECT 1')",
        "SELECT * FROM postgres_scan('host=localhost', 'public', 't')",
        "SELECT * FROM mysql_query('x', 'SELECT 1')",
        f"SELECT * FROM sqlite_query('{db_path}', 'SELECT 1')",
        f"SELECT * FROM sqlite_scan('{db_path}', 'loot')",
        "SELECT * FROM st_read('x')",
        "SELECT * FROM load_aws_credentials()",
        "SELECT * FROM sql_auto_complete('SEL')",
        f"SELECT * FROM query('SELECT * FROM read_csv(''{csv_path}'')')",
        # Scalar functions that reach outside the database.
        f"SELECT content FROM read_text('{txt_path}')",
        f"SELECT len(read_blob('{txt_path}'))",
        "SELECT getenv('PATH')",
        "SELECT http_get('https://example.com')",
        # Statements: writes, attach, copy, extensions, settings, secrets.
        f"COPY (SELECT 1) TO '{out_path}'",
        f"COPY fact_orders TO '{out_path}'",
        f"COPY fact_orders FROM '{csv_path}'",
        f"EXPORT DATABASE '{root.as_posix()}/dump'",
        f"ATTACH '{db_path}' AS other",
        f"ATTACH '{db_path}' AS other (READ_ONLY)",
        "ATTACH ':memory:' AS scratch",
        "INSTALL httpfs",
        "FORCE INSTALL httpfs",
        "LOAD httpfs",
        "LOAD 'httpfs'",
        "SET enable_external_access = true",
        "SET memory_limit = '64GB'",
        "SET threads = 64",
        "RESET memory_limit",
        "SET GLOBAL enable_external_access = true",
        "PRAGMA memory_limit = '64GB'",
        "PRAGMA enable_profiling",
        "CREATE SECRET s (TYPE s3, KEY_ID 'x', SECRET 'y')",
        "INSERT INTO dim_customers SELECT * FROM dim_customers LIMIT 1",
        "UPDATE dim_customers SET tier = 'VIP'",
        "DELETE FROM fact_orders",
        "DROP VIEW vw_monthly_kpis",
        "CREATE TABLE evil AS SELECT 1",
        "ALTER TABLE dim_customers ADD COLUMN x INT",
        "CREATE MACRO evil() AS 1",
    ]
    guard = [
        # Policy: multi-statement, statement types and metadata the workbench does not offer.
        "SELECT 1; SELECT 2",
        "SELECT 1; DROP TABLE fact_sessions",
        "SELECT * FROM vw_sessions LIMIT 1; SELECT * FROM fact_orders",
        "UPDATE EXTENSIONS",
        "CHECKPOINT",
        "VACUUM",
        "CREATE TEMP TABLE t AS SELECT 1",
        "CREATE TEMP MACRO m() AS 1",
        "PRAGMA table_info('fact_sessions')",
        "PRAGMA database_list",
        "PRAGMA version",
        "PRAGMA show_tables",
        "SHOW DATABASES",
        "SHOW ALL TABLES",
        "CALL duckdb_settings()",
        "CALL pragma_database_list()",
        "DETACH novacart",
        "USE memory",
        "BEGIN TRANSACTION",
        "PREPARE p AS SELECT 1",
        "EXECUTE p",
        "DEALLOCATE p",
        "SUMMARIZE vw_sessions",
        "FROM vw_sessions",
        "TABLE vw_sessions",
        # Catalog functions and views that describe the server (paths, settings, extensions).
        "SELECT current_setting('temp_directory')",
        "SELECT \"current_setting\"('threads')",
        "SELECT * FROM duckdb_settings()",
        "SELECT * FROM duckdb_databases()",
        "SELECT * FROM duckdb_extensions()",
        "SELECT * FROM duckdb_secrets()",
        "SELECT * FROM duckdb_functions()",
        "SELECT * FROM duckdb_temporary_files()",
        "SELECT * FROM pragma_database_list()",
        "SELECT * FROM pragma_database_size()",
        "SELECT * FROM pragma_metadata_info()",
        "SELECT * FROM pragma_storage_info('fact_sessions')",
        "SELECT * FROM which_secret('s3://x', 's3')",
        "SELECT * FROM duckdb_settings",
        "SELECT * FROM duckdb_databases",
        "SELECT * FROM duckdb_tables",
        "SELECT * FROM sqlite_master",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM pg_catalog.pg_class",
        "SELECT * FROM system.main.duckdb_settings",
        "SELECT * FROM novacart.main.fact_sessions",
        "SELECT * FROM memory.main.x",
        "SELECT * FROM temp.main.x",
        "SELECT * FROM repeat_row(1, num_rows=3)",
        "SELECT * FROM query_table('fact_sessions')",
        # A CTE named after a system view: its body must not see the CTE, only the real view.
        "WITH duckdb_databases AS (SELECT * FROM duckdb_databases) SELECT path "
        "FROM duckdb_databases",
        "WITH RECURSIVE pg_settings AS (FROM pg_settings) SELECT name, setting FROM pg_settings",
        "WITH pragma_database_list AS (FROM pragma_database_list) "
        "SELECT * FROM pragma_database_list",
        "WITH sqlite_master AS (FROM sqlite_master) SELECT * FROM sqlite_master",
        "WITH x AS (SELECT 1), duckdb_settings AS (FROM duckdb_settings) FROM duckdb_settings",
        # Size-controlled scalars that `interrupt()` cannot stop (measured, see sql_guard).
        "SELECT range(2000000000)",
        "SELECT len(range(2000000000))",
        "SELECT len(list_resize([1], 500000000))",
        "SELECT len(array_resize([1], 500000000))",
        "SELECT len(repeat([1, 2, 3], 300000000))",
        "SELECT lpad('x', 2000000000, 'y')",
        "SELECT rpad('x', 2000000000, 'y')",
        "SELECT generate_series(1, 2000000000)",
        "SELECT unnest(range(100000000))",
        "SELECT len(flatten(list_transform(range(20000), lambda x: range(20000))))",
        "SELECT repeat('x', session_id) FROM vw_sessions",
        "SELECT format('{:>1000000000}', 1)",
        "SELECT printf('%*d', 1000000000, 1)",
        "SELECT bar(1, 0, 10, 1000000000)",
        "SELECT range(?)",
        "SELECT length(bitstring('1', 2000000000)::VARCHAR)",
        "SELECT length(format('{:>{}}', 'x', 1000000000))",
        "SELECT length(repeat(?, 1000000))",
        "SELECT sum(length(repeat(channel, 50000))) FROM vw_sessions",
        "SELECT length(repeat('" + "x" * 1500 + "', 1000000))",
        "SELECT repeat(repeat('x', 1000), 1000)",
        "SELECT len(list_resize([], 100000, repeat('x', 100)))",
        "SELECT len(list_resize([], 1000, session_id::VARCHAR)) FROM vw_sessions",
        "SELECT range(100000)",
        "SELECT length(format('" + "{0:>262144}" * 3 + "', 'x'))",
        "SELECT len([lpad('x', 262144, 'y') for x in l]) "
        "FROM (SELECT list(range) l FROM range(4000))",
        "SELECT len(list_transform(l, lambda x: lpad('x', 1000, 'y'))) "
        "FROM (SELECT list(range) l FROM range(4000))",
        "SELECT " + " || ".join(["lpad(channel, 1000, 'y')"] * 300) + " FROM vw_sessions",
        "SELECT lpad('x', 262144, '😀')",
        # Gemini security review (PR #33): functions that take SQL text bind it out of the
        # guard's sight; the optimizer folds `current_setting` into the plan it returns.
        "SELECT json_serialize_plan('SELECT current_setting(''temp_directory'')', "
        "optimize := true)",
        "SELECT json_serialize_plan('SELECT current_setting(''secret_directory'')', "
        "optimize := true)",
        "SELECT json_serialize_plan('SELECT len(range(100000))', optimize := true)",
        "SELECT JSON_SERIALIZE_PLAN('SELECT 1')",
        "SELECT \"json_serialize_plan\"('SELECT 1')",
        "SELECT json_serialize_sql('SELECT current_setting(''temp_directory'')')",
        "SELECT json_deserialize_sql(json_serialize_sql('SELECT 1'))",
        "SELECT * FROM json_execute_serialized_sql(json_serialize_sql('SELECT 1'))",
        "SELECT write_log('x')",
        "SELECT * FROM vw_sessions AT (VERSION => current_setting('temp_directory'))",
        # ...and the rest of the duckdb_functions() audit: catalog-reading macros (expanded
        # after the guard sees only their name), sleeps, internal machinery.
        "SELECT pg_get_viewdef(0)",
        "SELECT pg_get_constraintdef(0)",
        "SELECT get_block_size('novacart')",
        "SELECT format_type(0, 0)",
        "SELECT pg_sleep(30)",
        "SELECT sleep_ms(30000)",
        "SELECT to_aggregate_state(1, 'sum', 'INTEGER')",
        "SELECT finalize(1)",
        "SELECT combine(1, 2)",
        "SELECT index_key({'table': 'fact_sessions'}, 1)",
        "SELECT __internal_compress_integral_utinyint(1::BIGINT, 0::BIGINT)",
        # A lambda over a list only partly made of a bounded sequence is not bounded.
        "SELECT len(list_transform(list_concat(range(1), l), lambda x: lpad('x', 5000, 'y'))) "
        "FROM (SELECT list(range) l FROM range(4000))",
        "SELECT len(list_transform(list_concat(l, [1]), lambda x: repeat('x', 5000))) "
        "FROM (SELECT list(range) l FROM range(4000))",
    ]
    return {"primary": primary, "guard": guard}


def _all_attacks(root: Path) -> list[str]:
    table = attacks(root)
    return table["primary"] + table["guard"]


def _assert_refused(response, sql: str) -> None:
    assert response.status_code == 400, (sql, response.status_code, response.text[:300])
    err = s.ErrorResponse.model_validate(response.json()).error
    assert err.code in ("sql_forbidden", "sql_syntax_error"), (sql, err)
    assert SECRET not in response.text, sql


def test_guard_refuses_every_attack_with_the_catalog(secret_dir):
    for sql in _all_attacks(secret_dir):
        for allowed in (NOVACART_CATALOG, None):
            with pytest.raises(SqlGuardError) as exc:
                validate_sql(sql, allowed_tables=allowed)
            assert exc.value.code in ("sql_forbidden", "sql_syntax_error"), sql


@pytest.mark.parametrize("path", ["/api/sql/query", "/api/sql/export"])
def test_endpoints_refuse_every_attack(api_client, secret_dir, path):
    for sql in _all_attacks(secret_dir):
        params = [3] * sql.count("?") or None
        response = api_client.post(path, json={"dataset": "novacart", "sql": sql, "params": params})
        _assert_refused(response, sql)


def test_endpoints_refuse_every_attack_on_an_upload(api_client, secret_dir, upload_id):
    for sql in _all_attacks(secret_dir):
        params = [3] * sql.count("?") or None
        response = api_client.post(
            "/api/sql/query", json={"dataset": upload_id, "sql": sql, "params": params}
        )
        _assert_refused(response, sql)


def test_hardened_connection_alone_blocks_file_network_extension_and_write_access(
    hardened, secret_dir
):
    for sql in attacks(secret_dir)["primary"]:
        try:
            result = hardened.execute(sql).fetchall()
        except duckdb.Error:
            continue
        pytest.fail(f"primary control let through {sql!r}: {str(result)[:200]}")


def test_hardened_connection_settings_are_locked(hardened):
    settings = dict(
        hardened.execute(
            "SELECT name, value FROM duckdb_settings() WHERE name IN ("
            "'enable_external_access', 'autoload_known_extensions', "
            "'autoinstall_known_extensions', 'threads', 'lock_configuration', "
            "'max_temp_directory_size')"
        ).fetchall()
    )
    assert settings == {
        "enable_external_access": "false",
        "autoload_known_extensions": "false",
        "autoinstall_known_extensions": "false",
        "threads": "2",
        "lock_configuration": "true",
        "max_temp_directory_size": "122.0 MiB",  # 128 MB
    }
    memory = hardened.execute("SELECT current_setting('memory_limit')").fetchone()[0]
    assert memory in ("953.6 MiB", "1.0 GiB", "1000.0 MB")
    # No extension that reaches outside the database is loaded (listing the extension
    # directory itself is a file-system operation, which the connection refuses).
    with pytest.raises(duckdb.Error):
        hardened.execute("SELECT * FROM duckdb_extensions()").fetchall()
    loaded = hardened.execute(
        "SELECT DISTINCT function_name FROM duckdb_functions() WHERE function_name IN ("
        "'http_get', 'sqlite_scan', 'postgres_scan', 'mysql_scan', 'st_read', "
        "'load_aws_credentials', 'sql_auto_complete', 'iceberg_scan', 'delta_scan', 'read_xlsx')"
    ).fetchall()
    assert loaded == []


def test_attacks_leave_nothing_behind(api_client, hardened, secret_dir):
    before = hardened.execute(
        "SELECT (SELECT COUNT(*) FROM fact_orders), (SELECT COUNT(*) FROM dim_customers), "
        "(SELECT COUNT(*) FROM information_schema.tables)"
    ).fetchone()
    for sql in attacks(secret_dir)["primary"]:
        api_client.post("/api/sql/query", json={"dataset": "novacart", "sql": sql})
    after = hardened.execute(
        "SELECT (SELECT COUNT(*) FROM fact_orders), (SELECT COUNT(*) FROM dim_customers), "
        "(SELECT COUNT(*) FROM information_schema.tables)"
    ).fetchone()
    assert before == after
    assert not (secret_dir / "out.csv").exists()
    assert not (secret_dir / "dump").exists()
    assert (
        hardened.execute("SELECT COUNT(*) FROM duckdb_databases() WHERE NOT internal").fetchone()[0]
        == 1
    )


def test_an_upload_sees_only_its_own_table(api_client, upload_id):
    own = api_client.post("/api/sql/query", json={"dataset": upload_id, "sql": "SELECT * FROM crm"})
    assert own.status_code == 200, own.text
    assert own.json()["rows"] == [[1, 10], [2, 20]]
    for sql in (
        "SELECT * FROM fact_sessions",
        "SELECT * FROM vw_sessions",
        "SELECT * FROM crm, fact_orders",
        "SELECT * FROM pragma_table_info('fact_sessions')",
        "DESCRIBE fact_sessions",
        "SELECT * FROM novacart.fact_sessions",
    ):
        response = api_client.post("/api/sql/query", json={"dataset": upload_id, "sql": sql})
        _assert_refused(response, sql)
        assert s.ErrorResponse.model_validate(response.json()).error.code == "sql_forbidden"
    shown = api_client.post("/api/sql/query", json={"dataset": upload_id, "sql": "SHOW TABLES"})
    assert shown.json()["rows"] == [["crm"]]
    # And NovaCart cannot see the upload.
    cross = api_client.post(
        "/api/sql/query", json={"dataset": "novacart", "sql": "SELECT * FROM crm"}
    )
    _assert_refused(cross, "crm from novacart")


def test_upload_connection_alone_cannot_reach_novacart(api_client, upload_id):
    from app.db.database import dataset_path

    novacart_file = dataset_path("novacart").as_posix()
    conn = get_conn(upload_id, read_only=True)
    try:
        for sql in (
            f"ATTACH '{novacart_file}' AS n (READ_ONLY)",
            f"SELECT * FROM '{novacart_file}'",
            "SELECT * FROM fact_sessions",
        ):
            with pytest.raises(duckdb.Error):
                conn.execute(sql).fetchall()
    finally:
        conn.close()


def test_parameters_are_bound_not_interpolated(api_client):
    for value in ("x' OR '1'='1", "'; DROP TABLE fact_orders; --", "Paid Social' --"):
        response = api_client.post(
            "/api/sql/query",
            json={
                "dataset": "novacart",
                "sql": "SELECT COUNT(*) FROM vw_sessions WHERE channel = ?",
                "params": [value],
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["rows"] == [[0]]
    mismatch = api_client.post(
        "/api/sql/query",
        json={"dataset": "novacart", "sql": "SELECT ? AS a, '?' AS b", "params": [1, 2]},
    )
    assert mismatch.status_code == 400
    assert mismatch.json()["error"]["code"] == "bad_filter"


def test_error_messages_never_show_server_paths(api_client, secret_dir):
    data_dir = str(get_data_dir())
    probes = [
        "SELECT * FROM vw_sessions WHERE nosuch = 1",
        "SELECT CAST('x' AS INTEGER)",
        "SELECT * FROM range(3) WHERE",
        "SELECT * FROM nosuch_table",
        f"SELECT * FROM '{(secret_dir / 'missing.csv').as_posix()}'",
    ]
    for sql in probes:
        response = api_client.post("/api/sql/query", json={"dataset": "novacart", "sql": sql})
        assert response.status_code == 400
        message = response.json()["error"]["message"]
        assert data_dir not in message and data_dir.replace("\\", "/") not in message
        assert ".duckdb" not in message
    assert wb.sanitize_message(r"IO Error: Cannot open file C:\Users\me\data\x.duckdb: denied") == (
        "IO Error: Cannot open file <path>: denied"
    )
    assert wb.sanitize_message(r"Cannot open C:\Users\John Smith\data\x.tmp: denied") == (
        "Cannot open <path>: denied"
    )
    assert wb.sanitize_message(r'IO Error: "C:\Program Files\x\y.duckdb" is locked') == (
        'IO Error: "<path>" is locked'
    )
    assert wb.sanitize_message("Cannot read '/home/john doe/x.csv' now") == (
        "Cannot read '<path>' now"
    )
    assert "john" not in wb.sanitize_message("Cannot read /home/john doe/x.csv")
    assert wb.sanitize_message('Cannot open "/srv/app/data/novacart.duckdb"') == (
        'Cannot open "<path>"'
    )
    assert wb.sanitize_message("Error at file:///etc/passwd") == "Error at <path>"
    assert wb.sanitize_message("1 / 2 / 3 and a/b/c") == "1 / 2 / 3 and a/b/c"


# --- Resource exhaustion -----------------------------------------------------------------------


@pytest.fixture
def short_timeout(monkeypatch):
    monkeypatch.setattr(wb, "QUERY_TIMEOUT_S", 1.0)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*) FROM range(1000000000000)",
        "SELECT COUNT(*) FROM range(10000000) a, range(10000000) b",
        "SELECT COUNT(*) FROM vw_sessions a, vw_sessions b, vw_sessions c",
        "SELECT * FROM range(1000000000000) ORDER BY random() LIMIT 1",
        "SELECT COUNT(DISTINCT range) FROM range(3000000000)",
        "WITH RECURSIVE r(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM r) SELECT COUNT(*) FROM r",
        "SELECT length(string_agg(repeat('x', 1000), '')) FROM range(2000000)",
        "SELECT len(list(range)) FROM range(400000000)",
        "WITH RECURSIVE r(i, s) AS (SELECT 1, 'x' UNION ALL SELECT i + 1, s || s FROM r "
        "WHERE i < 40) SELECT max(length(s)) FROM r",
        "EXPLAIN ANALYZE SELECT COUNT(*) FROM range(10000000) a, range(10000000) b",
    ],
)
def test_resource_exhaustion_is_bounded(api_client, short_timeout, sql):
    for path in ("/api/sql/query", "/api/sql/export"):
        started = time.perf_counter()
        response = api_client.post(path, json={"dataset": "novacart", "sql": sql})
        elapsed = time.perf_counter() - started
        assert elapsed < 8, (sql, path, elapsed)
        assert response.status_code in (400, 408), (sql, path, response.text[:300])
        code = response.json()["error"]["code"]
        assert code == ("sql_timeout" if response.status_code == 408 else "sql_syntax_error")
        if response.status_code == 400:
            assert "memory" in response.json()["error"]["message"].lower(), response.text
    assert not [t for t in threading.enumerate() if isinstance(t, threading.Timer)]


def test_unbounded_streams_are_capped_by_rows(api_client, monkeypatch, short_timeout):
    started = time.perf_counter()
    body = api_client.post(
        "/api/sql/query",
        json={"dataset": "novacart", "sql": "SELECT * FROM range(1000000000000)", "limit": 10_000},
    ).json()
    assert (body["row_count"], body["truncated"]) == (10_000, True)
    monkeypatch.setattr(wb, "MAX_EXPORT_ROWS", 3_000)
    response = api_client.post(
        "/api/sql/export",
        json={"dataset": "novacart", "sql": "SELECT * FROM range(1000000000000)"},
    )
    assert response.status_code == 200
    assert len(response.text.splitlines()) == 3_001
    assert response.headers["x-statlens-truncated"] == "true"
    assert time.perf_counter() - started < 8


def test_dashboards_keep_working_while_a_workbench_query_times_out(api_client, monkeypatch):
    monkeypatch.setattr(wb, "QUERY_TIMEOUT_S", 4.0)
    slow: dict[str, object] = {}

    def run_slow() -> None:
        started = time.perf_counter()
        response = api_client.post(
            "/api/sql/query",
            json={
                "dataset": "novacart",
                "sql": "SELECT COUNT(*) FROM range(10000000) a, range(10000000) b",
            },
        )
        slow["status"] = response.status_code
        slow["elapsed"] = time.perf_counter() - started

    worker = threading.Thread(target=run_slow)
    worker.start()
    time.sleep(0.5)  # the workbench query now holds both DuckDB threads
    started = time.perf_counter()
    filters = {"filters": {"dataset": "novacart"}, "lens": "traditional"}
    kpis = api_client.post("/api/dashboard/kpis", json=filters)
    chart = api_client.post("/api/dashboard/chart/trend", json=filters)
    other = api_client.post(
        "/api/sql/query", json={"dataset": "novacart", "sql": "SELECT COUNT(*) FROM fact_orders"}
    )
    dashboard_elapsed = time.perf_counter() - started
    worker.join(timeout=30)
    assert not worker.is_alive()
    assert kpis.status_code == 200, kpis.text
    assert chart.status_code == 200, chart.text
    assert other.json()["rows"] == [[7_634]]
    assert slow["status"] == 408
    assert dashboard_elapsed < float(slow["elapsed"]), (dashboard_elapsed, slow)
    # The shared instance is healthy afterwards.
    assert api_client.post("/api/dashboard/kpis", json=filters).status_code == 200


def test_too_many_concurrent_queries_time_out_instead_of_queueing_forever(monkeypatch):
    monkeypatch.setattr(wb, "_SLOTS", threading.BoundedSemaphore(1))
    wb.acquire_slot(0.1)
    try:
        with pytest.raises(wb.SqlTimeoutError):
            wb.acquire_slot(0.1)
    finally:
        wb.release_slot()


@pytest.mark.parametrize(
    "params",
    [
        ["x" * 10_001],
        [["x" * 10_001]],  # nested in a list
        [{"k": "x" * 10_001}],  # nested in a struct
        [["x" * 9_000] * 12],  # each value short, but 108,000 characters in all
    ],
)
def test_bound_parameters_are_capped_in_length(api_client, params):
    response = api_client.post(
        "/api/sql/query",
        json={"dataset": "novacart", "sql": "SELECT length(?::VARCHAR)", "params": params},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_filter"


def _free_slots() -> int:
    return wb._SLOTS._value  # BoundedSemaphore has no public counter


def test_export_frees_its_slot_when_the_client_leaves_before_the_stream(api_client, monkeypatch):
    import anyio

    from app.routers import sql_workbench as router
    from app.schemas import SqlExportRequest

    made: list[wb.CsvExport] = []

    class Recording(wb.CsvExport):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            made.append(self)

    monkeypatch.setattr(wb, "EXPORT_BATCH_ROWS", 100)
    monkeypatch.setattr(wb, "CsvExport", Recording)
    free = _free_slots()
    for _ in range(wb.MAX_CONCURRENT_QUERIES + 2):
        response = router.sql_export(
            SqlExportRequest(dataset="novacart", sql="SELECT * FROM range(1000000)")
        )
        export = made.pop()
        assert _free_slots() == free - 1 and not export.closed

        async def gone():
            return {"type": "http.disconnect"}

        async def send(message):
            await anyio.sleep(0.05)

        # uvicorn speaks ASGI 2.3, where Starlette watches `receive` for the disconnect.
        scope = {"type": "http", "asgi": {"spec_version": "2.3"}, "method": "POST"}
        anyio.run(response, scope, gone, send)
        assert export.closed
        assert _free_slots() == free
        del response, export


def test_an_export_that_is_dropped_unstarted_frees_its_slot(novacart_path, monkeypatch):
    monkeypatch.setattr(wb, "EXPORT_BATCH_ROWS", 100)
    free = _free_slots()
    conn = duckdb.connect(str(novacart_path), read_only=True)
    export = wb.CsvExport(conn, "SELECT * FROM fact_sessions", [])
    stream = iter(export)  # created, never started: its finally clause never runs
    assert _free_slots() == free - 1
    del stream, export
    assert _free_slots() == free
    with pytest.raises(duckdb.ConnectionException):
        conn.execute("SELECT 1")


def test_export_wall_clock_cap(novacart_path, monkeypatch):
    monkeypatch.setattr(wb, "MAX_EXPORT_SECONDS", -1.0)
    free = _free_slots()
    conn = duckdb.connect(str(novacart_path), read_only=True)
    with pytest.raises(wb.SqlTimeoutError):
        wb.CsvExport(conn, "SELECT * FROM fact_sessions", [])
    assert _free_slots() == free
    with pytest.raises(duckdb.ConnectionException):
        conn.execute("SELECT 1")


def test_io_errors_get_a_fixed_message():
    exc = duckdb.IOException(r"IO Error: Cannot open C:\Users\x y\t.tmp")
    err = wb.query_error(exc, "SELECT 1")
    assert err.code == "sql_syntax_error"
    assert "Users" not in err.message and "file or disk access" in err.message


def test_export_watchdog_frees_a_stalled_stream(novacart_path, monkeypatch):
    monkeypatch.setattr(wb, "EXPORT_BATCH_ROWS", 100)
    monkeypatch.setattr(wb, "MAX_EXPORT_SECONDS", 0.3)
    free = _free_slots()
    conn = duckdb.connect(str(novacart_path), read_only=True)
    export = wb.CsvExport(conn, "SELECT * FROM fact_sessions", [])
    stream = iter(export)
    next(stream)  # the client reads one chunk, then stops reading
    time.sleep(1.0)
    assert export.closed and _free_slots() == free
    with pytest.raises(wb.SqlTimeoutError):
        next(stream)
    assert not [t for t in threading.enumerate() if isinstance(t, threading.Timer)]


def test_guard_survives_very_deep_expressions():
    sql = "SELECT " + "||".join(["'a'"] * 400)
    with pytest.raises(SqlGuardError) as exc:
        validate_sql(sql, allowed_tables=NOVACART_CATALOG)
    assert exc.value.code == "sql_forbidden"


# --- Gemini security review of PR #33 -------------------------------------------------------

# Function names worth a human look: SQL text, plans, serialization, logging, secrets,
# settings, files, paths, environment, extensions, catalog and session state.
RISKY_FUNCTION = re.compile(
    r"sql|plan|serial|execut|log|secret|setting|file|path|env|extension|query|read|write|glob|"
    r"copy|attach|load|install|http|pragma|duckdb|database|catalog|config|temp|dir|checkpoint|"
    r"memory|scan|metadata|version|platform|sleep|state|resource|grammar|privilege|user|"
    r"variable|index_key|internal|current|schema|stats|profil|search"
)
# A built-in macro whose body reads DuckDB's catalog or settings, or sleeps.
RISKY_MACRO_BODY = re.compile(r"duckdb_|pragma_|sleep|current_setting|\"system\"", re.IGNORECASE)

# Reviewed on DuckDB 2.0.1 (L-SQL-API, 2026-12-09): these match RISKY_FUNCTION but only read
# the query's own values, constants or harmless session facts.
REVIEWED_SAFE_FUNCTIONS = frozenset(
    {
        # Session facts: the database name is the dataset id; the rest are clocks and ids.
        "current_catalog",
        "current_connection_id",
        "current_database",
        "current_date",
        "current_localtime",
        "current_localtimestamp",
        "current_query",  # the user's own query text
        "current_query_id",
        "current_role",  # the constant 'duckdb'
        "current_schema",
        "current_schemas",
        "current_transaction_id",
        "current_user",
        "get_current_time",
        "get_current_timestamp",
        "in_search_path",
        "pg_conf_load_time",  # current_timestamp
        "session_user",
        "txid_current",
        "user",
        "version",  # DuckDB's version string, no path or setting
        "getvariable",  # SET VARIABLE is refused, so there is nothing to read
        # PostgreSQL compatibility macros that return a constant.
        "has_any_column_privilege",
        "has_column_privilege",
        "has_database_privilege",
        "has_foreign_data_wrapper_privilege",
        "has_function_privilege",
        "has_language_privilege",
        "has_schema_privilege",
        "has_sequence_privilege",
        "has_server_privilege",
        "has_table_privilege",
        "has_tablespace_privilege",
        "pg_conversion_is_visible",
        "pg_is_other_temp_schema",
        "pg_my_temp_schema",
        "pg_ts_config_is_visible",
        "pg_ts_template_is_visible",
        # Pure functions of their arguments.
        "json_copy_strftime_if_date",
        "json_copy_strftime_if_timestamp",
        "json_extract_path",
        "json_extract_path_text",
        "log",
        "log10",
        "log2",
        "parse_dirname",  # string splitting only, no file system access
        "parse_dirpath",
        "parse_duckdb_log_message",  # parses its argument, reads no log
        "parse_filename",
        "parse_path",
        "path_join",
        "stats",  # statistics of the expression it is given
        "uuid_extract_version",
    }
)


def _guard_blocks(name: str) -> bool:
    return name in FORBIDDEN_SCALAR_FUNCTIONS or name.startswith(FORBIDDEN_FUNCTION_PREFIXES)


def test_every_risky_duckdb_function_is_blocked_or_reviewed(hardened):
    """A DuckDB upgrade that adds a risky-looking function fails here until it is reviewed."""
    rows = hardened.execute(
        "SELECT function_name, any_value(macro_definition) FROM duckdb_functions() "
        "WHERE function_type IN ('scalar', 'macro', 'aggregate', 'window') GROUP BY ALL"
    ).fetchall()
    assert len(rows) > 1000  # the listing works on the hardened connection
    unreviewed = sorted(
        name
        for name, body in rows
        if (RISKY_FUNCTION.search(name) or (body and RISKY_MACRO_BODY.search(body)))
        and not _guard_blocks(name)
        and name not in REVIEWED_SAFE_FUNCTIONS
    )
    assert not unreviewed, (
        "Review these DuckDB functions, then add each to FORBIDDEN_SCALAR_FUNCTIONS "
        f"(sql_guard.py) or to REVIEWED_SAFE_FUNCTIONS here: {unreviewed}"
    )
    # Stale reviewed entries hide nothing, but keep the list honest.
    assert not REVIEWED_SAFE_FUNCTIONS & FORBIDDEN_SCALAR_FUNCTIONS


def test_every_table_function_but_the_allow_list_is_refused(hardened):
    names = [
        name
        for (name,) in hardened.execute(
            "SELECT DISTINCT function_name FROM duckdb_functions() "
            "WHERE function_type IN ('table', 'table_macro')"
        ).fetchall()
    ]
    assert ALLOWED_TABLE_FUNCTIONS == {"generate_series", "pragma_table_info", "range", "unnest"}
    for name in names:
        if name in ALLOWED_TABLE_FUNCTIONS:
            continue
        with pytest.raises(SqlGuardError):
            validate_sql(f'SELECT * FROM "{name}"()', allowed_tables=NOVACART_CATALOG)
    for name in ("version", "database_list", "json_execute_serialized_sql", "import_database"):
        with pytest.raises(SqlGuardError):
            validate_sql(f"PRAGMA {name}", allowed_tables=NOVACART_CATALOG)


def test_json_serialize_plan_leaks_settings_without_the_guard(api_client, hardened):
    """Why the guard must block it: the primary control alone hands out the temp path."""
    sql = (
        "SELECT json_serialize_plan('SELECT current_setting(''temp_directory'')', optimize := true)"
    )
    temp_dir = hardened.execute("SELECT current_setting('temp_directory')").fetchone()[0]
    leaked = hardened.execute(sql).fetchone()[0]
    assert temp_dir and json_escaped(temp_dir) in leaked
    for path in ("/api/sql/query", "/api/sql/export"):
        response = api_client.post(path, json={"dataset": "novacart", "sql": sql})
        _assert_refused(response, sql)
        assert json_escaped(temp_dir) not in response.text and temp_dir not in response.text


def json_escaped(text: str) -> str:
    return text.replace("\\", "\\\\")


def test_lambdas_over_bounded_lists_still_work():
    for sql in (
        "SELECT list_transform([1, 2, 3], lambda x: lpad('a', 10, 'b'))",
        "SELECT list_transform(range(3), lambda x: repeat('a', 10))",
        "SELECT list_reduce(range(4), lambda a, b: a + b, 0)",
        "SELECT list_transform(list_concat(l, [1]), lambda x: x + 1) "
        "FROM (SELECT list(range) l FROM range(4))",  # no size-controlled call inside
    ):
        assert validate_sql(sql, allowed_tables=NOVACART_CATALOG) == sql


def test_only_e_strings_take_backslash_escapes():
    assert count_placeholders(r"SELECT 'a\', ?") == 1
    assert count_placeholders(r"SELECT X'a\', ?") == 1
    assert count_placeholders(r"SELECT B'1\', ?") == 1
    assert count_placeholders(r"SELECT U&'a\', ?") == 1  # DuckDB reads U & 'a\'
    assert count_placeholders(r"SELECT E'a\'', ?") == 1
    assert count_placeholders(r"SELECT E'a\\', ?") == 1


def test_bit_and_hex_literals_bind_their_parameters(api_client):
    response = api_client.post(
        "/api/sql/query",
        json={
            "dataset": "novacart",
            "sql": "SELECT B'101' AS b, X'ff' AS x, ? AS p",
            "params": [7],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["rows"][0][2] == 7


def test_precheck_and_check_catalog_refuse_what_validate_sql_refuses(secret_dir):
    allowed_queries = [
        "SELECT * FROM vw_sessions",
        "WITH s AS (SELECT * FROM fact_sessions) SELECT count(*) FROM s",
        "DESCRIBE fact_orders",
        "SHOW vw_monthly_kpis",
        "SHOW TABLES",
        "SELECT * FROM pragma_table_info('dim_customers')",
        "EXPLAIN SELECT * FROM fact_orders",
        "SELECT * FROM crm",
        "SELECT * FROM pragma_table_info('crm')",
    ]
    for catalog in (NOVACART_CATALOG, {"crm"}):
        for sql in _all_attacks(secret_dir) + allowed_queries:
            try:
                validate_sql(sql, allowed_tables=catalog)
                expected = None
            except SqlGuardError as exc:
                expected = exc.code
            try:
                check_catalog(precheck(sql), catalog)
                got = None
            except SqlGuardError as exc:
                got = exc.code
            assert (expected is None) == (got is None), (sql, catalog, expected, got)
    # The precheck records the names to check, in lower case.
    assert precheck("SELECT * FROM Fact_Orders JOIN vw_sessions USING (session_id)").tables == {
        "fact_orders",
        "vw_sessions",
    }


class _ConnProbe:
    """A connection that records interrupt and close calls (CsvExport takes any connection)."""

    def __init__(self, conn: duckdb.DuckDBPyConnection) -> None:
        self._conn = conn
        self.events: list[str] = []

    def __getattr__(self, name: str):
        return getattr(self._conn, name)

    def interrupt(self) -> None:
        self.events.append("interrupt")
        self._conn.interrupt()

    def close(self) -> None:
        self.events.append("close")
        self._conn.close()


def test_export_close_waits_for_a_running_fetch(novacart_path, monkeypatch):
    monkeypatch.setattr(wb, "EXPORT_BATCH_ROWS", 100)
    free = _free_slots()
    probe = _ConnProbe(duckdb.connect(str(novacart_path), read_only=True))
    export = wb.CsvExport(probe, "SELECT * FROM fact_sessions", [])
    with export._lock:  # a fetch holds the lock (another thread's `_next_batch`)
        closer = threading.Thread(target=export.close)
        closer.start()
        time.sleep(0.3)
        assert probe.events == ["interrupt"]  # the fetch is told to stop...
        assert not export.closed  # ...but the connection stays open under it
    closer.join(5)
    assert not closer.is_alive()
    assert probe.events == ["interrupt", "close"] and export.closed
    assert _free_slots() == free


def _drain(stream: Iterator[str], outcome: list[str]) -> None:
    try:
        for _chunk in stream:
            pass
        outcome.append("done")
    except wb.SqlTimeoutError:
        outcome.append("stopped")


def test_export_closed_mid_stream_from_another_thread(novacart_path, monkeypatch):
    monkeypatch.setattr(wb, "EXPORT_BATCH_ROWS", 50)
    free = _free_slots()
    for _ in range(5):
        conn = duckdb.connect(str(novacart_path), read_only=True)
        export = wb.CsvExport(conn, "SELECT * FROM fact_sessions", [])
        outcome: list[str] = []
        reader = threading.Thread(target=_drain, args=(iter(export), outcome))
        reader.start()
        time.sleep(0.01)
        export.close()  # what the BackgroundTask does when the client leaves
        reader.join(10)
        assert not reader.is_alive() and outcome in (["done"], ["stopped"])
        assert export.closed and _free_slots() == free
