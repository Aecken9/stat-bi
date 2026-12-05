"""CSV upload: column roles, errors, the dataset list, dashboard refusals and hostile names."""

import json
from pathlib import Path

import pytest

from app.db.database import db_session
from app.main import MOCKS_DIR
from app.routers import registry
from app.services.profiler import is_id_name, looks_headerless

ROLES_CSV = (
    "customer_id,UUID,signup_date,last_seen,score,visits,flag,city,serial,code_id\n"
    + "".join(
        f"c{i},{i % 7},2026-01-{i % 28 + 1:02d},2026-02-01 10:{i % 60:02d}:00,"
        f"{i % 5}.5,{i % 3},{i % 2},{'Oslo' if i % 2 else 'Rome'},{1000 + i},{i % 4}\n"
        for i in range(40)
    )
)


def error(response, status: int, code: str) -> str:
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code
    return response.json()["error"]["message"]


def datasets_left(data_dir: Path) -> list[str]:
    uploads = data_dir / "uploads"
    return sorted(p.name for p in uploads.iterdir()) if uploads.is_dir() else []


# --- Roles ----------------------------------------------------------------------------------


def test_upload_profiles_each_column(csv_api):
    body = csv_api.upload(ROLES_CSV, "2026 Customer List.csv")
    assert body["table"] == "t_2026_customer_list"
    assert body["dataset_id"].startswith("upload_") and len(body["dataset_id"]) == 13
    columns = {c["name"]: c for c in body["columns"]}
    assert list(columns) == ROLES_CSV.split("\n")[0].split(",")
    assert {name: c["role"] for name, c in columns.items()} == {
        "customer_id": "id",  # unique, with an id name
        "UUID": "numeric",  # repeats, and not an id name
        "signup_date": "date",
        "last_seen": "date",
        "score": "numeric",
        "visits": "numeric",
        "flag": "numeric",
        "city": "categorical",
        "serial": "numeric",  # unique integers without an id name
        "code_id": "numeric",  # an id name, but repeats
    }
    assert columns["signup_date"]["dtype"] == "DATE"
    assert columns["last_seen"]["dtype"].startswith("TIMESTAMP")
    assert (columns["city"]["n_unique"], columns["serial"]["n_unique"]) == (2, 40)


@pytest.mark.parametrize(
    "name",
    ["id", "ID", "order_id", "ORDER_ID", "order-Id", "Order ID", "orderId", "SkuId", "CustomerID"],
)
def test_id_names(name):
    assert is_id_name(name)


@pytest.mark.parametrize(
    "name",
    [
        "amount_paid",
        "AmountPaid",
        "PAID",
        "paid",
        "Paid",
        "UUID",
        "SKUID",
        "ORDERID",
        "orderid",
        "line2ID",
        "id_code",
        "revenue",
        "",
    ],
)
def test_not_id_names(name):
    assert not is_id_name(name)


def test_only_a_distinct_column_with_an_id_name_is_an_id(csv_api):
    rows = "".join(f"{i},{100 + i},{200 + i},x{i},{i // 2}\n" for i in range(40))
    body = csv_api.upload("orderId,revenue,amount_paid,email,shop_id\n" + rows)
    assert {c["name"]: c["role"] for c in body["columns"]} == {
        "orderId": "id",
        "revenue": "numeric",  # all-distinct whole units are still a measure
        "amount_paid": "numeric",  # ends in the letters "id" only
        "email": "categorical",  # distinct text without an id name
        "shop_id": "numeric",  # repeats
    }
    overview = csv_api.client.post(
        f"/api/datasets/{body['dataset_id']}/overview", json={"lens": "traditional"}
    ).json()
    assert [c["column"] for c in overview["cards"]] == [
        "revenue",
        "amount_paid",
        "email",
        "shop_id",
    ]
    options = csv_api.client.get(f"/api/statlab/options/{body['dataset_id']}").json()
    assert options["distribution"]["metrics"] == [
        "revenue",
        "amount_paid",
        "shop_id",
    ]


def test_camel_case_id_suffixes_need_a_lower_case_letter_before_them(csv_api):
    rows = "".join(f"{i},{100 + i},{200 + i}\n" for i in range(40))
    body = csv_api.upload("CustomerID,AmountPaid,PAID\n" + rows)
    assert [c["role"] for c in body["columns"]] == ["id", "numeric", "numeric"]


def test_missing_values_are_counted(csv_api):
    body = csv_api.upload("a,b,c\n1.5,x,nan\n,y,2.0\n2.5,,inf\n2.5,y,3.5\n")
    columns = {c["name"]: (c["n_missing"], c["n_unique"]) for c in body["columns"]}
    assert columns == {"a": (1, 2), "b": (1, 2), "c": (2, 2)}  # NaN and inf are missing


def test_an_id_needs_a_value_in_every_row(csv_api):
    body = csv_api.upload("id,n\n1,1\n2,1\n,1\n")
    assert [c["role"] for c in body["columns"]] == ["numeric", "numeric"]


def test_large_integer_ids_stay_distinct(csv_api):
    rows = "".join(f"{9007199254740992 + i},{i % 2}\n" for i in range(5))
    body = csv_api.upload("key_id,x\n" + rows)
    assert body["columns"][0] == {
        "name": "key_id",
        "dtype": "BIGINT",
        "role": "id",
        "n_missing": 0,
        "n_unique": 5,
    }


def test_the_same_file_twice_makes_two_datasets(csv_api):
    first, second = csv_api.upload(ROLES_CSV), csv_api.upload(ROLES_CSV)
    assert first["dataset_id"] != second["dataset_id"]
    assert first["columns"] == second["columns"]


def test_ids_are_derived_from_the_content(csv_api, tmp_path, monkeypatch):
    first = csv_api.upload(ROLES_CSV)["dataset_id"]
    monkeypatch.setenv("STATLENS_DATA_DIR", str(tmp_path / "elsewhere"))
    assert csv_api.upload(ROLES_CSV)["dataset_id"] == first


@pytest.mark.parametrize(
    ("file", "table"),
    [
        ("marketing_leads.csv", "marketing_leads"),
        ("Q3 Sales-Report.v2.CSV", "q3_sales_report_v2"),
        ("2026.csv", "t_2026"),
        ("données.csv", "donn_es"),
        ("x" * 90 + ".csv", "x" * 64),
    ],
)
def test_table_names_come_from_the_file_stem(file, table):
    assert registry.table_name(registry.file_name(file)) == table


def test_directories_in_a_file_name_are_dropped():
    assert registry.file_name("..\\..\\secrets/leads.csv") == "leads.csv"
    assert registry.file_name("") == "upload.csv"


# --- Errors ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("content", "part"),
    [
        (b"", "empty"),
        (b"   \n\n", "whitespace"),
        (b"a,b\n\x00\x01\x02,3\n", "binary"),
        (b"a,b\n\xff\xfe,3\n", "UTF-8"),
        (b"a,b\n", "no data rows"),
        (b"1,2,3\n4,5,6\n7,8,9\n", "header"),
        (b"2026-01-01,5,true\n2026-01-02,6,false\n", "header"),
        (b"a\n" + b"1\n" * 30_000 + b"abc\n", "parsed"),  # a type change past the sample
    ],
)
def test_bad_files_are_upload_invalid_and_leave_nothing(csv_api, content, part):
    message = error(csv_api.send(content), 400, "upload_invalid")
    assert part in message
    assert str(csv_api.data_dir) not in message and "statlens_" not in message
    assert datasets_left(csv_api.data_dir) == []


@pytest.mark.parametrize(
    ("names", "headerless"),
    [
        (["1", "2", "3"], True),
        (["5", "5_1", "column2"], True),
        (["region", "2024", "2025"], False),
        (["column0", "a"], False),
        (["column0", "column1"], False),
    ],
)
def test_headerless_detection(names, headerless):
    assert looks_headerless(names) is headerless


@pytest.mark.parametrize(
    "content",
    [
        "a,b,c\n1,2,3\n4,5\n6,7,8\n",
        "a,b\n" + "1,2\n" * 5 + "3,4,5\n" + "6,7\n" * 5,
        '"a",b,c\n1,2\n3,4,5\n',  # the first header cell is quoted
        '"a","b","c"\n1,2\n3,4,5\n',
        '"a";b;c\n1;2\n3;4;5\n',
    ],
)
def test_ragged_rows_are_not_swallowed_into_one_column(csv_api, content):
    message = error(csv_api.send(content), 400, "upload_invalid")
    assert "same fields" in message
    assert datasets_left(csv_api.data_dir) == []


@pytest.mark.parametrize("header", ['"price, usd"', '"price; usd, net"'])
def test_a_single_quoted_header_may_hold_a_delimiter(csv_api, header):
    body = csv_api.upload(header + "\n1.5\n2.5\n")
    assert [c["name"] for c in body["columns"]] == [header.strip('"')]


def test_too_many_columns_are_refused(csv_api, monkeypatch):
    monkeypatch.setattr(registry, "MAX_COLUMNS", 3)
    message = error(csv_api.send("a,b,c,d\n1,2,3,4\n"), 400, "upload_invalid")
    assert "3 columns" in message
    assert datasets_left(csv_api.data_dir) == []


@pytest.mark.parametrize("rows", [100, 60_000])  # caught by the route, and while arriving
def test_a_file_over_the_cap_is_413(csv_api, monkeypatch, rows):
    monkeypatch.setattr(registry, "MAX_UPLOAD_BYTES", 128)
    message = error(csv_api.send("a,b\n" + "1,2\n" * rows), 413, "upload_invalid")
    assert "larger than" in message
    assert datasets_left(csv_api.data_dir) == []


def test_a_chunked_body_over_the_cap_is_413(csv_api, monkeypatch):
    monkeypatch.setattr(registry, "MAX_UPLOAD_BYTES", 128)

    def body():
        yield b'--x\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\n'
        for _ in range(40):
            yield b"1,2\n" * 1000
        yield b"\r\n--x--\r\n"

    response = csv_api.client.post(
        "/api/datasets/upload",
        content=body(),
        headers={"Content-Type": "multipart/form-data; boundary=x"},
    )
    error(response, 413, "upload_invalid")


def test_a_file_at_the_cap_is_accepted(csv_api, monkeypatch):
    content = "a,b\n1,x\n2,y\n"
    monkeypatch.setattr(registry, "MAX_UPLOAD_BYTES", len(content))
    csv_api.upload(content)
    monkeypatch.setattr(registry, "MAX_UPLOAD_BYTES", len(content) - 1)
    error(csv_api.send(content), 413, "upload_invalid")


def test_the_cap_is_fifty_megabytes():
    assert registry.MAX_UPLOAD_BYTES == 50 * 1024 * 1024


def test_a_failure_while_profiling_removes_the_dataset(csv_api, monkeypatch):
    def broken(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(registry, "profile_columns", broken)
    with pytest.raises(RuntimeError):
        csv_api.send("a,b\n1,x\n")
    assert datasets_left(csv_api.data_dir) == []


# --- The dataset list and the dashboard -----------------------------------------------------


@pytest.fixture(scope="module")
def uploaded(api_client, tmp_path_factory):
    """An upload next to NovaCart."""
    path = tmp_path_factory.mktemp("csv-list") / "marketing_leads.csv"
    path.write_text(
        "lead_id,source,value\n" + "".join(f"{i},s{i % 3},{i}.5\n" for i in range(12)),
        encoding="utf-8",
    )
    with path.open("rb") as handle:
        response = api_client.post("/api/datasets/upload", files={"file": (path.name, handle)})
    assert response.status_code == 200, response.text
    return response.json()


def test_datasets_lists_novacart_then_uploads(api_client, uploaded):
    listed = api_client.get("/api/datasets").json()
    assert listed[0]["id"] == "novacart" and listed[0]["source"] == "builtin"
    assert listed[-1] == {
        "id": uploaded["dataset_id"],
        "name": "marketing_leads.csv",
        "source": "upload",
        "row_counts": {"marketing_leads": 12},
    }
    fixture = json.loads((MOCKS_DIR / "datasets.json").read_text(encoding="utf-8"))
    assert set(fixture[1]) == set(listed[-1])
    assert set(fixture[1]["row_counts"]) == set(listed[-1]["row_counts"])


def test_upload_response_matches_the_fixture_keys(uploaded):
    fixture = json.loads((MOCKS_DIR / "datasets-upload.json").read_text(encoding="utf-8"))
    assert set(uploaded) == set(fixture)
    assert set(uploaded["columns"][0]) == set(fixture["columns"][0])


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("kpis", {"lens": "statistical"}),
        ("chart/trend", {"lens": "traditional"}),
        ("chart/channel", {"lens": "statistical"}),
        ("blindspots", {}),
    ],
)
def test_the_dashboard_refuses_uploads(api_client, uploaded, path, body):
    body = body | {"filters": {"dataset": uploaded["dataset_id"]}}
    message = error(api_client.post(f"/api/dashboard/{path}", json=body), 400, "bad_filter")
    assert "NovaCart" in message


def test_filter_options_refuse_uploads(api_client, uploaded):
    url = f"/api/dashboard/filter-options?dataset={uploaded['dataset_id']}"
    error(api_client.get(url), 400, "bad_filter")


def test_novacart_has_no_overview(api_client):
    response = api_client.post("/api/datasets/novacart/overview", json={"lens": "traditional"})
    assert "dashboard" in error(response, 400, "bad_filter")


@pytest.mark.parametrize("dataset", ["upload_000000", "UPLOAD_000000", "..%2Fnovacart", "x" * 200])
def test_unknown_uploads_are_404(csv_api, dataset):
    client = csv_api.client
    overview = client.post(f"/api/datasets/{dataset}/overview", json={"lens": "traditional"})
    options = client.get(f"/api/statlab/options/{dataset}")
    if "%2F" in dataset:  # a slash never reaches the route
        assert (overview.status_code, options.status_code) == (404, 404)
        return
    error(overview, 404, "dataset_not_found")
    error(options, 404, "dataset_not_found")
    body = {"filters": {"dataset": dataset}, "metric": "x", "trim_pct": 0}
    error(client.post("/api/statlab/distribution", json=body), 404, "dataset_not_found")


def test_a_database_without_its_sidecar_is_not_a_dataset(csv_api):
    dataset = csv_api.upload("a,b\n1,x\n2,y\n")["dataset_id"]
    (csv_api.data_dir / "uploads" / f"{dataset}.json").write_text("{", encoding="utf-8")
    error(csv_api.client.get(f"/api/statlab/options/{dataset}"), 404, "dataset_not_found")
    assert registry.list_uploads() == []


# --- Hostile names --------------------------------------------------------------------------

COLUMNS = ['a"; DROP TABLE x; --', "b' OR '1'='1", "is it ?", "when; DELETE", "{0} %s $1"]


def quoted(text: str) -> str:
    return '"' + text.replace('"', '""') + '"'


@pytest.fixture(scope="module")
def hostile(shared_csv_api):
    rows = "".join(
        f"{i % 13}.5,{'x' if i % 2 else 'y'},{i % 2},"
        f"2026-{i % 2 + 1:02d}-{i // 2 % 28 + 1:02d},{i % 7}\n"
        for i in range(120)
    )
    header = ",".join(quoted(c) for c in COLUMNS)
    body = shared_csv_api.upload(f"{header}\n{rows}", 'x"; DROP TABLE x; --.csv')
    assert [c["name"] for c in body["columns"]] == COLUMNS
    return body


def test_hostile_column_names_run_every_module(shared_csv_api, hostile):
    dataset, client = hostile["dataset_id"], shared_csv_api.client
    value, group, flag, day, other = COLUMNS
    filters = {"dataset": dataset, "date_from": "2026-01-01"}
    requests = {
        "hypothesis": {"metric": value, "group_by": group, "groups": ["x", "y"]},
        "regression": {
            "outcome": value,
            "predictors": [group],
            "controls": [other],
            "family": "ols",
        },
        "timeseries": {"metric": value, "freq": "D"},
        "distribution": {"metric": value, "trim_pct": 1},
    }
    for module, params in requests.items():
        response = client.post(f"/api/statlab/{module}", json=params | {"filters": filters})
        assert response.status_code == 200, (module, response.text)
        assert response.json()["sql"]
    pooled = {"metric": flag, "group_by": f"{day}:month", "filters": filters}
    assert client.post("/api/statlab/hypothesis", json=pooled).status_code == 200
    overview = client.post(f"/api/datasets/{dataset}/overview", json={"lens": "statistical"})
    assert overview.status_code == 200, overview.text
    assert client.get(f"/api/statlab/options/{dataset}").status_code == 200
    with db_session(dataset) as conn:
        assert conn.execute(f"SELECT COUNT(*) FROM main.{quoted(hostile['table'])}").fetchone() == (
            120,
        )
        assert len(conn.execute("SHOW TABLES").fetchall()) == 1


def test_hostile_request_values_are_bound_or_refused(shared_csv_api, hostile):
    client, filters = shared_csv_api.client, {"dataset": hostile["dataset_id"]}
    value, group = COLUMNS[:2]
    unknown = f'{value}" FROM x; DROP TABLE x; --'
    for body in (
        {"metric": unknown, "group_by": group, "groups": ["x", "y"]},
        {"metric": value, "group_by": unknown, "groups": ["x", "y"]},
    ):
        response = client.post("/api/statlab/hypothesis", json=body | {"filters": filters})
        error(response, 400, "bad_filter")
    attack = "x'); DROP TABLE x; --"
    body = {"filters": filters, "metric": value, "group_by": group, "groups": [attack, "y"]}
    error(client.post("/api/statlab/hypothesis", json=body), 422, "insufficient_data")
    body = {
        "filters": filters,
        "outcome": value,
        "predictors": [unknown],
        "controls": [],
        "family": "ols",
    }
    error(client.post("/api/statlab/regression", json=body), 400, "bad_filter")


def test_a_column_named_intercept_cannot_enter_a_regression(csv_api):
    rows = "".join(f"{i}.5,{i % 9}.25\n" for i in range(40))
    dataset = csv_api.upload("Intercept,y\n" + rows)["dataset_id"]
    body = {
        "filters": {"dataset": dataset},
        "outcome": "y",
        "predictors": ["Intercept"],
        "controls": [],
        "family": "ols",
    }
    error(csv_api.client.post("/api/statlab/regression", json=body), 400, "bad_filter")
