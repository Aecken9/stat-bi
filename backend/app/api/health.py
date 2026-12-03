"""Liveness endpoint used by the host's health checks and uptime monitor."""

import duckdb
from fastapi import APIRouter
from pydantic import BaseModel

from app import __version__
from app.config import settings

router = APIRouter(tags=["meta"])


class Health(BaseModel):
    status: str
    version: str
    build_sha: str
    duckdb_version: str


@router.get("/healthz", response_model=Health)
def healthz() -> Health:
    # A trivial query proves the analytical engine loads and executes.
    with duckdb.connect() as con:
        rows = con.sql("SELECT version()").fetchall()
    return Health(
        status="ok",
        version=__version__,
        build_sha=settings.build_sha,
        duckdb_version=str(rows[0][0]) if rows else "unknown",
    )
