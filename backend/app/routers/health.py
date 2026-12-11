"""GET /api/health."""

import hashlib
from typing import Any

from fastapi import APIRouter, Response

from app.db.database import NOVACART_DATASET
from app.routers import registry
from app.routers.common import Db, Queries
from app.schemas import HealthResponse
from app.services import SEED, bi_queries
from app.services.sql_worker import demo_mode

router = APIRouter()


def dataset_version(queries: Queries) -> str:
    """Seed plus a digest of what the build contains: equal builds give equal versions."""
    counts = queries.run(bi_queries.get_dataset_row_counts)
    monthly = queries.run(bi_queries.get_monthly_kpis)
    # Counts and sums of cents only: float averages can differ in the last bits between runs.
    totals = monthly[["period", "sessions", "orders", "revenue", "net_margin"]]
    content = counts.to_csv(index=False) + totals.to_csv(index=False, float_format="%.2f")
    digest = hashlib.sha256(content.replace("\r\n", "\n").encode()).hexdigest()[:10]
    return f"{NOVACART_DATASET}-{SEED}-{digest}"


@router.get("/api/health", response_model=HealthResponse, response_model_exclude_unset=True)
def health(db: Db, response: Response) -> Any:
    # What the UI needs to know about this server, as headers (the body's schema is the contract's):
    # whether it is the shared public demo, and an upload cap other than the usual one.
    if demo_mode():
        response.headers["X-StatLens-Demo"] = "1"
    if (cap := registry.max_upload_bytes()) != registry.MAX_UPLOAD_BYTES:
        response.headers["X-StatLens-Max-Upload-Bytes"] = str(cap)
    return {"status": "ok", "dataset_version": dataset_version(Queries(db.open(NOVACART_DATASET)))}
