"""Dataset listing, and the upload route (still a stub until L-CSV in Wave 3)."""

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, UploadFile

from app.db.database import NOVACART_DATASET
from app.routers.common import Db, Queries
from app.schemas import Dataset, DatasetUploadResponse
from app.services import bi_queries

MOCKS_DIR = Path(__file__).resolve().parents[3] / "frontend" / "src" / "mocks"
UPLOAD_PATH = "/api/datasets/upload"
NOVACART_NAME = "NovaCart E-Commerce & Digital Marketing"

router = APIRouter()


@router.get("/api/datasets", response_model=list[Dataset], response_model_exclude_unset=True)
def list_datasets(db: Db) -> Any:
    counts = Queries(db.open(NOVACART_DATASET)).run(bi_queries.get_dataset_row_counts)
    row_counts = {str(r.table_name): int(r.row_count) for r in counts.itertuples()}
    return [
        {
            "id": NOVACART_DATASET,
            "name": NOVACART_NAME,
            "source": "builtin",
            "row_counts": {table: row_counts[table] for table in bi_queries.BASE_TABLES},
        }
    ]


@router.post(UPLOAD_PATH, response_model=DatasetUploadResponse, response_model_exclude_unset=True)
def upload_dataset(file: UploadFile) -> Any:
    # TODO(L-CSV): profile and load the file; until then this answers with the fixture.
    return json.loads((MOCKS_DIR / "datasets-upload.json").read_text(encoding="utf-8"))
