"""GET /api/health."""

import hashlib
from typing import Any

from fastapi import APIRouter, Response

from app.db.database import NOVACART_DATASET, dataset_path
from app.routers import registry
from app.routers.common import Db, Queries
from app.schemas import HealthResponse
from app.services import SEED, bi_queries
from app.services.sql_worker import demo_mode

router = APIRouter()
# The digest of each NovaCart build seen, so a host's frequent health checks stay cheap.
_VERSIONS: dict[tuple[str, int, int], str] = {}


def dataset_version(queries: Queries) -> str:
    """Seed plus a digest of what the build contains: equal builds give equal versions."""
    counts = queries.run(bi_queries.get_dataset_row_counts)
    monthly = queries.run(bi_queries.get_monthly_kpis)
    # Counts and sums of cents only: float averages can differ in the last bits between runs.
    totals = monthly[["period", "sessions", "orders", "revenue", "net_margin"]]
    content = counts.to_csv(index=False) + totals.to_csv(index=False, float_format="%.2f")
    digest = hashlib.sha256(content.replace("\r\n", "\n").encode()).hexdigest()[:10]
    return f"{NOVACART_DATASET}-{SEED}-{digest}"


def cached_version(db: Db) -> str:
    """`dataset_version`, computed once per database file (it changes only when rebuilt)."""
    path = dataset_path(NOVACART_DATASET)
    try:
        stat = path.stat()
    except OSError:  # not built: let the connection report it
        return dataset_version(Queries(db.open(NOVACART_DATASET)))
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if key not in _VERSIONS:
        _VERSIONS[key] = dataset_version(Queries(db.open(NOVACART_DATASET)))
    return _VERSIONS[key]


@router.get("/api/health", response_model=HealthResponse, response_model_exclude_unset=True)
def health(db: Db, response: Response) -> Any:
    # What the UI needs to know about this server, as headers (the body's schema is the contract's):
    # whether it is the shared public demo, and an upload cap other than the usual one.
    if demo_mode():
        response.headers["X-StatLens-Demo"] = "1"
    if (cap := registry.max_upload_bytes()) != registry.MAX_UPLOAD_BYTES:
        response.headers["X-StatLens-Max-Upload-Bytes"] = str(cap)
    return {"status": "ok", "dataset_version": cached_version(db)}
