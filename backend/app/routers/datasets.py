"""Datasets: the list, CSV upload, an upload's overview and the Stat Lab vocabulary."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter, UploadFile

from app.db.database import NOVACART_DATASET
from app.routers import registry
from app.routers.common import Db, Queries
from app.routers.overview import build_overview
from app.schemas import (
    Dataset,
    DatasetOverviewRequest,
    DatasetOverviewResponse,
    DatasetUploadResponse,
    EventImpactOptions,
    StatLabOptionsResponse,
)
from app.services import bi_queries, profiler, upload_queries

MOCKS_DIR = Path(__file__).resolve().parents[3] / "frontend" / "src" / "mocks"
UPLOAD_PATH = "/api/datasets/upload"
NOVACART_NAME = "NovaCart E-Commerce & Digital Marketing"

router = APIRouter()


@router.get("/api/datasets", response_model=list[Dataset], response_model_exclude_unset=True)
def list_datasets(db: Db) -> Any:
    counts = Queries(db.open(NOVACART_DATASET)).run(bi_queries.get_dataset_row_counts)
    row_counts = {str(r.table_name): int(r.row_count) for r in counts.itertuples()}
    builtin = {
        "id": NOVACART_DATASET,
        "name": NOVACART_NAME,
        "source": "builtin",
        "row_counts": {table: row_counts[table] for table in bi_queries.BASE_TABLES},
    }
    return [builtin] + [
        {
            "id": upload.id,
            "name": upload.name,
            "source": "upload",
            "row_counts": {upload.profile.table: upload.profile.n_rows},
        }
        for upload in registry.list_uploads()
    ]


@router.post(UPLOAD_PATH, response_model=DatasetUploadResponse, response_model_exclude_unset=True)
def upload_dataset(file: UploadFile) -> Any:
    upload = registry.create(file.file, file.filename)
    return {
        "dataset_id": upload.id,
        "table": upload.profile.table,
        "columns": [column.as_api() for column in upload.profile.columns],
    }


@router.post(
    "/api/datasets/{dataset_id}/overview",
    response_model=DatasetOverviewResponse,
    response_model_exclude_unset=True,
)
def dataset_overview(dataset_id: str, body: DatasetOverviewRequest, db: Db) -> Any:
    if dataset_id == NOVACART_DATASET:
        raise ValueError("NovaCart has no overview; use the dashboard.")
    conn, profile = db.open_upload(dataset_id)
    return build_overview(Queries(conn, profile), dataset_id, body.lens)


def _novacart_group_values(queries: Queries) -> dict[str, list[str]]:
    limit = profiler.GROUP_VALUES[1]
    return {
        name: queries.run(bi_queries.get_grouping_values, name, limit)["value"].tolist()
        for name in bi_queries.HYPOTHESIS_GROUP_BY
    }


def _upload_group_values(queries: Queries, table: profiler.TableProfile) -> dict[str, list[str]]:
    values = {}
    for name in profiler.hypothesis_groups(table):
        column, part = profiler.group_spec(table, name)
        if part is None:
            limit = profiler.GROUP_VALUES[1]
            frame = queries.run(upload_queries.get_value_counts, table, column, limit)
        else:
            frame = queries.run(upload_queries.get_date_part_values, table, column, part)
        values[name] = frame["value"].tolist()
    return values


@router.get(
    "/api/statlab/options/{dataset}",
    response_model=StatLabOptionsResponse,
    response_model_exclude_unset=True,
)
def statlab_options(dataset: str, db: Db) -> Any:
    if dataset == NOVACART_DATASET:
        queries = Queries(db.open(dataset))
        values = _novacart_group_values(queries)
        options = profiler.novacart_options(values)
        options.event_impact = _novacart_event_impact(queries, values)
        return options
    conn, profile = db.open_upload(dataset)
    queries = Queries(conn, profile)
    values = _upload_group_values(queries, profile)
    options = profiler.statlab_options(dataset, profile, values)
    options.event_impact = _upload_event_impact(queries, dataset, profile, values)
    return options


# --- Event Impact options (L-DID; API.md Wave 6 pin 3) --------------------------------------


def _novacart_event_impact(
    queries: Queries, values: dict[str, list[str]]
) -> EventImpactOptions | None:
    date_min, date_max = queries.bounds()
    return profiler.novacart_event_impact_options(values, date_min, date_max)


def _upload_event_impact(
    queries: Queries, dataset: str, profile: profiler.TableProfile, values: dict[str, list[str]]
) -> EventImpactOptions | None:
    if profile.date_column is None:
        return None
    bounds = queries.run(upload_queries.get_date_bounds, profile).iloc[0]
    date_min, date_max = (
        upload_queries.as_day(bounds["date_min"]),
        upload_queries.as_day(bounds["date_max"]),
    )
    return profiler.upload_event_impact_options(dataset, profile, values, date_min, date_max)
