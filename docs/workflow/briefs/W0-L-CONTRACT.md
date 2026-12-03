# Brief: L-CONTRACT — backend skeleton, API schemas, mocks, CI
**Wave:** W0 · **Provider/model:** Claude / Sonnet (use plan mode first) · **Role card:** `roles/backend-engineer.md` · **Branch:** `lane/L-CONTRACT-foundation`

## Goal
Turn `docs/contracts/API.md` into executable contracts, so that every W1/W2 lane can work in parallel
without waiting on any other lane.

## You own
`backend/pyproject.toml`, `backend/app/__init__.py`, `backend/app/schemas.py`, `backend/app/main.py` (stub only),
`backend/tests/test_schemas.py`, `frontend/src/mocks/**`, `docs/contracts/**`, `.github/**`

## Deliverables
1. `backend/` uv project (Python 3.12): deps `fastapi uvicorn[standard] duckdb pandas numpy scipy statsmodels scikit-learn pydantic python-multipart`; dev deps `pytest ruff httpx`.
2. `schemas.py`: Pydantic v2 models for every type and request/response in API.md.
3. `main.py` stub: the FastAPI app, CORS for `http://localhost:5173`, `/api/health`, and every route
   registered and returning a **fixture response** (so `/openapi.json` is complete on day 1).
4. `frontend/src/mocks/*.json`: one realistic fixture per endpoint, validated by `test_schemas.py`
   (load each JSON → parse with its model). Make the mock numbers match the DATA_SPEC trap targets
   (e.g. the phantom-crisis KPI shows −6% with p = 0.31).
5. `.github/workflows/ci.yml` is already in the repo; extend it if needed so it runs ruff + pytest + the frontend build.

## Definition of done
- [ ] `cd backend && uv run pytest -q` green; `uv run ruff check .` clean
- [ ] `uv run uvicorn app.main:app` serves `/openapi.json` that includes every endpoint
- [ ] Handoff written

## Out of scope
Real SQL, statistics, or any frontend components.
