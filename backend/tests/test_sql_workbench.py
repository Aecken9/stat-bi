"""SQL Workbench endpoints on seeded NovaCart and an uploaded CSV (API.md Wave 6 pin 4).

The security battery lives in `test_sql_security.py`.
"""

import csv
import io
import json
import re
import threading
from pathlib import Path

import duckdb
import pytest

from app import schemas as s
from app.main import MOCKS_DIR
from app.services import sql_workbench as wb

VIEWS = [
    "vw_campaign_performance",
    "vw_channel_funnel",
    "vw_customer_ltv",
    "vw_daily_kpis",
    "vw_dataset_row_counts",
    "vw_mobile_latency_daily",
    "vw_monthly_kpis",
    "vw_order_values",
    "vw_sessions",
]
TABLES = ["dim_campaigns", "dim_customers", "dim_products", "fact_orders", "fact_sessions"]
LEADS_CSV = (
    "lead_id,deal_value,source,created_date,won\n"
    "1,100.5,Ads,2026-01-01,true\n"
    "2,,Email,2026-01-02,false\n"
    "3,250,Ads,2026-01-03,true\n"
)


def load_mock(name: str):
    return json.loads((MOCKS_DIR / f"{name}.json").read_text(encoding="utf-8"))


def query(client, sql: str, dataset: str = "novacart", **extra):
    return client.post("/api/sql/query", json={"dataset": dataset, "sql": sql, **extra})


def export(client, sql: str, dataset: str = "novacart", **extra):
    return client.post("/api/sql/export", json={"dataset": dataset, "sql": sql, **extra})


def error_of(response) -> s.ErrorDetail:
    return s.ErrorResponse.model_validate(response.json()).error


@pytest.fixture(scope="module")
def leads(api_client) -> str:
    """An uploaded CSV in the same data directory as NovaCart; returns its dataset id."""
    response = api_client.post(
        "/api/datasets/upload", files={"file": ("leads.csv", LEADS_CSV.encode(), "text/csv")}
    )
    assert response.status_code == 200, response.text
    return response.json()["dataset_id"]


# --- Schema ------------------------------------------------------------------------------------


def test_novacart_schema_lists_views_first_with_exact_row_counts(api_client):
    response = api_client.get("/api/sql/schema/novacart")
    assert response.status_code == 200, response.text
    schema = s.SqlSchemaResponse.model_validate(response.json())
    assert [o.name for o in schema.objects] == VIEWS + TABLES
    assert [o.kind for o in schema.objects] == ["view"] * 9 + ["table"] * 5
    counts = {o.name: o.row_count for o in schema.objects}
    assert counts["fact_sessions"] == 59_000
    assert counts["fact_orders"] == 7_634
    assert counts["vw_sessions"] == 59_000
    assert schema.total_rows == sum(counts[t] for t in TABLES) == 71_272
    assert (schema.dataset, schema.source) == ("novacart", "builtin")
    assert schema.dataset_name == "NovaCart E-Commerce & Digital Marketing"
    sessions = {c.name: c for c in schema.objects[VIEWS.index("vw_sessions")].columns}
    assert (sessions["session_id"].role, sessions["session_id"].dtype) == ("id", "BIGINT")
    assert sessions["session_ts"].role == "date"
    assert sessions["converted"].role == "boolean"
    assert sessions["gross_revenue"].role == "numeric"
    assert sessions["channel"].role == "categorical"
    # The mock the UI builds against is this exact response.
    assert response.json() == load_mock("sql-schema-novacart")


def test_upload_schema_lists_only_its_own_table(api_client, leads):
    response = api_client.get(f"/api/sql/schema/{leads}")
    assert response.status_code == 200, response.text
    schema = s.SqlSchemaResponse.model_validate(response.json())
    assert (schema.source, schema.dataset_name, schema.total_rows) == ("upload", "leads.csv", 3)
    assert [(o.name, o.kind, o.row_count) for o in schema.objects] == [("leads", "table", 3)]
    columns = {c.name: (c.dtype, c.role, c.nullable) for c in schema.objects[0].columns}
    assert columns == {
        "lead_id": ("BIGINT", "id", False),
        "deal_value": ("DOUBLE", "numeric", True),
        "source": ("VARCHAR", "categorical", False),
        "created_date": ("DATE", "date", False),
        "won": ("BOOLEAN", "boolean", False),
    }


@pytest.mark.parametrize("dataset", ["does_not_exist", "upload_ffffff", "NOVACART", "x" * 300])
def test_unknown_dataset_is_not_found_everywhere(api_client, dataset):
    for response in (
        api_client.get(f"/api/sql/schema/{dataset}"),
        query(api_client, "SELECT 1", dataset),
        export(api_client, "SELECT 1", dataset),
    ):
        assert response.status_code in (404, 422), response.text
        if response.status_code == 404:
            assert error_of(response).code == "dataset_not_found"
            assert "\\" not in response.text and "duckdb" not in response.text.lower()


# --- Query -------------------------------------------------------------------------------------


def test_limit_truncates_and_reports_it(api_client):
    response = query(api_client, "SELECT * FROM vw_sessions", limit=50)
    assert response.status_code == 200, response.text
    body = s.SqlQueryResponse.model_validate(response.json())
    assert (body.row_count, len(body.rows), body.truncated, body.limit) == (50, 50, True, 50)
    assert body.columns[0].name == "session_id"
    assert body.sql[0].label == "SQL Workbench query"
    assert body.sql[0].sql == "SELECT * FROM vw_sessions"
    assert body.sql[0].params == []
    assert body.elapsed_ms >= 0

    exact = query(api_client, "SELECT * FROM range(5)", limit=5).json()
    assert (exact["row_count"], exact["truncated"]) == (5, False)
    over = query(api_client, "SELECT * FROM range(5)", limit=4).json()
    assert (over["row_count"], over["truncated"]) == (4, True)


def test_default_limit_is_1000(api_client):
    body = query(api_client, "SELECT * FROM vw_sessions").json()
    assert (body["row_count"], body["truncated"], body["limit"]) == (1000, True, 1000)


def test_parameterized_query_returns_the_exact_filtered_rows(api_client, novacart):
    sql = "SELECT session_id, channel FROM vw_sessions WHERE channel = ? ORDER BY session_id"
    response = query(api_client, sql, params=["Paid Social"], limit=10_000)
    assert response.status_code == 200, response.text
    body = response.json()
    expected = novacart.execute(sql, ["Paid Social"]).fetchall()
    assert body["row_count"] == len(expected) == 8_794
    assert body["truncated"] is False
    assert body["rows"] == [list(row) for row in expected]
    assert body["sql"] == [{"label": "SQL Workbench query", "sql": sql, "params": ["Paid Social"]}]


def test_query_mock_matches_the_live_answer(api_client):
    mock = load_mock("sql-query")
    trace = mock["sql"][0]
    body = query(api_client, trace["sql"], params=trace["params"]).json()
    assert {k: v for k, v in body.items() if k != "elapsed_ms"} == {
        k: v for k, v in mock.items() if k != "elapsed_ms"
    }


def test_literal_question_mark_needs_no_parameter(api_client):
    response = query(api_client, "SELECT '?' AS q -- ?", params=[])
    assert response.status_code == 200, response.text
    assert response.json()["rows"] == [["?"]]


def test_missing_parameters_are_bad_filter(api_client):
    response = query(api_client, "SELECT * FROM vw_sessions WHERE channel = ?")
    assert response.status_code == 400
    assert error_of(response).code == "bad_filter"
    many = query(api_client, "SELECT 1", params=list(range(1001)))
    assert many.status_code == 400 and error_of(many).code == "bad_filter"


def test_cells_serialize_to_plain_json(api_client):
    sql = (
        "SELECT DATE '2026-01-02' AS d, TIMESTAMP '2026-01-02 03:04:05' AS ts, "
        "CAST(12.34 AS DECIMAL(10, 2)) AS dec, 'nan'::DOUBLE AS nan, 'inf'::DOUBLE AS inf, "
        "NULL AS n, TRUE AS b, 'AB'::BLOB AS blob, '\\xFF'::BLOB AS raw, [1, 2] AS l, "
        "{'a': 1} AS st, 170141183460469231731687303715884105727::HUGEINT AS h, "
        "INTERVAL 3 DAY AS iv, TIME '04:05:06' AS t, 1.5::FLOAT AS f"
    )
    response = query(api_client, sql)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["rows"] == [
        [
            "2026-01-02",
            "2026-01-02T03:04:05",
            12.34,
            None,
            None,
            None,
            True,
            "AB",
            "\\xff",
            [1, 2],
            {"a": 1},
            170141183460469231731687303715884105727,
            "3 days, 0:00:00",
            "04:05:06",
            1.5,
        ]
    ]
    roles = {c["name"]: (c["dtype"], c["role"]) for c in body["columns"]}
    assert roles["d"] == ("DATE", "date")
    assert roles["ts"] == ("TIMESTAMP", "date")
    assert roles["dec"] == ("DECIMAL(10,2)", "numeric")
    assert roles["b"] == ("BOOLEAN", "boolean")
    assert roles["blob"] == ("BLOB", "categorical")


@pytest.mark.parametrize(
    "sql",
    [
        "DESCRIBE vw_sessions",
        "DESC fact_orders",
        "SHOW TABLES",
        "SHOW vw_monthly_kpis",
        "EXPLAIN SELECT * FROM vw_monthly_kpis",
        "EXPLAIN ANALYZE SELECT COUNT(*) FROM fact_sessions",
        "SELECT * FROM pragma_table_info('fact_sessions')",
        'SELECT "channel" FROM "vw_sessions" LIMIT 1',
        "WITH m AS (SELECT * FROM vw_monthly_kpis) SELECT COUNT(*) FROM m",
        "SELECT * FROM generate_series(1, 3)",
        "SELECT unnest(['a', 'b'])",
        "SELECT range(3) AS r, lpad('7', 2, '0') AS p, format('{:>4}', 1) AS f",
    ],
)
def test_read_only_statement_forms_run(api_client, sql):
    response = query(api_client, sql)
    assert response.status_code == 200, response.text
    assert response.json()["row_count"] > 0


def test_show_tables_lists_the_dataset(api_client):
    rows = query(api_client, "SHOW TABLES").json()["rows"]
    assert sorted(r[0] for r in rows) == sorted(VIEWS + TABLES)


def test_syntax_and_binder_errors_carry_their_position(api_client):
    parse = query(api_client, "\n\n  SELECT FROM WHERE")
    assert parse.status_code == 400
    err = error_of(parse)
    assert (err.code, err.line, err.column) == ("sql_syntax_error", 3, 15)

    binder = query(api_client, "SELECT nosuch\nFROM vw_sessions")
    assert binder.status_code == 400
    err = error_of(binder)
    assert err.code == "sql_syntax_error"
    assert err.message.startswith("Binder Error")
    assert "LINE" not in err.message
    assert (err.line, err.column) == (1, 8)

    runtime = query(api_client, "SELECT CAST('abc' AS INTEGER)")
    assert runtime.status_code == 400 and error_of(runtime).code == "sql_syntax_error"


def test_result_size_cap_truncates_rows(api_client, monkeypatch):
    monkeypatch.setattr(wb, "MAX_RESULT_BYTES", 2_000)
    body = query(api_client, "SELECT repeat('x', 100) AS s FROM range(1000)").json()
    assert body["truncated"] is True
    assert 0 < body["row_count"] < 30


def test_timeout_is_408_for_query_and_export(api_client, monkeypatch):
    monkeypatch.setattr(wb, "QUERY_TIMEOUT_S", 0.2)
    slow = "SELECT COUNT(*) FROM range(10000000) a, range(10000000) b"
    for response in (query(api_client, slow), export(api_client, slow)):
        assert response.status_code == 408, response.text
        assert error_of(response).code == "sql_timeout"
    # No watchdog survives the request, and the connection is usable again.
    assert not [t for t in threading.enumerate() if isinstance(t, threading.Timer)]
    monkeypatch.setattr(wb, "QUERY_TIMEOUT_S", 10.0)
    assert query(api_client, "SELECT 1").status_code == 200


# --- Export ------------------------------------------------------------------------------------


def parse_csv(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text)))


def test_export_is_csv_with_a_header_row(api_client, novacart):
    response = export(api_client, "SELECT * FROM vw_monthly_kpis ORDER BY month")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    disposition = response.headers["content-disposition"]
    assert re.fullmatch(r'attachment; filename="novacart_\d{8}-\d{4}\.csv"', disposition)
    rows = parse_csv(response.text)
    columns = [d[0] for d in novacart.execute("SELECT * FROM vw_monthly_kpis").description]
    assert rows[0] == columns
    assert len(rows) == 13
    expected = novacart.execute("SELECT * FROM vw_monthly_kpis ORDER BY month").fetchall()
    assert [r[0] for r in rows[1:]] == [row[0].isoformat() for row in expected]
    assert response.headers["x-statlens-row-count"] == "12"
    assert response.headers["x-statlens-truncated"] == "false"


def test_export_cap_truncates(api_client, monkeypatch):
    monkeypatch.setattr(wb, "MAX_EXPORT_ROWS", 25)
    response = export(api_client, "SELECT session_id FROM vw_sessions ORDER BY session_id")
    assert response.status_code == 200, response.text
    rows = parse_csv(response.text)
    assert rows[0] == ["session_id"] and len(rows) == 26
    assert response.headers["x-statlens-row-count"] == "25"
    assert response.headers["x-statlens-truncated"] == "true"


def test_large_export_streams_every_row(api_client, monkeypatch):
    monkeypatch.setattr(wb, "EXPORT_BATCH_ROWS", 1000)
    response = export(
        api_client,
        "SELECT session_id, channel, gross_revenue FROM vw_sessions WHERE channel = ?",
        params=["Paid Social"],
    )
    assert response.status_code == 200, response.text
    assert "x-statlens-row-count" not in response.headers  # true streaming
    rows = parse_csv(response.text)
    assert rows[0] == ["session_id", "channel", "gross_revenue"]
    assert len(rows) == 8_794 + 1
    assert {r[1] for r in rows[1:]} == {"Paid Social"}


def test_export_values(api_client):
    sql = (
        "SELECT NULL AS n, 'a,b \"c\"' AS s, 0.1::DOUBLE AS f, 'nan'::DOUBLE AS nan, "
        "CAST(1.10 AS DECIMAL(5, 2)) AS dec, DATE '2026-01-02' AS d, [1, 2] AS l, FALSE AS b"
    )
    rows = parse_csv(export(api_client, sql).text)
    assert rows[1] == ["", 'a,b "c"', "0.1", "NaN", "1.10", "2026-01-02", "[1, 2]", "false"]


def test_upload_dataset_queries_and_exports_its_table(api_client, leads):
    body = query(api_client, "SELECT * FROM leads ORDER BY lead_id", leads).json()
    assert body["rows"][0] == [1, 100.5, "Ads", "2026-01-01", True]
    assert body["rows"][1][1] is None
    response = export(api_client, "SELECT lead_id FROM leads", leads)
    assert parse_csv(response.text) == [["lead_id"], ["1"], ["2"], ["3"]]
    assert response.headers["content-disposition"].startswith(f'attachment; filename="{leads}_')


def test_export_closes_its_connection_when_abandoned(novacart_path: Path, monkeypatch):
    monkeypatch.setattr(wb, "EXPORT_BATCH_ROWS", 100)
    conn = duckdb.connect(str(novacart_path), read_only=True)
    stream = iter(wb.CsvExport(conn, "SELECT * FROM fact_sessions", []))
    next(stream)
    next(stream)
    stream.close()  # what garbage collection does when a client disconnects
    with pytest.raises(duckdb.ConnectionException):
        conn.execute("SELECT 1")
