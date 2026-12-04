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
    StatLabOptionsResponse,
)
from app.services import bi_queries, profiler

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


@router.get(
    "/api/statlab/options/{dataset}",
    response_model=StatLabOptionsResponse,
    response_model_exclude_unset=True,
)
def statlab_options(dataset: str, db: Db) -> Any:
    if dataset == NOVACART_DATASET:
        return profiler.novacart_options()
    _, profile = db.open_upload(dataset)
    return profiler.statlab_options(dataset, profile)
