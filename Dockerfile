# StatLens BI: one container, one origin. FastAPI serves the API and the built React UI.
# See docs/deploy.md. Anything copied here must also be in .dockerignore and deploy/assemble_space.sh.

# --- UI -------------------------------------------------------------------------------------
FROM node:22-slim AS ui
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# The real API on the same origin. Not `npm run build`: that also type-checks the e2e suite,
# which is not part of the image.
ENV VITE_USE_MOCKS=0 VITE_API_BASE_URL=""
RUN npx tsc -b tsconfig.app.json tsconfig.node.json && npx vite build

# --- Python dependencies --------------------------------------------------------------------
FROM python:3.12-slim AS deps
COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /usr/local/bin/uv
WORKDIR /srv/statlens/backend
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

# --- Runtime --------------------------------------------------------------------------------
FROM python:3.12-slim
# Hugging Face Spaces run the container as uid 1000.
RUN useradd --create-home --uid 1000 user
WORKDIR /srv/statlens/backend
ENV PATH=/srv/statlens/backend/.venv/bin:$PATH PYTHONUNBUFFERED=1
COPY --from=deps /srv/statlens/backend/.venv ./.venv
COPY backend/app ./app
COPY sql /srv/statlens/sql
# NovaCart is deterministic, so it is built into the image: owned by root and read-only.
RUN python -m compileall -q app \
    && STATLENS_DATA_DIR=/srv/statlens/seed python -m app.db.seed_novacart \
    && chmod 0444 /srv/statlens/seed/novacart.duckdb
COPY --from=ui /build/frontend/dist /srv/statlens/static
# Everything the app writes goes under /tmp; the two thread caps match a 2 vCPU machine.
ENV STATIC_DIR=/srv/statlens/static \
    STATLENS_DATA_DIR=/tmp/statlens \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=2
USER 1000
EXPOSE 7860
# NovaCart is copied (not linked) next to a writable folder: DuckDB resolves a link and would put
# its spill files beside the root-owned original, where it cannot create them.
CMD ["sh", "-c", "mkdir -p \"$STATLENS_DATA_DIR\" && cp --remove-destination /srv/statlens/seed/novacart.duckdb \"$STATLENS_DATA_DIR/novacart.duckdb\" && exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-7860}\" --workers 1"]
