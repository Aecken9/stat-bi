"""FastAPI application: JSON API under /api, health at /healthz, SPA everywhere else."""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import health
from app.config import settings


def create_app(static_dir: Path | None = None) -> FastAPI:
    app = FastAPI(
        title="StatLens BI",
        version=__version__,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
    )
    app.include_router(health.router)

    spa = static_dir if static_dir is not None else settings.static_dir
    index = spa / "index.html"
    if index.is_file():
        assets = spa / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa_fallback(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise HTTPException(status_code=404)
            candidate = (spa / path).resolve()
            # Serve real top-level files (favicon etc.), never anything outside the SPA dir.
            if path and candidate.is_file() and candidate.is_relative_to(spa.resolve()):
                return FileResponse(candidate)
            return FileResponse(index)  # client-side routing

    return app


app = create_app()
